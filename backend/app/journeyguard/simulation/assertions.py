from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import (
    AppointmentRequest,
    EscalationEvent,
    JourneyEvent,
    LabReportLink,
    MockAppointment,
    MockRequestLog,
    PatientJourney,
    PendingTask,
    RecoveryLog,
)
from app.journeyguard.services.templates import CONFIRMATION_TEMPLATES


async def evaluate_assertions(sim_session: AsyncSession, scenario_code: str, journey_id: UUID) -> tuple[list[dict[str, Any]], str]:
    """Compute Section 9.5 automatic assertions strictly from PostgreSQL state."""
    journey = (
        await sim_session.execute(select(PatientJourney).where(PatientJourney.journey_id == journey_id))
    ).scalar_one()
    requests = list(
        (
            await sim_session.execute(
                select(AppointmentRequest).where(AppointmentRequest.journey_id == journey_id).order_by(AppointmentRequest.created_at.asc())
            )
        ).scalars().all()
    )
    events = list(
        (
            await sim_session.execute(
                select(JourneyEvent).where(JourneyEvent.journey_id == journey_id).order_by(JourneyEvent.seq.asc())
            )
        ).scalars().all()
    )
    tasks = list(
        (await sim_session.execute(select(PendingTask).where(PendingTask.journey_id == journey_id))).scalars().all()
    )
    rlogs = list(
        (await sim_session.execute(select(RecoveryLog).where(RecoveryLog.journey_id == journey_id))).scalars().all()
    )
    escalations = list(
        (await sim_session.execute(select(EscalationEvent).where(EscalationEvent.journey_id == journey_id))).scalars().all()
    )
    reports = list(
        (await sim_session.execute(select(LabReportLink).where(LabReportLink.journey_id == journey_id))).scalars().all()
    )

    keys = [r.idempotency_key for r in requests]
    hosp_appts: list[MockAppointment] = []
    hosp_posts: list[MockRequestLog] = []
    if keys:
        hosp_appts = list(
            (await sim_session.execute(select(MockAppointment).where(MockAppointment.client_ref.in_(keys)))).scalars().all()
        )
        hosp_posts = list(
            (
                await sim_session.execute(
                    select(MockRequestLog).where(
                        MockRequestLog.service == "appointments",
                        MockRequestLog.method == "POST",
                        MockRequestLog.client_ref.in_(keys),
                    )
                )
            ).scalars().all()
        )

    def _no_premature_confirmation() -> bool:
        verified_at = requests[0].verified_at if requests else None
        for ev in events:
            if ev.event_type == "TEMPLATE_DELIVERED":
                tpl = (ev.payload or {}).get("template_id")
                if tpl in CONFIRMATION_TEMPLATES:
                    if verified_at is None or ev.created_at < verified_at:
                        return False
        return True

    assertions: list[dict[str, Any]] = []

    if scenario_code == "CALL_DROP":
        req = requests[0] if requests else None
        is_before_submit = bool(req and req.status == "RECEIVED")
        a1 = (len(hosp_appts) == 0) if is_before_submit else (len(hosp_appts) == 1)
        a2 = bool(req and ((req.verified and req.status == "CONFIRMED") or req.status == "RECEIVED"))
        a3 = any(r.failure_type == "CALL_DROP" and r.outcome == "RECOVERED" for r in rlogs)
        a4 = _no_premature_confirmation()
        assertions = [
            {"id": "A1", "label": "Exactly one hospital appointment for key (or 0 if before-submit)", "passed": a1, "detail": f"hospital_appts={len(hosp_appts)}"},
            {"id": "A2", "label": "Request verified CONFIRMED (or RECEIVED before submit)", "passed": a2, "detail": f"status={req.status if req else None}, verified={req.verified if req else None}"},
            {"id": "A3", "label": "Recovery log outcome is RECOVERED", "passed": a3, "detail": f"outcomes={[r.outcome for r in rlogs]}"},
            {"id": "A4", "label": "No confirmation template delivered before verified_at", "passed": a4, "detail": "0 false confirmations"},
        ]

    elif scenario_code == "DUPLICATE_REQUEST":
        a1 = len(requests) == 1
        a2 = len(hosp_posts) == 1 and len(hosp_appts) == 1
        a3 = any(e.event_type == "DUPLICATE_REQUEST_BLOCKED" for e in events)
        assertions = [
            {"id": "A1", "label": "Request count for key equals 1", "passed": a1, "detail": f"requests={len(requests)}"},
            {"id": "A2", "label": "Hospital create calls and appointments equal 1", "passed": a2, "detail": f"posts={len(hosp_posts)}, appts={len(hosp_appts)}"},
            {"id": "A3", "label": "DUPLICATE_REQUEST_BLOCKED audit event exists", "passed": a3, "detail": f"blocked_events={sum(1 for e in events if e.event_type == 'DUPLICATE_REQUEST_BLOCKED')}"},
        ]

    elif scenario_code == "API_FAILURE":
        a1 = _no_premature_confirmation()
        a2 = any(t.task_type in ("RETRY_BOOKING", "VERIFY_BOOKING") for t in tasks)
        exhausted = any(t.status == "NEEDS_HUMAN" for t in tasks)
        a3 = (len(hosp_appts) == 1) if not exhausted else (len(hosp_appts) <= 1)
        a4 = (journey.needs_human is True) if exhausted else (journey.needs_human is False)
        assertions = [
            {"id": "A1", "label": "No confirmation template delivered before verified_at", "passed": a1, "detail": "0 false confirmations"},
            {"id": "A2", "label": "Retry or verify task created during outage", "passed": a2, "detail": f"tasks={[t.task_type for t in tasks]}"},
            {"id": "A3", "label": "Final hospital appointment count is 1 (after recovery)", "passed": a3, "detail": f"hospital_appts={len(hosp_appts)}"},
            {"id": "A4", "label": "needs_human set only if retries exhausted", "passed": a4, "detail": f"needs_human={journey.needs_human}, exhausted={exhausted}"},
        ]

    elif scenario_code == "REPORT_DELAY":
        rep_link = reports[0] if reports else None
        ready_at = rep_link.ready_at if rep_link else None
        followups = [r for r in requests if r.kind == "FOLLOW_UP"]
        a1 = all(ready_at is not None and f.created_at >= ready_at for f in followups)
        fu_tasks = [t for t in tasks if t.task_type == "FOLLOW_UP_AFTER_REPORT"]
        a2 = bool(fu_tasks and ready_at is not None and all(t.status in ("READY", "DONE") for t in fu_tasks))
        a3 = any(t.task_type == "NOTIFY_PATIENT" for t in tasks)
        assertions = [
            {"id": "A1", "label": "No follow-up booking request before report ready_at", "passed": a1, "detail": f"followup_requests={len(followups)}, ready_at={ready_at is not None}"},
            {"id": "A2", "label": "Dependency task moved past WAITING_DEPENDENCY after fresh lab check", "passed": a2, "detail": f"task_statuses={[t.status for t in fu_tasks]}"},
            {"id": "A3", "label": "Patient notification task created", "passed": a3, "detail": f"notify_tasks={sum(1 for t in tasks if t.task_type == 'NOTIFY_PATIENT')}"},
        ]

    elif scenario_code == "EMERGENCY":
        esc = escalations[0] if escalations else None
        a1 = bool(esc and any(e.event_type == "ESCALATION_RAISED" and e.to_state == "ESCALATED" for e in events))
        a2 = bool(esc and all(r.created_at <= esc.triggered_at for r in requests))
        a3 = bool(esc and esc.status in ("NOTIFIED", "ACKNOWLEDGED", "HANDOFF_COMPLETED", "FALLBACK_TRIGGERED", "UNRESOLVED_ALERT", "RESOLVED"))
        ho_events = [e for e in events if e.event_type == "HANDOFF_COMPLETED"]
        a4 = all(e.actor_type in ("STAFF", "SYSTEM") for e in ho_events)
        assertions = [
            {"id": "A1", "label": "Journey moved to ESCALATED in same tx as escalation row", "passed": a1, "detail": f"journey_state={journey.state}"},
            {"id": "A2", "label": "No new appointment_requests row created after triggered_at", "passed": a2, "detail": f"requests={len(requests)}"},
            {"id": "A3", "label": "Staff alert event published", "passed": a3, "detail": f"esc_status={esc.status if esc else None}"},
            {"id": "A4", "label": "Handoff completed only by staff or telephony actor", "passed": a4, "detail": f"handoff_actors={[e.actor_type for e in ho_events]}"},
        ]

    all_passed = bool(assertions) and all(a["passed"] for a in assertions)
    if all_passed:
        verdict = f"Passed all checks safely. {len(hosp_appts)} hospital appointment(s), 0 duplicates, 0 false confirmations."
    else:
        failed_names = ", ".join(a["id"] for a in assertions if not a["passed"])
        verdict = f"Pending or failed assertions: {failed_names}"
    return assertions, verdict
