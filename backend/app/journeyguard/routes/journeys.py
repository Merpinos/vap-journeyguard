from datetime import datetime, timedelta, timezone
import json
from typing import Any
from uuid import UUID, uuid4

import asyncpg
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, assert_journey_access, can_access_journey, require_roles
from app.journeyguard.deps.services import get_booking_service, get_gateway, get_uow_factory
from app.journeyguard.gateways.hospital_gateway import HospitalGateway
from app.journeyguard.models import Patient, PatientJourney
from app.journeyguard.routes.front_desk import latest_intake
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
from app.journeyguard.simulation.lab_records import is_sim_slot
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


IST_TZ = timezone(timedelta(hours=5, minutes=30))


def _enrich_slot_ist(slot: dict[str, Any]) -> dict[str, Any]:
    out = dict(slot)
    raw = out.get("starts_at")
    if raw:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            dt_ist = dt.astimezone(IST_TZ)
            out["display_time_ist"] = dt_ist.strftime("%d %b %Y, %I:%M %p IST")
            out["time_12h"] = dt_ist.strftime("%I:%M %p").lstrip("0")
            out["time_24h"] = dt_ist.strftime("%H:%M")
            out["date_ist"] = dt_ist.strftime("%Y-%m-%d")
        except ValueError:
            pass
    return out


def _asyncpg_admin_dsn() -> str:
    return settings.ADMIN_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")


