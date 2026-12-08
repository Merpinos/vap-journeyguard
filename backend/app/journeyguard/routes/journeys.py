from datetime import datetime, timezone
import json
from typing import Any
from uuid import UUID, uuid4

import asyncpg
from fastapi import APIRouter, Depends, Query, Response

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, assert_journey_access, require_roles
from app.journeyguard.deps.services import get_booking_service, get_gateway, get_uow_factory
from app.journeyguard.gateways.hospital_gateway import HospitalGateway
from app.journeyguard.schemas.errors import Forbidden, InvalidTransition, NotFound, ValidationErrorJG
from app.journeyguard.schemas.journeys import (
    CheckpointIn,
    CreateJourneyIn,
    CreateSessionIn,
    RegisterPatientIn,
    TakeoverIn,
    TemplateDeliveredIn,
)
from app.journeyguard.schemas.appointments import TaskActionIn
from app.journeyguard.services.booking_service import BookingService
from app.journeyguard.services.templates import CONFIRMATION_TEMPLATES, PATIENT_STATE_LABELS
from app.journeyguard.uow import UnitOfWorkFactory
from app.journeyguard.workflow.next_actions import compute_next_actions

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])

WHITELISTED_CHECKPOINT_KEYS = frozenset({"doctor_id", "slot_id", "request_id", "report_id", "note"})


def _serialize_journey(j: Any) -> dict[str, Any]:
    return {
        "journey_id": str(j.journey_id),
        "journey_code": j.journey_code,
        "patient_id": j.patient_id,
        "state": j.state,
        "last_verified_state": j.last_verified_state,
        "resume_state": j.resume_state,
        "version": j.version,
        "language": j.language,
        "is_synthetic": j.is_synthetic,
        "needs_human": j.needs_human,
        "opened_at": j.opened_at.isoformat(),
        "updated_at": j.updated_at.isoformat(),
        "closed_at": j.closed_at.isoformat() if j.closed_at else None,
    }


