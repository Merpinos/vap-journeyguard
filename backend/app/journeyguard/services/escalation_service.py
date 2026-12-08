from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, SYSTEM_ACTOR
from app.journeyguard.schemas.errors import InvalidTransition, NotFound
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.workflow.guards import TransitionContext
from app.journeyguard.workflow.states import LIFECYCLE_STATES


class EscalationService:
    """Emergency interruption and human handoff workflow (G4, Sections 6.8, 10.5, 15)."""

    def __init__(self, uow_factory: Any, queue: EventBusAndQueue, mover: JourneyMover) -> None:
        self.uow = uow_factory
        self.queue = queue
        self.mover = mover

    async def raise_escalation(self, journey_id: UUID, signal: Any, actor: Actor) -> tuple[dict[str, Any], bool]:
        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            esc, created = await uow.escalations.open_or_merge(j, signal)
            if not created:
                await uow.events.append(
                    j,
                    "ESCALATION_SIGNAL_MERGED",
                    actor=actor,
                    source="SAFETY",
                    payload={"escalation_id": str(esc.escalation_id), "urgency": esc.urgency},
                    correlation_id=esc.escalation_id,
                )
                return self._serialize(esc, j), False

            if j.state in LIFECYCLE_STATES:
                j.resume_state = j.state
            elif j.resume_state is None:
                j.resume_state = j.last_verified_state

            await self.mover.move(
                uow,
                j,
                "ESCALATED",
                actor,
                event="ESCALATION_RAISED",
                source="SAFETY",
                cid=esc.escalation_id,
                payload={"escalation_id": str(esc.escalation_id), "urgency": esc.urgency, "risk_source": esc.risk_source},
            )
            await uow.tasks.suspend_routine(j.journey_id)
            j.needs_human = True

            now = datetime.now(timezone.utc)
            esc.status = "NOTIFIED"
            esc.notified_at = now
            esc.ack_deadline_at = now + timedelta(seconds=settings.ESCALATION_ACK_TIMEOUT_S)
            await uow.recovery.log(
                j,
                "EMERGENCY",
                detected_by="SAFETY",
                action="ESCALATED",
                outcome="IN_PROGRESS",
            )

            uow.after_commit(lambda: self.queue.alert_staff(esc))
            eid = str(esc.escalation_id)
            uow.after_commit(
                lambda: self.queue.enqueue(
                    "escalation_timeout",
                    eid,
                    _defer_by=settings.ESCALATION_ACK_TIMEOUT_S,
                )
            )
            return self._serialize(esc, j), True

    async def acknowledge(self, escalation_id: UUID, actor: Actor) -> dict[str, Any]:
        async with self.uow() as uow:
            esc = await uow.escalations.get_for_update(escalation_id)
            if esc is None:
                raise NotFound("Escalation not found")
            if esc.status not in ("CREATED", "NOTIFIED", "FALLBACK_TRIGGERED", "UNRESOLVED_ALERT"):
                raise InvalidTransition(f"Cannot acknowledge escalation in status {esc.status}")
            j = await uow.journeys.lock(esc.journey_id)
            assert j is not None
            now = datetime.now(timezone.utc)
            esc.status = "ACKNOWLEDGED"
            esc.acknowledged_at = now
            esc.acknowledged_by = actor.sub
            await uow.events.append(
                j,
                "ESCALATION_ACKNOWLEDGED",
                actor=actor,
                source="DASHBOARD",
                payload={"escalation_id": str(esc.escalation_id)},
                correlation_id=esc.escalation_id,
            )
            return self._serialize(esc, j)

    async def handoff_complete(self, escalation_id: UUID, method: str, actor: Actor) -> dict[str, Any]:
        async with self.uow() as uow:
            esc = await uow.escalations.get_for_update(escalation_id)
            if esc is None:
                raise NotFound("Escalation not found")
            if esc.status in ("HANDOFF_COMPLETED", "RESOLVED"):
                raise InvalidTransition(f"Handoff already {esc.status}")
            j = await uow.journeys.lock(esc.journey_id)
            assert j is not None
            now = datetime.now(timezone.utc)
            esc.status = "HANDOFF_COMPLETED"
            esc.handoff_completed_at = now
            if esc.acknowledged_at is None:
                esc.acknowledged_at = now
                esc.acknowledged_by = actor.sub
            if j.state == "ESCALATED":
                await self.mover.move(
                    uow,
                    j,
                    "HUMAN_REVIEW_REQUIRED",
                    actor,
                    event="HANDOFF_COMPLETED",
                    source="DASHBOARD" if method == "DASHBOARD" else "SYSTEM",
                    cid=esc.escalation_id,
                    payload={"escalation_id": str(esc.escalation_id), "method": method},
                )
            return self._serialize(esc, j)

    async def resolve(self, escalation_id: UUID, resolution: str, note: str, actor: Actor) -> dict[str, Any]:
        if not note.strip():
            raise InvalidTransition("Written note is required to resolve an escalation")
        async with self.uow() as uow:
            esc = await uow.escalations.get_for_update(escalation_id)
            if esc is None:
                raise NotFound("Escalation not found")
            j = await uow.journeys.lock(esc.journey_id)
            assert j is not None

            if j.state == "ESCALATED":
                await self.mover.move(
                    uow,
                    j,
                    "HUMAN_REVIEW_REQUIRED",
                    actor,
                    event="ESCALATION_MOVED_TO_REVIEW",
                    source="DASHBOARD",
                    cid=esc.escalation_id,
                )

            esc.status = "RESOLVED"
            esc.resolution_note = note
            j.needs_human = False
            if resolution == "RESUME":
                target = j.resume_state or j.last_verified_state
                if j.state == "HUMAN_REVIEW_REQUIRED":
                    await self.mover.move(
                        uow,
                        j,
                        target,
                        actor,
                        event="ESCALATION_RESOLVED_RESUMED",
                        source="DASHBOARD",
                        ctx=TransitionContext(actor_role=actor.role, note=note),
                        cid=esc.escalation_id,
                        payload={"resolution": resolution},
                    )
                await uow.tasks.resume_suspended(j.journey_id)
            elif resolution == "CANCEL_JOURNEY":
                await self.mover.move(
                    uow,
                    j,
                    "CANCELLED",
                    actor,
                    event="ESCALATION_RESOLVED_CANCELLED",
                    source="DASHBOARD",
                    ctx=TransitionContext(actor_role=actor.role, note=note, hospital_cancellation_verified=True),
                    cid=esc.escalation_id,
                )
            else:
                # CLOSE: mark resolved and close journey cleanly
                j.closed_at = datetime.now(timezone.utc)
                await uow.events.append(
                    j,
                    "ESCALATION_CLOSED",
                    actor=actor,
                    source="DASHBOARD",
                    payload={"escalation_id": str(esc.escalation_id), "resolution": resolution},
                    correlation_id=esc.escalation_id,
                )

            for rlog in await uow.recovery.list_logs(journey_id=j.journey_id, failure_type="EMERGENCY", outcome="IN_PROGRESS"):
                await uow.recovery.close(
                    rlog,
                    outcome="RECOVERED",
                    action=f"STAFF_{resolution}",
                    staff_intervention=True,
                    staff_user_id=actor.sub,
                )
            return {
                "journey_id": str(j.journey_id),
                "state": j.state,
                "needs_human": j.needs_human,
                "escalation_status": esc.status,
            }

    async def handle_timeout(self, escalation_id: UUID) -> str | None:
        async with self.uow() as uow:
            esc = await uow.escalations.get_for_update(escalation_id)
            if esc is None:
                return None
            if esc.status not in ("CREATED", "NOTIFIED"):
                return esc.status
            j = await uow.journeys.lock(esc.journey_id)
            assert j is not None
            now = datetime.now(timezone.utc)
            esc.status = "FALLBACK_TRIGGERED"
            esc.fallback_triggered_at = now
            await uow.events.append(
                j,
                "FALLBACK_TRIGGERED",
                actor=SYSTEM_ACTOR,
                source="WORKER",
                payload={"escalation_id": str(esc.escalation_id)},
                correlation_id=esc.escalation_id,
            )
            esc.status = "UNRESOLVED_ALERT"
            await uow.events.append(
                j,
                "UNRESOLVED_ALERT",
                actor=SYSTEM_ACTOR,
                source="WORKER",
                payload={"escalation_id": str(esc.escalation_id)},
                correlation_id=esc.escalation_id,
            )
            return esc.status

    @staticmethod
    def _serialize(esc: Any, journey: Any) -> dict[str, Any]:
        return {
            "escalation_id": str(esc.escalation_id),
            "journey_id": str(esc.journey_id),
            "journey_code": journey.journey_code,
            "status": esc.status,
            "journey_state": journey.state,
            "urgency": esc.urgency,
            "risk_source": esc.risk_source,
            "concern_summary": esc.concern_summary,
            "unfinished_request": esc.unfinished_request,
            "ack_deadline_at": esc.ack_deadline_at.isoformat() if esc.ack_deadline_at else None,
            "voice": {"template_id": "T-ESCALATION", "facts": {}},
        }
