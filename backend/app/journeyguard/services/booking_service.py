from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, WORKER_ACTOR, assert_journey_access
from app.journeyguard.gateways.hospital_gateway import (
    Cancelled,
    Confirmed,
    Found,
    HospitalGateway,
    NotFound as GWNotFound,
    Rejected,
    Unavailable,
    Unknown,
)
from app.journeyguard.models import AppointmentRequest, PatientJourney
from app.journeyguard.schemas.errors import (
    ActiveBookingExists,
    DependencyUnavailable,
    JourneyBlocked,
    NotFound,
    NotRetryable,
    ReportNotReady,
    SlotTaken,
)
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.workflow.guards import TransitionContext
from app.journeyguard.workflow.state_machine import compute_backoff_delay, derive_key
from app.journeyguard.workflow.states import MOVABLE_STATES
from app.journeyguard.services.timefmt import ist_facts, to_ist
from app.journeyguard.simulation.lab_records import is_sim_slot

# Hospital refusals that mean "this time cannot be had", as opposed to "the system is down".
SLOT_REFUSALS = {"SLOT_TAKEN": "T-SLOT-TAKEN"}


@dataclass
class BookCommand:
    doctor_id: str
    slot_id: str
    kind: str = "INITIAL"
    slot_start: datetime | None = None
    report_id: str | None = None


@dataclass
class BookingResult:
    request_id: UUID
    journey_code: str
    status: str
    verified: bool
    duplicate: bool
    journey_state: str
    appointment: dict[str, Any] | None
    next_retry_at: datetime | None
    template_id: str
    facts: dict[str, Any]
    reason: str | None = None
    alternatives: list[dict[str, Any]] | None = None

    @classmethod
    def from_request(
        cls,
        req: AppointmentRequest,
        journey: PatientJourney,
        *,
        duplicate: bool = False,
        next_retry_at: datetime | None = None,
    ) -> "BookingResult":
        snap = req.response_snapshot or {}
        appt = None
        if req.status == "CONFIRMED" and req.verified and req.hospital_appointment_id:
            appt = {
                "reference": req.hospital_appointment_id,
                "doctor": snap.get("doctor_name", req.doctor_id),
                "department": snap.get("department", ""),
                "starts_at": snap.get("starts_at", req.slot_start.isoformat()),
            }
            facts = {"doctor": appt["doctor"], **ist_facts(appt["starts_at"]), "ref": req.hospital_appointment_id}
            tpl = "T-ALREADY-BOOKED" if duplicate else "T-CONFIRMED"
        elif req.status == "PENDING_RETRY":
            tpl = "T-SERVICE-DOWN"
            facts = {}
        elif req.status == "UNKNOWN_OUTCOME":
            tpl = "T-PENDING-VERIFY"
            facts = {}
        elif req.status == "NEEDS_HUMAN":
            tpl = "T-HUMAN-REVIEW"
            facts = {}
        elif req.status == "REJECTED":
            # Rejected is final: never tell the caller we will keep trying (that is T-SERVICE-DOWN).
            tpl = SLOT_REFUSALS.get(str(req.last_error_code or ""), "T-SLOT-UNAVAILABLE")
            facts = {}
        else:
            tpl = "T-PENDING-VERIFY"
            facts = {}

        return cls(
            request_id=req.request_id,
            journey_code=journey.journey_code,
            status=req.status,
            verified=bool(req.verified and req.status == "CONFIRMED"),
            duplicate=duplicate,
            journey_state=journey.state,
            appointment=appt,
            next_retry_at=next_retry_at,
            template_id=tpl,
            facts=facts,
            reason=req.last_error_code if req.status in ("REJECTED", "PENDING_RETRY", "UNKNOWN_OUTCOME", "NEEDS_HUMAN") else None,
        )

    def to_response(self) -> dict[str, Any]:
        return {
            "request_id": str(self.request_id),
            "journey_code": self.journey_code,
            "status": self.status,
            "verified": self.verified,
            "duplicate": self.duplicate,
            "journey_state": self.journey_state,
            "appointment": self.appointment,
            "next_retry_at": self.next_retry_at.isoformat() if self.next_retry_at else None,
            "voice": {"template_id": self.template_id, "facts": self.facts},
            "reason": self.reason,
            "alternatives": self.alternatives,
        }


