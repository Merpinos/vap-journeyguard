from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.journeyguard.deps.auth import Actor, SYSTEM_ACTOR, can_access_journey
from app.journeyguard.gateways.hospital_gateway import Found, HospitalGateway, NotFound as GWNotFound
from app.journeyguard.models import Patient
from app.journeyguard.schemas.errors import AccessDenied, NotFound
from app.journeyguard.services.booking_service import BookingService
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.workflow.guards import TransitionContext
from app.journeyguard.workflow.states import LIFECYCLE_STATES, TERMINAL_STATES


@dataclass
class RecoveryResult:
    recovery_id: UUID | None
    outcome: str
    target_state: str
    template_id: str
    facts: dict[str, Any]
    resume_prompt: str | None = None

    def to_response(self) -> dict[str, Any]:
        return {
            "recovery_id": str(self.recovery_id) if self.recovery_id else None,
            "outcome": self.outcome,
            "target_state": self.target_state,
            "resume_prompt": self.resume_prompt,
            "voice": {"template_id": self.template_id, "facts": self.facts},
        }


class RecoveryService:
    """Implements call-drop detection and Section 8.5 state restoration after identity verification."""

    def __init__(
        self,
        uow_factory: Any,
        gateway: HospitalGateway,
        queue: EventBusAndQueue,
        mover: JourneyMover,
        bookings: BookingService,
    ) -> None:
        self.uow = uow_factory
        self.gateway = gateway
        self.queue = queue
        self.mover = mover
        self.bookings = bookings

    async def on_disconnect(
        self,
        journey_id: UUID,
        *,
        session_id: UUID | None = None,
        livekit_room: str | None = None,
        end_reason: str = "DROPPED",
        actor: Actor = SYSTEM_ACTOR,
    ) -> dict[str, Any]:
        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")

            sess = None
            if session_id is not None:
                sess = await uow.sessions.get(session_id)
            elif livekit_room is not None:
                sess = await uow.sessions.get_by_room(livekit_room)
            if sess is not None:
                await uow.sessions.mark_ended(sess, end_reason)

            if j.state in TERMINAL_STATES or j.state == "ESCALATED":
                return {"journey_id": str(j.journey_id), "state": j.state, "interrupted": False}

            open_reqs = await uow.requests.open_for_journey(j.journey_id)
            last_verified = await uow.checkpoints.latest(j, "VERIFIED")
            last_intent = await uow.checkpoints.latest_intent_after(j, last_verified)
            has_open_step = bool(open_reqs or last_intent or j.state in LIFECYCLE_STATES)
            if not has_open_step:
                return {"journey_id": str(j.journey_id), "state": j.state, "interrupted": False}

            if j.state != "INTERRUPTED":
                j.resume_state = j.state
                ev = await self.mover.move(
                    uow,
                    j,
                    "INTERRUPTED",
                    actor,
                    event="CALL_DROPPED",
                    source="LIVEKIT" if end_reason == "DROPPED" else "SIMULATOR",
                    ctx=TransitionContext(actor_role=actor.role, has_open_step=True),
                    payload={"session_id": str(sess.session_id)} if sess else {},
                )
                await uow.recovery.log(
                    j,
                    "CALL_DROP",
                    detected_by="LIVEKIT_WEBHOOK",
                    action="INTERRUPTED_SAVED",
                    outcome="IN_PROGRESS",
                    trigger_event_id=ev.event_id,
                )
            return {
                "journey_id": str(j.journey_id),
                "state": j.state,
                "resume_state": j.resume_state,
                "interrupted": True,
            }

    async def recover(
        self,
        journey_id: UUID,
        actor: Actor,
        *,
        session_id: UUID | None = None,
    ) -> RecoveryResult:
        denied = False
        open_escalation = False
        open_reqs = []
        last_intent = None
        confirmed_req = None
        rlog_id: UUID | None = None
        patient_first_name = "there"

        async with self.uow() as uow:
            # ---- TX1
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            if not (actor.identity_verified and can_access_journey(actor, j)):
                await uow.events.append(
                    j,
                    "ACCESS_DENIED_ON_RECOVERY",
                    actor=actor,
                    source="AUTH",
                )
                denied = True
            elif await uow.escalations.open_for(j.journey_id) or j.state == "ESCALATED":
                await uow.events.append(
                    j,
                    "RECOVERY_SKIPPED_OPEN_ESCALATION",
                    actor=actor,
                    source="ENGINE",
                )
                open_escalation = True
            else:
                if session_id is not None:
                    sess = await uow.sessions.get(session_id)
                    if sess is not None and sess.identity_verified_at is None:
                        sess.identity_verified_at = datetime.now(timezone.utc)
                pat: Patient | None = await uow.patients.get_patient(j.patient_id)
                if pat and pat.full_name:
                    patient_first_name = pat.full_name.split()[0]

                last_verified = await uow.checkpoints.latest(j, "VERIFIED")
                last_intent = await uow.checkpoints.latest_intent_after(j, last_verified)
                open_reqs = await uow.requests.open_for_journey(j.journey_id)
                confirmed_req = await uow.requests.latest_confirmed_for_journey(j.journey_id)
                if j.state == "INTERRUPTED":
                    await self.mover.move(uow, j, "RECOVERY_IN_PROGRESS", actor, event="RECOVERY_STARTED")
                rlog = await uow.recovery.current_or_open(j, "CALL_DROP", detected_by="LIVEKIT_WEBHOOK")
                rlog_id = rlog.recovery_id

        if denied:
            raise AccessDenied("Identity verification is required before restoring journey details")
        if open_escalation:
            return RecoveryResult(
                recovery_id=None,
                outcome="ESCALATED",
                target_state="ESCALATED",
                template_id="T-ESCALATION",
                facts={},
            )

        # Ask hospital outside any open transaction
        answers = [(req, await self.gateway.find_by_client_ref(req.idempotency_key)) for req in open_reqs]

        async with self.uow() as uow:
            # ---- TX2
            j = await uow.journeys.lock(journey_id)
            assert j is not None
            rlog = await uow.recovery.current_or_open(j, "CALL_DROP", detected_by="LIVEKIT_WEBHOOK")

            target = j.resume_state if (j.resume_state in LIFECYCLE_STATES) else j.last_verified_state
            template = "T-RECOVERED-RESUME"
            facts: dict[str, Any] = {}
            resume_prompt: str | None = None
            reconciled_confirmed = False

            # Case SR-05: background verifier already confirmed while patient was offline
            if not answers and confirmed_req is not None and j.last_verified_state in ("APPOINTMENT_CONFIRMED", "FOLLOW_UP_SCHEDULED"):
                reconciled_confirmed = True
                target = j.last_verified_state
                template = "T-RECOVERED-CONFIRMED"
                snap = confirmed_req.response_snapshot or {}
                starts_at = str(snap.get("starts_at", confirmed_req.slot_start.isoformat()))
                facts = {
                    "name": patient_first_name,
                    "doctor": snap.get("doctor_name", confirmed_req.doctor_id),
                    "date": starts_at[:10],
                    "time": starts_at[11:16] if len(starts_at) >= 16 else starts_at,
                    "ref": confirmed_req.hospital_appointment_id,
                }

            for req_snap, ans in answers:
                req = await uow.requests.get_for_update(req_snap.request_id)
                assert req is not None
                if isinstance(ans, Found):
                    await self.bookings.apply_in_tx(uow, j, req, ans, actor, "RECONCILIATION")
                    reconciled_confirmed = True
                    target = "APPOINTMENT_CONFIRMED" if req.kind == "INITIAL" else "FOLLOW_UP_SCHEDULED"
                    template = "T-RECOVERED-CONFIRMED"
                    starts_at = str(ans.raw.get("starts_at", req.slot_start.isoformat()))
                    facts = {
                        "name": patient_first_name,
                        "doctor": ans.raw.get("doctor_name", req.doctor_id),
                        "date": starts_at[:10],
                        "time": starts_at[11:16] if len(starts_at) >= 16 else starts_at,
                        "ref": ans.appointment_id,
                    }
                elif isinstance(ans, GWNotFound):
                    target = "APPOINTMENT_REQUESTED"
                    template = "T-RECOVERED-RESUME"
                    intent_data = last_intent.data if last_intent else {}
                    doc_label = intent_data.get("doctor_id", req.doctor_id)
                    slot_label = req.slot_start.isoformat()
                    facts = {"doctor": doc_label, "date": slot_label[:10], "time": slot_label[11:16]}
                    resume_prompt = f"Continue booking {doc_label} on {facts['date']} at {facts['time']}?"
                else:
                    await uow.tasks.ensure_verify_task(j, req)
                    if j.state == "RECOVERY_IN_PROGRESS":
                        await self.mover.move(uow, j, "PENDING_VERIFICATION", actor, event="RECOVERY_BLOCKED")
                    await uow.recovery.close(rlog, outcome="IN_PROGRESS", action="HOSPITAL_UNREACHABLE")
                    return RecoveryResult(
                        recovery_id=rlog.recovery_id,
                        outcome="PENDING_VERIFICATION",
                        target_state="PENDING_VERIFICATION",
                        template_id="T-PENDING-VERIFY",
                        facts={},
                    )

            if j.state == "RECOVERY_IN_PROGRESS":
                await self.mover.move(uow, j, "RECOVERED", actor, event="RECOVERY_COMPLETED")
            action_name = "RECONCILED_FOUND" if reconciled_confirmed else "RESUMED"
            await uow.recovery.close(rlog, outcome="RECOVERED", action=action_name)
            return RecoveryResult(
                recovery_id=rlog.recovery_id or rlog_id,
                outcome="RECOVERED_CONFIRMED" if reconciled_confirmed else "RESUMED",
                target_state=target,
                template_id=template,
                facts=facts,
                resume_prompt=resume_prompt,
            )

    async def ack_recovery(self, journey_id: UUID, actor: Actor, target_state: str | None = None) -> dict[str, Any]:
        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            dst = target_state or j.last_verified_state or "APPOINTMENT_REQUESTED"
            if j.state == "RECOVERED":
                req = await uow.requests.latest_confirmed_for_journey(j.journey_id)
                await self.mover.move(
                    uow,
                    j,
                    dst,
                    actor,
                    event="RECOVERY_ACKNOWLEDGED",
                    ctx=TransitionContext(actor_role=actor.role, request=req),
                )
            return {"journey_id": str(j.journey_id), "state": j.state, "last_verified_state": j.last_verified_state}