@router.get("/slots")
async def list_available_slots(
    doctor_id: str | None = None,
    department: str | None = None,
    only_open: bool = False,
    actor: Actor = Depends(require_roles("patient", "caregiver", "voice_agent", "staff", "admin", "judge")),
    gateway: HospitalGateway = Depends(get_gateway),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Fetch doctor appointment slots via HospitalGateway with IST formatting.

    A slot the hospital still shows OPEN but another patient's booking is waiting on (sent, being retried or
    verified) is reported as HELD, so it is never offered to a second caller. Simulation Lab slots are left out.
    """
    async with uow_factory() as uow:
        held = await uow.requests.inflight_slot_ids()
    slots = []
    for raw in await gateway.list_slots(doctor_id=doctor_id):
        if is_sim_slot(raw):
            continue
        slot = _enrich_slot_ist(raw)
        if slot.get("status") == "OPEN" and slot.get("slot_id") in held:
            slot["status"] = "HELD"
        slots.append(slot)
    if department:
        dept_l = department.strip().lower()
        # Whole-name match: a substring test would let "ENT" match "GastroENTerology".
        slots = [s for s in slots if str(s.get("department", "")).strip().lower() == dept_l]
    if only_open:
        slots = [s for s in slots if s.get("status") == "OPEN"]
    return {"slots": slots}


@router.get("/patients")
async def list_patients(
    limit: int = Query(default=50, le=100),
    phone: str | None = Query(default=None, description="Exact 10-digit registered phone (caller verification)"),
    actor: Actor = Depends(require_roles("patient", "caregiver", "voice_agent", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """List patients and their active/latest JourneyGuard state for UI identity switching.

    Records are filtered to what the actor may see: a patient or caregiver only sees their own
    patient, a judge only synthetic journeys. Inaccessible records are skipped, not 403'd.
    """
    sees_all = actor.role in ("staff", "admin", "system", "engine", "worker", "voice_agent")
    async with uow_factory() as uow:
        stmt = select(Patient).order_by(Patient.patient_id.asc())
        if phone:
            # Bounded by the phone filter; the limit is applied after sorting by recency below.
            stmt = stmt.where(Patient.phone == "".join(ch for ch in phone if ch.isdigit())[-10:])
        else:
            stmt = stmt.limit(limit)
        p_rows = (await uow.session.execute(stmt)).scalars().all()
        items: list[dict[str, Any]] = []
        for pat in p_rows:
            j = await uow.journeys.get_active_for_patient(pat.patient_id)
            if j is None:
                j_rows = (
                    await uow.session.execute(
                        select(PatientJourney)
                        .where(PatientJourney.patient_id == pat.patient_id)
                        .order_by(PatientJourney.opened_at.desc())
                        .limit(1)
                    )
                ).scalars().all()
                j = j_rows[0] if j_rows else None
            if j is None:
                if not sees_all and actor.patient_id != pat.patient_id:
                    continue
            elif not can_access_journey(actor, j):
                continue
            items.append(
                {
                    "patient_id": pat.patient_id,
                    "full_name": pat.full_name,
                    "phone": pat.phone,
                    "language": pat.language,
                    "journey_id": str(j.journey_id) if j else None,
                    "journey_code": j.journey_code if j else None,
                    "state": j.state if j else None,
                    "needs_human": bool(j.needs_human) if j else False,
                    "is_synthetic": bool(j.is_synthetic) if j else False,
                    "journey_opened_at": j.opened_at.isoformat() if j and j.opened_at else None,
                }
            )
        if phone:
            # Several records can share a phone (re-registration, family members): newest journey first,
            # so caller verification lands on the record the caller is actually using.
            items.sort(key=lambda it: it["journey_opened_at"] or "", reverse=True)
            items = items[:limit]
        return {"items": items}


@router.get("/patients/{patient_id}/record")
async def get_patient_record(
    patient_id: str,
    actor: Actor = Depends(require_roles("patient", "caregiver", "voice_agent", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    gateway: HospitalGateway = Depends(get_gateway),
) -> dict[str, Any]:
    """Return the complete PostgreSQL stored record for a patient across schemas."""
    async with uow_factory() as uow:
        pat = await uow.patients.get_patient(patient_id)
        if pat is None:
            raise NotFound("Patient not found")
        j_rows = (
            await uow.session.execute(
                select(PatientJourney)
                .where(PatientJourney.patient_id == patient_id)
                .order_by(PatientJourney.opened_at.desc())
            )
        ).scalars().all()
        if not j_rows and actor.role in ("patient", "caregiver") and actor.sub != patient_id:
            raise Forbidden("Cannot access another patient's record")
        for jr in j_rows:
            assert_journey_access(actor, jr)

        active_j = next((jr for jr in j_rows if jr.closed_at is None), None) or (j_rows[0] if j_rows else None)
        slots = [_enrich_slot_ist(s) for s in await gateway.list_slots()]
        slot_by_id = {s["slot_id"]: s for s in slots}

        req_items: list[dict[str, Any]] = []
        checkpoint_items: list[dict[str, Any]] = []
        report_links: list[dict[str, Any]] = []
        intake: dict[str, Any] | None = None

        if active_j is not None:
            intake = await latest_intake(uow, active_j)
            from app.journeyguard.models import AppointmentRequest, JourneyCheckpoint

            r_rows = (
                await uow.session.execute(
                    select(AppointmentRequest)
                    .where(AppointmentRequest.journey_id == active_j.journey_id)
                    .order_by(AppointmentRequest.created_at.desc())
                )
            ).scalars().all()
            for r in r_rows:
                slot_meta = slot_by_id.get(r.slot_id, {})
                req_items.append(
                    {
                        "request_id": str(r.request_id),
                        "kind": r.kind,
                        "doctor_id": r.doctor_id,
                        "doctor_name": slot_meta.get("doctor_name"),
                        "department": slot_meta.get("department"),
                        "slot_id": r.slot_id,
                        "display_time_ist": slot_meta.get("display_time_ist"),
                        "status": r.status,
                        "verified": r.verified,
                        "hospital_appointment_id": r.hospital_appointment_id,
                        "verification_source": r.verification_source,
                        "created_at": r.created_at.isoformat(),
                    }
                )

            c_rows = (
                await uow.session.execute(
                    select(JourneyCheckpoint)
                    .where(JourneyCheckpoint.journey_id == active_j.journey_id)
                    .order_by(JourneyCheckpoint.seq.desc())
                    .limit(10)
                )
            ).scalars().all()
            checkpoint_items = [
                {
                    "checkpoint_id": str(c.checkpoint_id),
                    "seq": c.seq,
                    "kind": c.kind,
                    "state": c.state,
                    "verified": c.verified,
                    "data": c.data,
                    "created_at": c.created_at.isoformat(),
                }
                for c in c_rows
            ]

            l_rows = await uow.reports.list_for_journey(active_j.journey_id)
            report_links = [
                {
                    "link_id": str(lr.link_id),
                    "hospital_report_id": lr.hospital_report_id,
                    "test_name": lr.test_name,
                    "status": lr.last_known_status,
                    "ready_at": lr.ready_at.isoformat() if lr.ready_at else None,
                }
                for lr in l_rows
            ]

    mock_reports: list[dict[str, Any]] = []
    mock_appointments: list[dict[str, Any]] = []
    try:
        conn = await asyncpg.connect(_asyncpg_admin_dsn())
        try:
            rep_rows = await conn.fetch(
                "SELECT report_id, test_name, status, ready_at FROM mock_hospital.lab_reports WHERE patient_id = $1 ORDER BY report_id",
                patient_id,
            )
            mock_reports = [
                {
                    "report_id": r["report_id"],
                    "test_name": r["test_name"],
                    "status": r["status"],
                    "ready_at": r["ready_at"].isoformat() if r["ready_at"] else None,
                }
                for r in rep_rows
            ]
            apt_rows = await conn.fetch(
                "SELECT a.appointment_id, a.doctor_id, d.name AS doctor_name, d.department, a.slot_id, a.status, a.created_at "
                "FROM mock_hospital.appointments a JOIN mock_hospital.doctors d ON d.doctor_id = a.doctor_id "
                "WHERE a.patient_id = $1 ORDER BY a.created_at DESC",
                patient_id,
            )
            mock_appointments = [
                {
                    "appointment_id": r["appointment_id"],
                    "doctor_id": r["doctor_id"],
                    "doctor_name": r["doctor_name"],
                    "department": r["department"],
                    "slot_id": r["slot_id"],
                    "status": r["status"],
                    "created_at": r["created_at"].isoformat(),
                }
                for r in apt_rows
            ]
        finally:
            await conn.close()
    except Exception:
        pass

    return {
        "patient": {
            "patient_id": pat.patient_id,
            "full_name": pat.full_name,
            "phone": pat.phone,
            "language": pat.language,
        },
        "journey": _serialize_journey(active_j) if active_j else None,
        "all_journeys": [_serialize_journey(jr) for jr in j_rows],
        "appointment_requests": req_items,
        "checkpoints": checkpoint_items,
        "intake": intake,
        "lab_reports": mock_reports or report_links,
        "hospital_appointments": mock_appointments,
        "storage_tables": {
            "patient": "public.patients",
            "journey": "journeyguard.patient_journeys",
            "appointments": "journeyguard.appointment_requests + mock_hospital.appointments",
            "checkpoints": "journeyguard.journey_checkpoints",
            "lab_reports": "mock_hospital.lab_reports + journeyguard.lab_report_links",
        },
    }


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