class _SlotHeld(Exception):
    """Another patient's booking for this slot is already in flight (uq_inflight_request_per_slot)."""


class BookingService:
    """Idempotent booking service enforcing G1, G2, G3, and Rule R-APPLY (Sections 7.3, 10.5, 12.5)."""

    def __init__(
        self,
        uow_factory: Any,
        gateway: HospitalGateway,
        queue: EventBusAndQueue,
        mover: JourneyMover,
        worker_id: str = "worker-1",
    ) -> None:
        self.uow = uow_factory
        self.gateway = gateway
        self.queue = queue
        self.mover = mover
        self.worker_id = worker_id

    async def _require_report_ready(self, journey_id: UUID, actor: Actor, report_id: str | None) -> str:
        # Resolve linked report ID if omitted, then check lab API outside any open DB transaction
        resolved_report_id = report_id
        if resolved_report_id is None:
            async with self.uow() as uow:
                links = await uow.reports.list_for_journey(journey_id)
                if not links:
                    raise ReportNotReady("No diagnostic report is linked for follow-up yet")
                resolved_report_id = links[0].hospital_report_id

        status = await self.gateway.get_report_status(resolved_report_id)
        if status == "READY":
            async with self.uow() as uow:
                await uow.reports.mark_ready(journey_id, resolved_report_id)
            return resolved_report_id

        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "CANCELLED"):
                raise JourneyBlocked(j.state)
            await uow.reports.upsert_status(j.journey_id, resolved_report_id, status if status != "UNREACHABLE" else "PENDING")
            await uow.tasks.create_unique(
                j,
                "FOLLOW_UP_AFTER_REPORT",
                dedupe=f"FOLLOWUP:{j.journey_code}:{resolved_report_id}",
                status="WAITING_DEPENDENCY",
                depends_on_type="LAB_REPORT",
                depends_on_ref=resolved_report_id,
            )
            if j.state == "VISIT_COMPLETED":
                await self.mover.move(uow, j, "REPORT_PENDING", actor, event="REPORT_TRACKING_STARTED", verified_lifecycle=True)
        raise ReportNotReady(
            f"Report {resolved_report_id} is {status}; follow-up cannot be booked yet",
            details={"report_id": resolved_report_id, "lab_status": status},
        )

    async def request_booking(self, journey_id: UUID, actor: Actor, cmd: BookCommand) -> BookingResult:
        """Book a slot. Many callers may race for one slot: exactly one gets it.

        The database lets only one patient's request be in flight per slot, so a second caller is refused at
        once (SlotTaken, 409) without reaching the hospital; the hospital then lets only one confirmed
        appointment exist per slot and one slot per doctor and time. A caller who loses either race gets
        the nearest bookable alternatives, and nothing is booked for them.
        """
        try:
            result = await self._request_booking(journey_id, actor, cmd)
        except _SlotHeld:
            await self._record_slot_refusal(journey_id, actor, cmd)
            raise SlotTaken(
                "Another patient is booking this slot right now",
                details={
                    "slot_id": cmd.slot_id,
                    "doctor_id": cmd.doctor_id,
                    "alternatives": await self.slot_alternatives(cmd.slot_id, cmd.doctor_id),
                },
            )
        if result.status == "REJECTED":
            result.alternatives = await self.slot_alternatives(cmd.slot_id, cmd.doctor_id)
        return result

    async def _record_slot_refusal(self, journey_id: UUID, actor: Actor, cmd: BookCommand) -> None:
        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            if j is not None:
                await uow.events.append(
                    j,
                    "SLOT_HELD_BY_ANOTHER_PATIENT",
                    actor=actor,
                    source="IDEMPOTENCY",
                    payload={"slot_id": cmd.slot_id, "doctor_id": cmd.doctor_id},
                )

    async def slot_alternatives(self, slot_id: str, doctor_id: str, limit: int = 3) -> list[dict[str, Any]]:
        """The nearest bookable times to a slot the caller could not have.

        Up to two with the same doctor and one with another doctor of the same department, closest in time
        first. Never the refused slot, a past time, a Simulation Lab slot, or a slot another patient's
        booking is holding.
        """
        try:
            slots = await self.gateway.list_slots(doctor_id=None)
        except Exception:
            return []
        async with self.uow() as uow:
            held = await uow.requests.inflight_slot_ids()
        now = datetime.now(timezone.utc)
        refused = next((s for s in slots if s.get("slot_id") == slot_id), None) or {}
        anchor = to_ist(refused.get("starts_at")) or now
        department = refused.get("department")

        def start(s: dict[str, Any]) -> datetime | None:
            return to_ist(s.get("starts_at"))

        bookable = [
            s for s in slots
            if s.get("status") == "OPEN" and s.get("slot_id") != slot_id and s.get("slot_id") not in held
            and not is_sim_slot(s) and (start(s) or now) > now
        ]
        closeness = lambda s: abs(((start(s) or now) - anchor).total_seconds())  # noqa: E731
        same_doctor = sorted((s for s in bookable if s.get("doctor_id") == doctor_id), key=closeness)
        colleagues = sorted(
            (s for s in bookable if s.get("doctor_id") != doctor_id and department and s.get("department") == department),
            key=closeness,
        )
        picks = same_doctor[:2] + colleagues[:1]
        picks += [s for s in same_doctor[2:] + colleagues[1:]][: max(0, limit - len(picks))]
        out = []
        for s in picks[:limit]:
            out.append({
                "slot_id": s.get("slot_id"),
                "doctor_id": s.get("doctor_id"),
                "doctor_name": s.get("doctor_name"),
                "department": s.get("department"),
                "starts_at": s.get("starts_at"),
                **ist_facts(s.get("starts_at")),
            })
        return out

    async def _request_booking(self, journey_id: UUID, actor: Actor, cmd: BookCommand) -> BookingResult:
        if cmd.kind == "FOLLOW_UP":
            # Fresh lab check (D1) before creating any follow-up request
            async with self.uow() as uow_check:
                j_check = await uow_check.journeys.get(journey_id)
                if j_check is None:
                    raise NotFound("Journey not found")
                assert_journey_access(actor, j_check, required_scope="BOOKING")
                if j_check.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "CANCELLED"):
                    raise JourneyBlocked(j_check.state)
            await self._require_report_ready(journey_id, actor, cmd.report_id)

        req_to_submit: AppointmentRequest | None = None
        async with self.uow() as uow:
            # ---- TX1 (short): lock journey, verify access, enforce L1/L2/L4, write INTENT
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            assert_journey_access(actor, j, required_scope="BOOKING")
            if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "CANCELLED"):
                raise JourneyBlocked(f"Journey is blocked in state {j.state}")

            other_active = await uow.requests.active_for_journey_other_slot(j.journey_id, cmd.kind, cmd.slot_id)
            if other_active is not None:
                raise ActiveBookingExists(
                    "Another booking request is already active for this journey",
                    details={"existing_request_id": str(other_active.request_id), "slot_id": other_active.slot_id},
                )

            epoch = await uow.requests.next_epoch(j.journey_id, cmd.kind, cmd.slot_id)
            key = derive_key(j.journey_id, cmd.kind, cmd.doctor_id, cmd.slot_id, epoch)
            # Without a time from the caller this is a placeholder; the hospital's confirmed time replaces it.
            slot_start = cmd.slot_start or datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
            fields = dict(
                journey_id=j.journey_id,
                patient_id=j.patient_id,
                kind=cmd.kind,
                doctor_id=cmd.doctor_id,
                slot_id=cmd.slot_id,
                slot_start=slot_start,
                idempotency_key=key,
                # Inserted as SUBMITTING (not RECEIVED) so the one-in-flight-request-per-slot index refuses a
                # racing second patient right here, inside the savepoint, rather than at commit.
                status="SUBMITTING",
            )
            try:
                async with uow.nested():
                    req, created = await uow.requests.insert_if_absent(**fields)
            except IntegrityError:
                req = await uow.requests.active_for_slot(j.patient_id, cmd.slot_id)
                if req is None:
                    if await uow.requests.inflight_for_slot(cmd.slot_id) is None:
                        raise
                    raise _SlotHeld()
                created = False

            if not created:
                await uow.events.append(
                    j,
                    "DUPLICATE_REQUEST_BLOCKED",
                    actor=actor,
                    source="IDEMPOTENCY",
                    payload={"request_id": str(req.request_id), "status": req.status, "slot_id": req.slot_id},
                    correlation_id=req.request_id,
                )
                await uow.recovery.log(
                    j,
                    "DUPLICATE_REQUEST",
                    detected_by="IDEMPOTENCY",
                    action="DUPLICATE_BLOCKED",
                    outcome="RECOVERED",
                    details={"request_id": str(req.request_id)},
                )
                return BookingResult.from_request(req, j, duplicate=True)

            if cmd.kind == "INITIAL":
                if j.state == "REGISTERED":
                    await self.mover.move(
                        uow,
                        j,
                        "APPOINTMENT_REQUESTED",
                        actor,
                        event="BOOKING_REQUESTED",
                        cid=req.request_id,
                    )
                if j.state == "APPOINTMENT_REQUESTED":
                    await self.mover.move(
                        uow,
                        j,
                        "APPOINTMENT_PROCESSING",
                        actor,
                        event="BOOKING_SUBMITTED",
                        cid=req.request_id,
                    )
            await uow.checkpoints.save(
                j,
                kind="INTENT",
                data={"request_id": str(req.request_id), "doctor_id": cmd.doctor_id, "slot_id": cmd.slot_id},
            )
            req.status = "SUBMITTING"
            req.attempt_count += 1
            req.updated_at = datetime.now(timezone.utc)
            req_to_submit = req

        # TX1 is committed. External call happens with NO database transaction open.
        assert req_to_submit is not None
        outcome = await self.gateway.create_appointment(
            req_to_submit.idempotency_key,
            req_to_submit.patient_id,
            req_to_submit.doctor_id,
            req_to_submit.slot_id,
        )
        return await self.apply_outcome(
            journey_id,
            req_to_submit.request_id,
            outcome,
            actor,
            source="HOSPITAL_API",
        )

    async def apply_in_tx(
        self,
        uow: Any,
        j: PatientJourney,
        req: AppointmentRequest,
        outcome: Confirmed | Found,
        actor: Actor,
        source: str,
    ) -> None:
        src = "RECONCILIATION" if isinstance(outcome, Found) else source
        req.mark_confirmed(outcome.appointment_id, source=src, snapshot=outcome.raw)
        await uow.events.append(
            j,
            "APPOINTMENT_VERIFIED",
            actor=actor,
            source=src,
            payload={
                "appointment_id": outcome.appointment_id,
                "request_id": str(req.request_id),
                "verification_source": src,
            },
            correlation_id=req.request_id,
        )
        target = "APPOINTMENT_CONFIRMED" if req.kind == "INITIAL" else "FOLLOW_UP_SCHEDULED"
        await uow.checkpoints.save(
            j,
            kind="VERIFIED",
            state=target,
            data={"request_id": str(req.request_id), "appointment_id": outcome.appointment_id},
            verification_source=src,
        )
        # Rule R-APPLY (Section 12.5): always record fact & last_verified_state;
        # only transition journey.state if in MOVABLE_STATES (never overwrite INTERRUPTED or ESCALATED).
        if j.state in MOVABLE_STATES:
            await self.mover.move(
                uow,
                j,
                target,
                actor,
                event=target,
                source=src,
                ctx=TransitionContext(actor_role=actor.role, request=req),
                cid=req.request_id,
                verified_lifecycle=True,
            )
        else:
            j.last_verified_state = target
            j.updated_at = datetime.now(timezone.utc)

        if req.kind == "INITIAL":
            await uow.tasks.create_unique(
                j,
                "PREPARATION_INSTRUCTIONS",
                dedupe=f"PREP:{j.journey_code}:{req.request_id}",
                status="PENDING",
                depends_on_type="APPOINTMENT_REQUEST",
                depends_on_ref=str(req.request_id),
                request_id=req.request_id,
            )
        await uow.tasks.close_for_request(req.request_id)

    async def apply_outcome(
        self,
        journey_id: UUID,
        request_id: UUID,
        outcome: Confirmed | Found | Rejected | Unavailable | Unknown,
        actor: Actor,
        source: str,
    ) -> BookingResult:
        next_retry_at: datetime | None = None
        async with self.uow() as uow:
            # ---- TX2 (short)
            j = await uow.journeys.lock(journey_id)
            assert j is not None
            req = await uow.requests.get_for_update(request_id)
            assert req is not None
            if req.status == "CONFIRMED":
                return BookingResult.from_request(req, j)

            initial = req.kind == "INITIAL"
            if isinstance(outcome, (Confirmed, Found)):
                await self.apply_in_tx(uow, j, req, outcome, actor, source)
                for ftype in ("API_UNAVAILABLE", "RESPONSE_LOST"):
                    rlog = await uow.recovery.current_or_open(j, ftype, detected_by="GATEWAY")
                    # Close only if it already existed before (check if recovery_action != 'RECOVERY_STARTED' or just close open ones)
                    if rlog.recovery_action != "RECOVERY_STARTED":
                        await uow.recovery.close(rlog, outcome="RECOVERED", action="RETRIED_CONFIRMED")
                # Close any open API/response recovery logs cleanly
                open_logs = await uow.recovery.list_logs(journey_id=j.journey_id, outcome="IN_PROGRESS")
                for ol in open_logs:
                    if ol.failure_type in ("API_UNAVAILABLE", "RESPONSE_LOST"):
                        await uow.recovery.close(ol, outcome="RECOVERED", action="RETRIED_CONFIRMED")
                    else:
                        # Clean up synthetic helper row if just created above
                        await uow.recovery.close(ol, outcome="RECOVERED", action="CONFIRMED")
            elif isinstance(outcome, Rejected):
                # Parked for retry or verification, or found by a background job: the caller was told we would
                # keep trying and is no longer on the line, so a person must call them back with another time.
                caller_gone = req.status in ("PENDING_RETRY", "UNKNOWN_OUTCOME") or getattr(actor, "role", "") == "worker"
                req.status = "REJECTED"
                req.last_error_code = outcome.code
                req.updated_at = datetime.now(timezone.utc)
                await uow.events.append(
                    j,
                    "HOSPITAL_CALL_REJECTED",
                    actor=actor,
                    source=source,
                    payload={"request_id": str(req.request_id), "error_code": outcome.code},
                    correlation_id=req.request_id,
                )
                if initial and j.state == "APPOINTMENT_PROCESSING":
                    await self.mover.move(
                        uow,
                        j,
                        "APPOINTMENT_REQUESTED",
                        actor,
                        event="SLOT_REJECTED_CHOOSE_AGAIN",
                        ctx=TransitionContext(actor_role=actor.role, request=req, slot_taken_rejected=True),
                        cid=req.request_id,
                    )
                await uow.tasks.close_for_request(req.request_id)
                if caller_gone:
                    j.needs_human = True
                    if j.state in ("SERVICE_UNAVAILABLE", "PENDING_VERIFICATION", "RECOVERY_IN_PROGRESS"):
                        await self.mover.move(
                            uow,
                            j,
                            "HUMAN_REVIEW_REQUIRED",
                            actor,
                            event="BOOKING_REFUSED_AFTER_RETRY",
                            cid=req.request_id,
                            payload={"error_code": outcome.code},
                        )
                    await uow.tasks.create_unique(
                        j,
                        "STAFF_REVIEW",
                        dedupe=f"STAFF-REVIEW:REFUSED:{req.request_id}",
                        status="NEEDS_HUMAN",
                        request_id=req.request_id,
                        payload={
                            "reason": outcome.code,
                            "template_id": "T-HUMAN-REVIEW",
                            "note": "The hospital refused this slot after the caller was told we would keep trying. "
                                    "Call them back and offer another time.",
                        },
                    )
            elif isinstance(outcome, Unavailable):
                req.status = "PENDING_RETRY"
                req.last_error_code = outcome.code
                req.updated_at = datetime.now(timezone.utc)
                task = await uow.tasks.create_retry(j, req, kind="RETRY_BOOKING")
                next_retry_at = task.next_attempt_at
                ev = await uow.events.append(
                    j,
                    "HOSPITAL_CALL_FAILED",
                    actor=actor,
                    source="GATEWAY",
                    payload={"request_id": str(req.request_id), "error_code": outcome.code},
                    correlation_id=req.request_id,
                )
                await uow.recovery.log(
                    j,
                    "API_UNAVAILABLE",
                    detected_by="GATEWAY",
                    action="PARKED_FOR_RETRY",
                    outcome="IN_PROGRESS",
                    trigger_event_id=ev.event_id,
                )
                if initial and j.state in MOVABLE_STATES and j.state != "SERVICE_UNAVAILABLE":
                    await self.mover.move(
                        uow,
                        j,
                        "SERVICE_UNAVAILABLE",
                        actor,
                        event="SERVICE_UNAVAILABLE",
                        cid=req.request_id,
                    )
                tid = str(task.task_id)
                uow.after_commit(lambda: self.queue.enqueue("retry_task", tid, _defer_by=settings.JG_RETRY_BASE_S))
            else:
                req.status = "UNKNOWN_OUTCOME"
                req.last_error_code = outcome.code
                req.updated_at = datetime.now(timezone.utc)
                task = await uow.tasks.create_retry(j, req, kind="VERIFY_BOOKING")
                next_retry_at = task.next_attempt_at
                ev = await uow.events.append(
                    j,
                    "HOSPITAL_CALL_AMBIGUOUS",
                    actor=actor,
                    source="GATEWAY",
                    payload={"request_id": str(req.request_id), "error_code": outcome.code},
                    correlation_id=req.request_id,
                )
                await uow.recovery.log(
                    j,
                    "RESPONSE_LOST",
                    detected_by="GATEWAY",
                    action="PARKED_FOR_VERIFICATION",
                    outcome="IN_PROGRESS",
                    trigger_event_id=ev.event_id,
                )
                if initial and j.state in MOVABLE_STATES and j.state != "PENDING_VERIFICATION":
                    await self.mover.move(
                        uow,
                        j,
                        "PENDING_VERIFICATION",
                        actor,
                        event="PENDING_VERIFICATION",
                        cid=req.request_id,
                    )
                tid = str(task.task_id)
                uow.after_commit(lambda: self.queue.enqueue("retry_task", tid, _defer_by=settings.JG_VERIFY_FIRST_DELAY_S))

            result = BookingResult.from_request(req, j, next_retry_at=next_retry_at)
            jid = j.journey_id
            uow.after_commit(lambda: self.queue.publish_journey_event(jid))
        return result

    async def verify_request(self, request_id: UUID, actor: Actor) -> BookingResult:
        async with self.uow() as uow:
            req = await uow.requests.get(request_id)
            if req is None:
                raise NotFound("Appointment request not found")
            j = await uow.journeys.get(req.journey_id)
            assert j is not None
            assert_journey_access(actor, j)
            key = req.idempotency_key
            jid = j.journey_id

        found = await self.gateway.find_by_client_ref(key)
        if isinstance(found, Found):
            return await self.apply_outcome(jid, request_id, found, actor, "RECONCILIATION")
        if isinstance(found, GWNotFound):
            async with self.uow() as uow:
                j = await uow.journeys.lock(jid)
                req = await uow.requests.get_for_update(request_id)
                assert j is not None and req is not None
                if j.state == "PENDING_VERIFICATION":
                    await self.mover.move(uow, j, "APPOINTMENT_REQUESTED", actor, event="VERIFY_NOT_FOUND", cid=req.request_id)
                return BookingResult.from_request(req, j)
        raise DependencyUnavailable("Hospital lookup unreachable; state preserved")

    async def trigger_retry_now(self, request_id: UUID, actor: Actor) -> dict[str, Any]:
        task_id: UUID | None = None
        async with self.uow() as uow:
            req = await uow.requests.get_for_update(request_id)
            if req is None:
                raise NotFound("Appointment request not found")
            if req.status not in ("PENDING_RETRY", "UNKNOWN_OUTCOME"):
                raise NotRetryable(f"Request in status {req.status} is not retryable")
            j = await uow.journeys.lock(req.journey_id)
            assert j is not None
            tasks = await uow.tasks.list_for_journey(j.journey_id)
            for t in tasks:
                if t.request_id == req.request_id and t.status in ("PENDING", "RETRY_SCHEDULED", "WAITING_DEPENDENCY"):
                    t.next_attempt_at = datetime.now(timezone.utc)
                    t.locked_until = None
                    task_id = t.task_id
                    break
            if task_id is None:
                kind = "RETRY_BOOKING" if req.status == "PENDING_RETRY" else "VERIFY_BOOKING"
                t = await uow.tasks.create_retry(j, req, kind=kind, delay_s=0)
                task_id = t.task_id
        await self.run_task(task_id)
        async with self.uow() as uow:
            req_after = await uow.requests.get(request_id)
            j_after = await uow.journeys.get(req_after.journey_id)  # type: ignore[union-attr]
            return BookingResult.from_request(req_after, j_after).to_response()  # type: ignore[arg-type]

    async def cancel_request(self, request_id: UUID, actor: Actor) -> dict[str, Any]:
        appt_id: str | None = None
        jid: UUID
        async with self.uow() as uow:
            req = await uow.requests.get_for_update(request_id)
            if req is None:
                raise NotFound("Appointment request not found")
            j = await uow.journeys.lock(req.journey_id)
            assert j is not None
            assert_journey_access(actor, j)
            appt_id = req.hospital_appointment_id
            jid = j.journey_id

        if appt_id:
            res = await self.gateway.cancel_appointment(appt_id)
            if not isinstance(res, Cancelled):
                raise DependencyUnavailable("Could not verify hospital cancellation")

        async with self.uow() as uow:
            j = await uow.journeys.lock(jid)
            req = await uow.requests.get_for_update(request_id)
            assert j is not None and req is not None
            req.status = "CANCELLED"
            req.updated_at = datetime.now(timezone.utc)
            await uow.tasks.close_for_request(req.request_id)
            await uow.events.append(
                j,
                "BOOKING_CANCELLED",
                actor=actor,
                source="ENGINE",
                payload={"request_id": str(req.request_id)},
                correlation_id=req.request_id,
            )
            return {"request_id": str(req.request_id), "status": req.status}

    async def run_task(self, task_id: UUID) -> None:
        async with self.uow() as uow:
            task = await uow.tasks.claim(task_id, worker=self.worker_id, lease_s=60)
            if task is None:
                return
            assert task.request_id is not None
            req = await uow.requests.get_for_update(task.request_id)
            j = await uow.journeys.lock(task.journey_id)
            assert req is not None and j is not None
            if j.state == "ESCALATED" or j.needs_human:
                await uow.tasks.suspend(task)
                return
            if req.status == "CONFIRMED":
                await uow.tasks.mark_done(task)
                return
            idempotency_key = req.idempotency_key
            patient_id = req.patient_id
            doctor_id = req.doctor_id
            slot_id = req.slot_id
            journey_id = j.journey_id
            request_id = req.request_id

        # 1. Reconcile BEFORE any retry (Section 10.5 & FR-4)
        found = await self.gateway.find_by_client_ref(idempotency_key)
        if isinstance(found, Found):
            await self.apply_outcome(journey_id, request_id, found, WORKER_ACTOR, "RECONCILIATION")
            async with self.uow() as uow:
                j = await uow.journeys.lock(journey_id)
                t = await uow.tasks.get_for_update(task_id)
                assert j is not None and t is not None
                await uow.tasks.mark_done(t)
                await uow.events.append(
                    j,
                    "RETRY_SUCCEEDED",
                    actor=WORKER_ACTOR,
                    source="WORKER",
                    payload={"request_id": str(request_id), "appointment_id": found.appointment_id},
                    correlation_id=request_id,
                )
                await uow.tasks.create_unique(
                    j,
                    "NOTIFY_PATIENT",
                    dedupe=f"LATE-CONFIRMED:{request_id}",
                    payload={"template_id": "T-LATE-CONFIRMED", "appointment_id": found.appointment_id},
                    request_id=request_id,
                )
            return

        if isinstance(found, GWNotFound):
            # 2. Safe to create with the exact same idempotency_key
            out = await self.gateway.create_appointment(idempotency_key, patient_id, doctor_id, slot_id)
            if isinstance(out, (Unavailable, Unknown)):
                await self._schedule_next(task_id, out.code)
                return
            await self.apply_outcome(journey_id, request_id, out, WORKER_ACTOR, "HOSPITAL_API")
            async with self.uow() as uow:
                j = await uow.journeys.lock(journey_id)
                t = await uow.tasks.get_for_update(task_id)
                assert j is not None and t is not None
                await uow.tasks.mark_done(t)
                if isinstance(out, Confirmed):
                    await uow.events.append(
                        j,
                        "RETRY_SUCCEEDED",
                        actor=WORKER_ACTOR,
                        source="WORKER",
                        payload={"request_id": str(request_id), "appointment_id": out.appointment_id},
                        correlation_id=request_id,
                    )
                    await uow.tasks.create_unique(
                        j,
                        "NOTIFY_PATIENT",
                        dedupe=f"LATE-CONFIRMED:{request_id}",
                        payload={"template_id": "T-LATE-CONFIRMED", "appointment_id": out.appointment_id},
                        request_id=request_id,
                    )
            return

        # Lookup itself was unreachable
        await self._schedule_next(task_id, found.code)

    async def _schedule_next(self, task_id: UUID, error_code: str) -> None:
        async with self.uow() as uow:
            task = await uow.tasks.get_for_update(task_id)
            if task is None or task.status in ("DONE", "CANCELLED", "SUSPENDED"):
                return
            attempts = task.attempts + 1
            if attempts >= task.max_attempts:
                await self._escalate_to_human_in_tx(uow, task, error_code)
                return
            delay = compute_backoff_delay(
                attempts,
                base_s=settings.JG_RETRY_BASE_S,
                cap_s=settings.JG_RETRY_CAP_S,
                jitter_s=settings.JG_RETRY_JITTER_S,
            )
            await uow.tasks.reschedule(task.task_id, attempts, error_code, delay)
            tid = str(task.task_id)
            uow.after_commit(lambda: self.queue.enqueue("retry_task", tid, _defer_by=delay))

    async def _escalate_to_human_in_tx(self, uow: Any, task: Any, error_code: str) -> None:
        j = await uow.journeys.lock(task.journey_id)
        assert j is not None
        req = await uow.requests.get_for_update(task.request_id) if task.request_id else None
        await uow.tasks.mark_needs_human(task, task.attempts + 1, error_code)
        if req is not None and req.status != "CONFIRMED":
            req.status = "NEEDS_HUMAN"
            req.last_error_code = error_code
            req.updated_at = datetime.now(timezone.utc)
        j.needs_human = True
        if j.state in ("SERVICE_UNAVAILABLE", "PENDING_VERIFICATION", "RECOVERY_IN_PROGRESS"):
            await self.mover.move(
                uow,
                j,
                "HUMAN_REVIEW_REQUIRED",
                WORKER_ACTOR,
                event="RETRY_LIMIT_EXCEEDED",
                cid=task.request_id,
                payload={"error_code": error_code},
            )
        await uow.tasks.create_unique(
            j,
            "STAFF_REVIEW",
            dedupe=f"STAFF-REVIEW:{task.task_id}",
            status="NEEDS_HUMAN",
            request_id=task.request_id,
            payload={"reason": error_code, "template_id": "T-HUMAN-REVIEW"},
        )
        for ol in await uow.recovery.list_logs(journey_id=j.journey_id, outcome="IN_PROGRESS"):
            await uow.recovery.close(ol, outcome="UNRESOLVED_HUMAN", action="ESCALATED_TO_STAFF")

    async def sweep_stuck_requests(self, older_than_s: int = 0) -> int:
        """Repair requests left SUBMITTING after process crash or TX2 rollback (DB-03, DB-04)."""
        async with self.uow() as uow:
            stuck = await uow.requests.stuck_submitting(older_than_s=older_than_s)
            items = [(r.journey_id, r.request_id, r.idempotency_key, r.patient_id, r.doctor_id, r.slot_id) for r in stuck]

        repaired = 0
        for journey_id, request_id, key, pat_id, doc_id, slot_id in items:
            found = await self.gateway.find_by_client_ref(key)
            if isinstance(found, Found):
                await self.apply_outcome(journey_id, request_id, found, WORKER_ACTOR, "RECONCILIATION")
                repaired += 1
            elif isinstance(found, GWNotFound):
                out = await self.gateway.create_appointment(key, pat_id, doc_id, slot_id)
                await self.apply_outcome(journey_id, request_id, out, WORKER_ACTOR, "HOSPITAL_API")
                repaired += 1
        return repaired
