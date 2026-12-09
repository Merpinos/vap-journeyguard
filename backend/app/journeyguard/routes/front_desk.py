"""Front-desk records the voice receptionist keeps between and after calls.

- Pre-visit intake: what the patient told us before the visit (reason, conditions, allergies, medicines,
  insurance, assistance). Recorded as said, never interpreted; staff and the treating doctor read it.
- Call memory: a request the caller started but did not finish, so the next call can pick it up.
- Staff handoffs: a caller who wants a person (or is upset or stuck) is queued for the front desk with a
  summary, without stopping their journey. Emergencies use escalations instead.

All three are stored in Postgres (journey checkpoints / pending tasks) and leave an audit event.
"""

from datetime import datetime, timezone
import json
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.journeyguard.deps.auth import Actor, assert_journey_access, require_roles
from app.journeyguard.deps.services import get_desk_alerter, get_queue, get_report_service, get_uow_factory
from app.journeyguard.models import Patient, PatientJourney, PendingTask
from app.journeyguard.schemas.errors import NotFound, ValidationErrorJG
from app.journeyguard.security.redaction import redact_text
from app.journeyguard.services.desk_alerts import DeskAlert, DeskAlerter
from app.journeyguard.services.phone_numbers import normalize_phone
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.services.report_service import ReportService
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])

INTAKE_FIELDS = (
    "visit_reason",
    "existing_conditions",
    "allergies",
    "current_medications",
    "insurance",
    "assistance_needs",
)
MEMORY_KEYS = ("intent", "department", "doctor", "preferred_time", "note")
HANDOFF_TASK = "STAFF_CALLBACK"


def _clean(value: Any, limit: int) -> str:
    return redact_text(" ".join(str(value or "").split()))[:limit]


class IntakeIn(BaseModel):
    visit_reason: str | None = Field(default=None, max_length=300)
    existing_conditions: str | None = Field(default=None, max_length=300)
    allergies: str | None = Field(default=None, max_length=300)
    current_medications: str | None = Field(default=None, max_length=300)
    insurance: str | None = Field(default=None, max_length=200)
    assistance_needs: str | None = Field(default=None, max_length=200)
    source: Literal["VOICE", "STAFF", "PATIENT"] = "VOICE"


class CallMemoryIn(BaseModel):
    pending: dict[str, Any] | None = None
    call_ref: str | None = Field(default=None, max_length=64)


class HandoffIn(BaseModel):
    reason: Literal["CALLER_REQUEST", "CALLER_UPSET", "CALLER_CONFUSED", "AGENT_CANNOT_HELP", "VERIFICATION_FAILED"]
    summary: str = Field(..., max_length=600)
    unfinished_request: dict[str, Any] | None = None
    caller_name: str | None = Field(default=None, max_length=120)
    call_ref: str | None = Field(default=None, max_length=64)
    # The number the desk should call back: typed on the web call page, or the phone line's caller ID.
    callback_phone: str | None = Field(default=None, max_length=24)


class CallbackIn(BaseModel):
    callback_phone: str = Field(..., max_length=24)


class VisitCompletedIn(BaseModel):
    report_id: str | None = Field(default=None, max_length=64)
    test_name: str = Field(default="CBC", max_length=80)


def _intake_view(ckpt: Any) -> dict[str, Any] | None:
    if ckpt is None:
        return None
    data = dict(ckpt.data or {})
    return {
        "fields": {k: data[k] for k in INTAKE_FIELDS if data.get(k)},
        "source": data.get("source"),
        "updated_at": ckpt.created_at.isoformat(),
    }


async def latest_intake(uow: Any, journey: Any) -> dict[str, Any] | None:
    return _intake_view(await uow.checkpoints.latest(journey, kind="INTAKE"))