@router.post("/journeys")
async def create_or_get_journey(
    body: CreateJourneyIn,
    response: Response,
    actor: Actor = Depends(require_roles("system", "voice_agent", "staff")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        pat = await uow.patients.get_patient(body.patient_id)
        if pat is None:
            raise NotFound("Patient not found", code="PATIENT_NOT_FOUND")
        j, created = await uow.journeys.create_or_get_open(
            patient_id=body.patient_id,
            language=body.language,
            is_synthetic=body.is_synthetic,
            initial_state="REGISTERED",
        )
        if created:
            await uow.events.append(j, "JOURNEY_CREATED", actor=actor, source="ENGINE", to_state="REGISTERED")
            await uow.checkpoints.save(j, kind="VERIFIED", state="REGISTERED", verification_source="STAFF")
        response.status_code = 201 if created else 200
        return _serialize_journey(j)


@router.post("/patients/register", status_code=201)
async def register_patient(
    body: RegisterPatientIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """DEV-ONLY registration helper creating a synthetic patient in public.patients + open REGISTERED journey."""
    patient_id = f"PAT-V-{uuid4().hex[:6].upper()}"
    dsn = settings.ADMIN_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            """
            INSERT INTO public.patients (patient_id, full_name, phone, language)
            VALUES ($1, $2, $3, $4)
            """,
            patient_id,
            body.full_name.strip(),
            body.phone.strip() or "0000000000",
            body.language,
        )
    finally:
        await conn.close()

    async with uow_factory() as uow:
        j, _ = await uow.journeys.create_or_get_open(
            patient_id=patient_id,
            language=body.language,
            is_synthetic=body.is_synthetic,
            initial_state="REGISTERED",
        )
        await uow.events.append(
            j,
            "JOURNEY_CREATED",
            actor=actor,
            source="ENGINE",
            to_state="REGISTERED",
            payload={"patient_id": patient_id},
        )
        await uow.checkpoints.save(j, kind="VERIFIED", state="REGISTERED", verification_source="STAFF")
        return {
            "patient_id": patient_id,
            "full_name": body.full_name.strip(),
            **_serialize_journey(j),
        }


@router.get("/slots")
async def list_available_slots(
    doctor_id: str | None = None,
    department: str | None = None,
    only_open: bool = False,
    actor: Actor = Depends(require_roles("patient", "caregiver", "voice_agent", "staff", "admin", "judge")),
    gateway: HospitalGateway = Depends(get_gateway),
) -> dict[str, Any]:
    """Fetch doctor appointment slots via HospitalGateway."""
    slots = await gateway.list_slots(doctor_id=doctor_id)
    if department:
        dept_l = department.strip().lower()
        slots = [s for s in slots if dept_l in str(s.get("department", "")).lower()]
    if only_open:
        slots = [s for s in slots if s.get("status") == "OPEN"]
    return {"slots": slots}


@router.get("/journeys")
async def list_journeys(
    state: str | None = None,
    needs_human: bool | None = None,
    limit: int = Query(default=50, le=100),
    actor: Actor = Depends(require_roles("staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        rows = await uow.journeys.list_journeys(state=state, needs_human=needs_human, limit=limit)
        if actor.role == "judge":
            rows = [r for r in rows if r.is_synthetic]
        return {"items": [_serialize_journey(r) for r in rows]}


@router.get("/journeys/{journey_id}")
async def get_journey(
    journey_id: UUID,
    actor: Actor = Depends(require_roles("patient", "caregiver", "staff", "admin", "voice_agent", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        return _serialize_journey(j)


@router.get("/patients/{patient_id}/journey/active")
async def get_active_journey(
    patient_id: str,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "patient", "caregiver")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get_active_for_patient(patient_id)
        if j is None:
            raise NotFound("No active journey for patient", code="NO_ACTIVE_JOURNEY")
        assert_journey_access(actor, j)
        esc = await uow.escalations.open_for(j.journey_id)
        open_reqs = await uow.requests.open_for_journey(j.journey_id)
        confirmed_req = await uow.requests.latest_confirmed_for_journey(j.journey_id)
        tasks = await uow.tasks.list_for_journey(j.journey_id)
        waiting_reports = [t for t in tasks if t.task_type == "FOLLOW_UP_AFTER_REPORT" and t.status == "WAITING_DEPENDENCY"]
        prep_tasks = [t for t in tasks if t.task_type == "PREPARATION_INSTRUCTIONS" and t.status == "PENDING"]
        actions = compute_next_actions(
            j.state,
            has_open_escalation=esc is not None,
            open_requests=open_reqs,
            has_followup_offer=(j.state == "FOLLOW_UP_PENDING"),
            waiting_report_tasks=waiting_reports,
            pending_prep_tasks=prep_tasks,
        )
        out = _serialize_journey(j)
        out["next_actions"] = actions
        if confirmed_req is not None:
            out["confirmed_appointment"] = {
                "request_id": str(confirmed_req.request_id),
                "doctor_id": confirmed_req.doctor_id,
                "slot_id": confirmed_req.slot_id,
                "hospital_appointment_id": confirmed_req.hospital_appointment_id,
            }
        return out


@router.get("/journeys/{journey_id}/passport")
async def get_passport(
    journey_id: UUID,
    actor: Actor = Depends(require_roles("patient", "caregiver", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        pat = await uow.patients.get_patient(j.patient_id)
        req = await uow.requests.latest_confirmed_for_journey(j.journey_id)
        reports = await uow.reports.list_for_journey(j.journey_id)
        rlogs = await uow.recovery.list_logs(journey_id=j.journey_id)

        completed = ["Registered"]
        pending: list[str] = []
        appt_card = None
        if req is not None:
            snap = req.response_snapshot or {}
            completed.append(f"Appointment confirmed ({req.hospital_appointment_id})")
            appt_card = {
                "doctor": snap.get("doctor_name", req.doctor_id),
                "department": snap.get("department", "Cardiology"),
                "when": snap.get("starts_at", req.slot_start.isoformat()),
                "reference": req.hospital_appointment_id,
            }
        else:
            pending.append("Appointment confirmation")

        if j.state in ("VISIT_COMPLETED", "REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_PENDING", "FOLLOW_UP_SCHEDULED"):
            completed.append("Visit completed")

        report_card = None
        if reports:
            rep = reports[0]
            ready = rep.last_known_status == "READY"
            if ready:
                completed.append(f"{rep.test_name or 'Lab'} report ready")
            else:
                pending.append(f"{rep.test_name or 'Lab'} report")
            report_card = {
                "test": rep.test_name or rep.hospital_report_id,
                "status": "Ready" if ready else "Not ready yet",
            }
        if j.state == "FOLLOW_UP_SCHEDULED":
            completed.append("Follow-up scheduled")
        elif j.state in ("REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_PENDING"):
            pending.append("Follow-up appointment")

        if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED"):
            status_tone = "danger"
            truth_level = "RECORDED"
            what_happens_next = (
                "A member of our medical staff is reviewing your case and will contact you directly. "
                "If this is an emergency, please call 112 right away."
            )
        elif j.state in ("PENDING_VERIFICATION", "SERVICE_UNAVAILABLE", "INTERRUPTED", "RECOVERY_IN_PROGRESS"):
            status_tone = "warning"
            truth_level = "RECORDED"
            what_happens_next = (
                "We have saved your request and are checking with the hospital system. "
                "We will confirm as soon as the hospital responds."
            )
        elif j.state == "FOLLOW_UP_PENDING" or (reports and reports[0].last_known_status == "READY"):
            status_tone = "success"
            truth_level = "VERIFIED"
            what_happens_next = (
                f"Your {reports[0].test_name or 'lab'} report is ready. "
                "You can ask our receptionist to book your follow-up appointment."
            )
        elif j.state == "REPORT_PENDING" or (reports and reports[0].last_known_status != "READY"):
            status_tone = "info"
            truth_level = "RECORDED"
            what_happens_next = (
                f"We are waiting for your {reports[0].test_name or 'lab'} report from the hospital lab. "
                "We will notify you and schedule your follow-up once it is ready."
            )
        elif appt_card is not None and j.state in ("APPOINTMENT_CONFIRMED", "FOLLOW_UP_SCHEDULED", "VISIT_COMPLETED"):
            status_tone = "success"
            truth_level = "VERIFIED"
            what_happens_next = (
                f"Your visit with {appt_card['doctor']} ({appt_card['department']}) is confirmed. "
                "Please arrive 15 minutes before your appointment time."
            )
        elif j.state == "CANCELLED":
            status_tone = "muted"
            truth_level = "RECORDED"
            what_happens_next = "This care journey has been cancelled. Contact the front desk if you need a new booking."
        else:
            status_tone = "info"
            truth_level = "CLAIMED"
            what_happens_next = "We have saved your details and are ready to help you schedule your visit."

        steps = [
            {
                "id": "registered",
                "label": "Registered",
                "status": "done" if j.state != "NEW" else "active",
            },
            {
                "id": "appointment",
                "label": "Appointment",
                "status": (
                    "done"
                    if req is not None or j.state in ("APPOINTMENT_CONFIRMED", "VISIT_COMPLETED", "REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_PENDING", "FOLLOW_UP_SCHEDULED")
                    else ("attention" if j.state in ("PENDING_VERIFICATION", "SERVICE_UNAVAILABLE", "INTERRUPTED", "RECOVERY_IN_PROGRESS", "ESCALATED", "HUMAN_REVIEW_REQUIRED") else "active")
                ),
            },
            {
                "id": "visit",
                "label": "Visit",
                "status": (
                    "done"
                    if j.state in ("VISIT_COMPLETED", "REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_PENDING", "FOLLOW_UP_SCHEDULED")
                    else ("active" if req is not None else "waiting")
                ),
            },
            {
                "id": "report",
                "label": "Report",
                "status": (
                    "done"
                    if reports and reports[0].last_known_status == "READY"
                    else ("active" if reports or j.state == "REPORT_PENDING" else "waiting")
                ),
            },
            {
                "id": "followup",
                "label": "Follow-up",
                "status": (
                    "done"
                    if j.state == "FOLLOW_UP_SCHEDULED"
                    else ("active" if j.state in ("REPORT_READY", "FOLLOW_UP_PENDING") else "waiting")
                ),
            },
        ]

        next_followup = None
        if j.state in ("REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_PENDING", "FOLLOW_UP_SCHEDULED"):
            next_followup = {
                "title": "Follow-up Review",
                "status": "Scheduled" if j.state == "FOLLOW_UP_SCHEDULED" else ("Ready to book" if j.state in ("REPORT_READY", "FOLLOW_UP_PENDING") else "Waiting for lab report"),
                "note": "Confirmed with hospital" if j.state == "FOLLOW_UP_SCHEDULED" else "We will confirm once hospital schedules",
            }

        recovery_notes = []
        for rl in rlogs:
            if rl.outcome == "RECOVERED" and rl.failure_type == "CALL_DROP":
                recovery_notes.append("Your call was cut off. We checked with the hospital and your progress is safe.")
            elif rl.outcome == "RECOVERED" and rl.failure_type == "API_UNAVAILABLE":
                recovery_notes.append("The hospital system was temporarily busy, and your booking is now confirmed.")
            elif rl.outcome == "PENDING_VERIFICATION":
                recovery_notes.append("We are verifying your latest request directly with the hospital before confirming.")

        data: dict[str, Any] = {
            "journey_id": str(j.journey_id),
            "journey_code": j.journey_code,
            "language": j.language,
            "patient_first_name": (pat.full_name.split()[0] if pat and pat.full_name else "Patient"),
            "status_label": PATIENT_STATE_LABELS.get(j.state, "In progress"),
            "status_tone": status_tone,
            "truth_level": truth_level,
            "what_happens_next": what_happens_next,
            "steps": steps,
            "completed": completed,
            "pending": pending,
            "appointment": appt_card,
            "report": report_card,
            "next_followup": next_followup,
            "recovery_notes": recovery_notes,
        }
        if actor.role in ("staff", "admin"):
            events = await uow.events.list_for_journey(j.journey_id, limit=50)
            data["technical_details"] = {
                "state": j.state,
                "last_verified_state": j.last_verified_state,
                "needs_human": j.needs_human,
                "events": [
                    {"seq": e.seq, "event_type": e.event_type, "from": e.from_state, "to": e.to_state, "ts": e.created_at.isoformat()}
                    for e in events
                ],
            }
        return data


@router.get("/journeys/by-code/{journey_code}/passport")
async def get_passport_by_code(
    journey_code: str,
    actor: Actor = Depends(require_roles("patient", "caregiver", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get_by_code(journey_code)
        if j is None:
            raise NotFound("Journey not found")
        jid = j.journey_id
    return await get_passport(jid, actor=actor, uow_factory=uow_factory)


@router.post("/journeys/{journey_id}/checkpoints", status_code=201)
async def save_checkpoint(
    journey_id: UUID,
    body: CheckpointIn,
    actor: Actor = Depends(require_roles("voice_agent", "system", "staff")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    if body.kind != "INTENT":
        raise Forbidden("VERIFIED checkpoints are engine-only", code="VERIFIED_RESERVED")
    if len(json.dumps(body.data).encode("utf-8")) > 2048:
        raise ValidationErrorJG("Checkpoint data exceeds 2 KB limit")
    filtered_data = {k: v for k, v in body.data.items() if k in WHITELISTED_CHECKPOINT_KEYS}
    async with uow_factory() as uow:
        j = await uow.journeys.lock(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        ckpt = await uow.checkpoints.save(
            j,
            kind="INTENT",
            state=body.state or j.state,
            data=filtered_data,
            verification_source="NONE",
            session_id=body.session_id,
        )
        return {
            "checkpoint_id": str(ckpt.checkpoint_id),
            "seq": ckpt.seq,
            "kind": ckpt.kind,
            "verified": ckpt.verified,
            "saved": True,
        }


@router.get("/journeys/{journey_id}/checkpoints/latest")
async def get_latest_checkpoint(
    journey_id: UUID,
    kind: str | None = None,
    actor: Actor = Depends(require_roles("staff", "admin", "voice_agent", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        ckpt = await uow.checkpoints.latest(j, kind=kind)
        if ckpt is None:
            raise NotFound("No checkpoint found")
        return {
            "checkpoint_id": str(ckpt.checkpoint_id),
            "seq": ckpt.seq,
            "kind": ckpt.kind,
            "state": ckpt.state,
            "data": ckpt.data,
            "verified": ckpt.verified,
            "verification_source": ckpt.verification_source,
            "created_at": ckpt.created_at.isoformat(),
        }


@router.get("/journeys/{journey_id}/events")
async def list_events(
    journey_id: UUID,
    type: str | None = None,
    limit: int = Query(default=100, le=500),
    actor: Actor = Depends(require_roles("patient", "staff", "admin", "judge", "system")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        rows = await uow.events.list_for_journey(j.journey_id, event_type=type, limit=limit)
        is_staff = actor.role in ("staff", "admin", "system", "judge")
        return {
            "items": [
                {
                    "event_id": e.event_id,
                    "seq": e.seq,
                    "event_type": e.event_type,
                    "from_state": e.from_state,
                    "to_state": e.to_state,
                    "actor_type": e.actor_type,
                    "source": e.source,
                    "payload": e.payload if is_staff else {},
                    "created_at": e.created_at.isoformat(),
                }
                for e in rows
            ]
        }


@router.get("/journeys/{journey_id}/tasks")
async def list_tasks(
    journey_id: UUID,
    status: str | None = None,
    actor: Actor = Depends(require_roles("patient", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        assert_journey_access(actor, j)
        tasks = await uow.tasks.list_for_journey(j.journey_id, status=status)
        return {
            "items": [
                {
                    "task_id": str(t.task_id),
                    "task_type": t.task_type,
                    "status": t.status,
                    "depends_on_type": t.depends_on_type,
                    "depends_on_ref": t.depends_on_ref,
                    "attempts": t.attempts,
                    "max_attempts": t.max_attempts,
                    "next_attempt_at": t.next_attempt_at.isoformat() if t.next_attempt_at else None,
                    "last_error": t.last_error,
                }
                for t in tasks
            ]
        }


@router.patch("/tasks/{task_id}")
async def patch_task(
    task_id: UUID,
    body: TaskActionIn,
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    booking_svc: BookingService = Depends(get_booking_service),
) -> dict[str, Any]:
    if not body.note.strip():
        raise ValidationErrorJG("Written note is required")
    async with uow_factory() as uow:
        t = await uow.tasks.get_for_update(task_id)
        if t is None:
            raise NotFound("Task not found")
        j = await uow.journeys.lock(t.journey_id)
        assert j is not None
        if body.action == "CANCEL":
            if t.status in ("DONE", "CANCELLED"):
                raise InvalidTransition("Task is already closed")
            t.status = "CANCELLED"
            t.last_error = body.note
        elif body.action == "RESOLVE":
            await uow.tasks.mark_done(t)
        elif body.action == "RETRY_NOW":
            if t.request_id is None:
                raise InvalidTransition("Only booking tasks can be retried")
            t.status = "RETRY_SCHEDULED"
            t.next_attempt_at = datetime.now(timezone.utc)
            t.locked_until = None
        await uow.events.append(
            j,
            f"TASK_{body.action}",
            actor=actor,
            source="DASHBOARD",
            payload={"task_id": str(t.task_id), "reason": body.note},
        )
        tid = t.task_id
    if body.action == "RETRY_NOW":
        await booking_svc.run_task(tid)
    async with uow_factory() as uow:
        t_after = await uow.tasks.get(tid)
        assert t_after is not None
        return {"task_id": str(t_after.task_id), "status": t_after.status, "attempts": t_after.attempts}


@router.post("/sessions", status_code=201)
async def create_session(
    body: CreateSessionIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "system", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.get(body.journey_id)
        if j is None:
            raise NotFound("Journey not found")
        verified_at = datetime.now(timezone.utc) if (body.identity_verified or actor.identity_verified) else None
        sess = await uow.sessions.create(
            journey_id=j.journey_id,
            livekit_room=body.livekit_room,
            channel=body.channel,
            identity_verified_at=verified_at,
        )
        return {
            "session_id": str(sess.session_id),
            "journey_id": str(sess.journey_id),
            "livekit_room": sess.livekit_room,
            "channel": sess.channel,
        }


@router.post("/sessions/{session_id}/heartbeat", status_code=204)
async def session_heartbeat(
    session_id: UUID,
    actor: Actor = Depends(require_roles("voice_agent", "system")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> Response:
    async with uow_factory() as uow:
        sess = await uow.sessions.heartbeat(session_id)
        if sess is None:
            raise NotFound("Session not found")
    return Response(status_code=204)


@router.post("/journeys/{journey_id}/takeover")
async def staff_takeover(
    journey_id: UUID,
    body: TakeoverIn,
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    async with uow_factory() as uow:
        j = await uow.journeys.lock(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        j.needs_human = True
        await uow.tasks.suspend_routine(j.journey_id)
        await uow.events.append(
            j,
            "STAFF_TAKEOVER_STARTED",
            actor=actor,
            source="DASHBOARD",
            payload={"reason": body.note},
        )
        return {"journey_id": str(j.journey_id), "needs_human": j.needs_human, "state": j.state}


@router.post("/journeys/{journey_id}/template-delivered", status_code=201)
async def report_template_delivered(
    journey_id: UUID,
    body: TemplateDeliveredIn,
    actor: Actor = Depends(require_roles("voice_agent", "system", "staff", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    if body.template_id in CONFIRMATION_TEMPLATES and not body.verified:
        # Never permit unverified confirmation announcement (G1)
        raise Forbidden("Confirmation template cannot be delivered without verified=true")
    async with uow_factory() as uow:
        j = await uow.journeys.lock(journey_id)
        if j is None:
            raise NotFound("Journey not found")
        ev = await uow.events.append(
            j,
            "TEMPLATE_DELIVERED",
            actor=actor,
            source="VOICE_AGENT",
            payload={
                "template_id": body.template_id,
                "verified": body.verified,
                "request_id": str(body.request_id) if body.request_id else None,
            },
            correlation_id=body.request_id,
        )
        return {"event_id": ev.event_id, "template_id": body.template_id}