@router.put("/journeys/{journey_id}/intake")
async def record_intake(
    journey_id: UUID,
    body: IntakeIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "patient", "caregiver")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Merge newly given intake answers into the journey's intake record (earlier answers are kept)."""
    given = {k: _clean(getattr(body, k), 300) for k in INTAKE_FIELDS if (getattr(body, k) or "").strip()}
    async with uow_factory() as uow:
        j = await uow.journeys.lock(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        prev = await uow.checkpoints.latest(j, kind="INTAKE")
        merged = {k: v for k, v in dict(prev.data if prev else {}).items() if k in INTAKE_FIELDS}
        merged.update(given)
        merged["source"] = body.source
        ckpt = await uow.checkpoints.save(j, kind="INTAKE", data=merged, verification_source="NONE")
        await uow.events.append(
            j,
            "INTAKE_RECORDED",
            actor=actor,
            source="VOICE" if body.source == "VOICE" else "DASHBOARD",
            payload={"fields": sorted(given)},
        )
        missing = [k for k in INTAKE_FIELDS if not merged.get(k) and k != "assistance_needs"]
        return {"saved": True, "intake": _intake_view(ckpt), "still_missing": missing}


@router.get("/journeys/{journey_id}/intake")
async def get_intake(
    journey_id: UUID,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge", "patient", "caregiver")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        return {"intake": await latest_intake(uow, j)}


@router.put("/journeys/{journey_id}/call-memory")
async def save_call_memory(
    journey_id: UUID,
    body: CallMemoryIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "system")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Remember (or clear, with pending=null) the request this caller has not finished yet."""
    pending = None
    if body.pending:
        pending = {k: _clean(body.pending[k], 120) for k in MEMORY_KEYS if body.pending.get(k)}
        pending = pending or None
    async with uow_factory() as uow:
        j = await uow.journeys.lock(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        await uow.checkpoints.save(
            j,
            kind="CALL_MEMORY",
            data={"pending": pending, "call_ref": body.call_ref},
            verification_source="NONE",
        )
        return {"saved": True, "pending": pending}


@router.get("/journeys/{journey_id}/call-memory")
async def get_call_memory(
    journey_id: UUID,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        ckpt = await uow.checkpoints.latest(j, kind="CALL_MEMORY")
        data = dict(ckpt.data or {}) if ckpt else {}
        return {
            "pending": data.get("pending"),
            "call_ref": data.get("call_ref"),
            "saved_at": ckpt.created_at.isoformat() if ckpt else None,
        }


@router.post("/journeys/{journey_id}/handoffs", status_code=201)
async def request_handoff(
    journey_id: UUID,
    body: HandoffIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "system")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    queue: EventBusAndQueue = Depends(get_queue),
    alerter: DeskAlerter = Depends(get_desk_alerter),
) -> dict[str, Any]:
    """Queue a non-emergency handoff to the front desk. The journey keeps running (no ESCALATED state).
    The desk phone is alerted (if set up) for a new handoff, or when a call-back number arrives for a waiting one."""
    summary = _clean(body.summary, 600)
    callback = normalize_phone(body.callback_phone)
    async with uow_factory() as uow:
        j = await uow.journeys.lock(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        open_task = next(
            (
                t
                for t in await uow.tasks.list_for_journey(j.journey_id)
                if t.task_type == HANDOFF_TASK and t.status == "PENDING"
            ),
            None,
        )
        payload = {
            "reason": body.reason,
            "summary": summary,
            "unfinished_request": body.unfinished_request,
            "caller_name": _clean(body.caller_name, 120) or None,
            "call_ref": body.call_ref,
            "requested_at": datetime.now(timezone.utc).isoformat(),
        }
        new_number = False
        if callback:
            new_number = open_task is not None and (open_task.payload or {}).get("callback_phone") != callback
            payload["callback_phone"] = callback
        if open_task is not None:
            open_task.payload = {**(open_task.payload or {}), **payload}
            task, created = open_task, False
        else:
            task = await uow.tasks.create_unique(
                j, HANDOFF_TASK, dedupe=f"HANDOFF:{j.journey_code}:{uuid4().hex[:10]}", payload=payload
            )
            created = True
        await uow.events.append(
            j,
            "HUMAN_HANDOFF_REQUESTED",
            actor=actor,
            source="VOICE",
            payload={"task_id": str(task.task_id), "reason": body.reason},
        )
        msg = json.dumps({
            "v": 1,
            "type": "handoff.requested",
            "task_id": str(task.task_id),
            "journey_id": str(j.journey_id),
            "journey_code": j.journey_code,
            "reason": body.reason,
            "ts": datetime.now(timezone.utc).isoformat(),
        })
        uow.after_commit(lambda: queue.publish_staff(msg))
        if created or new_number:
            alert = {
                "task_id": str(task.task_id),
                "journey_id": str(j.journey_id),
                "journey_code": j.journey_code,
                "reason": body.reason,
                "summary": summary,
                "caller_name": payload["caller_name"],
                "callback_phone": (task.payload or {}).get("callback_phone"),
            }
            uow.after_commit(lambda: alerter.notify_handoff(**alert))
        return {
            "handoff_id": str(task.task_id),
            "created": created,
            "status": "QUEUED_FOR_FRONT_DESK",
            "journey_state": j.state,
        }


@router.post("/handoffs/{handoff_id}/callback")
async def add_handoff_callback(
    handoff_id: UUID,
    body: CallbackIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "system")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    alerter: DeskAlerter = Depends(get_desk_alerter),
) -> dict[str, Any]:
    """The caller gave a call-back number after asking for a person: save it on the waiting handoff and alert the
    desk phone again, now with the number to call."""
    number = normalize_phone(body.callback_phone)
    if number is None:
        raise ValidationErrorJG("That does not look like a phone number")
    async with uow_factory() as uow:
        task = await uow.session.get(PendingTask, handoff_id)
        if task is None or task.task_type != HANDOFF_TASK:
            raise NotFound("Handoff not found")
        j = await uow.journeys.lock(task.journey_id)  # the journey lock first, as in request_handoff
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        await uow.session.refresh(task, with_for_update=True)
        p = dict(task.payload or {})
        changed = task.status == "PENDING" and p.get("callback_phone") != number
        if changed:
            p["callback_phone"] = number
            task.payload = p
            alert = {
                "task_id": str(task.task_id),
                "journey_id": str(j.journey_id),
                "journey_code": j.journey_code,
                "reason": str(p.get("reason") or "CALLER_REQUEST"),
                "summary": str(p.get("summary") or ""),
                "caller_name": p.get("caller_name"),
                "callback_phone": number,
            }
            uow.after_commit(lambda: alerter.notify_handoff(**alert))
        return {
            "handoff_id": str(task.task_id),
            "status": task.status,
            "callback_saved": changed,
            "desk_alerted": changed and alerter.enabled,
        }


@router.post("/desk-alerts/test")
async def test_desk_phone(
    actor: Actor = Depends(require_roles("staff", "admin")),
    alerter: DeskAlerter = Depends(get_desk_alerter),
) -> dict[str, Any]:
    """Send one test push to the desk phone, to check the ntfy set-up."""
    if not alerter.enabled:
        return {
            "enabled": False,
            "sent": False,
            "message": "Desk phone alerts are off: set DESK_ALERT_NTFY_TOPIC in backend/.env and restart the API.",
        }
    sent = await alerter.send(DeskAlert(kind="test"))
    return {
        "enabled": True,
        "sent": sent,
        "message": (
            "Test alert sent: check the desk phone."
            if sent
            else "The alert could not be sent: check the topic, and that this computer is online."
        ),
    }


@router.get("/handoffs")
async def list_handoffs(
    include_closed: bool = False,
    limit: int = Query(default=30, le=100),
    actor: Actor = Depends(require_roles("staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        stmt = (
            select(PendingTask, PatientJourney.journey_code, Patient.full_name, Patient.phone)
            .join(PatientJourney, PatientJourney.journey_id == PendingTask.journey_id)
            .join(Patient, Patient.patient_id == PatientJourney.patient_id)
            .where(PendingTask.task_type == HANDOFF_TASK)
            .order_by(PendingTask.created_at.desc())
            .limit(limit)
        )
        if not include_closed:
            stmt = stmt.where(PendingTask.status == "PENDING")
        rows = (await uow.session.execute(stmt)).all()
        now = datetime.now(timezone.utc)
        items = []
        for task, code, full_name, phone_on_file in rows:
            p = task.payload or {}
            items.append({
                "handoff_id": str(task.task_id),
                "journey_id": str(task.journey_id),
                "journey_code": code,
                "caller_name": p.get("caller_name") or full_name,
                "reason": p.get("reason"),
                "summary": p.get("summary"),
                "unfinished_request": p.get("unfinished_request"),
                "callback_phone": (
                    p.get("callback_phone")
                    or (p.get("desk_alert") or {}).get("callback_phone")
                    or (normalize_phone(phone_on_file) if phone_on_file != "0000000000" else None)
                ),
                "desk_alert": (
                    {"status": p["desk_alert"].get("status"), "at": p["desk_alert"].get("at")}
                    if isinstance(p.get("desk_alert"), dict)
                    else None
                ),
                "status": task.status,
                "requested_at": task.created_at.isoformat(),
                "waiting_s": int((now - task.created_at).total_seconds()),
                "resolution_note": task.last_error if task.status != "PENDING" else None,
            })
        return {"items": items}


@router.post("/journeys/{journey_id}/visit-completed")
async def visit_completed(
    journey_id: UUID,
    body: VisitCompletedIn,
    actor: Actor = Depends(require_roles("staff", "admin", "system")),
    svc: ReportService = Depends(get_report_service),
) -> dict[str, Any]:
    """Hospital-side signal that the OPD visit happened (and which lab test was ordered)."""
    return await svc.mark_visit_completed(journey_id, report_id=body.report_id, test_name=body.test_name, actor=actor)
