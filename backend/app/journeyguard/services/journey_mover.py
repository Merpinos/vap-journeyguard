from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.journeyguard.schemas.errors import InvalidTransition
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.workflow.guards import TransitionContext
from app.journeyguard.workflow.state_machine import decide
from app.journeyguard.workflow.states import TERMINAL_STATES

VERIFIED_MILESTONES: frozenset[str] = frozenset({
    "REGISTERED",
    "APPOINTMENT_CONFIRMED",
    "VISIT_COMPLETED",
    "REPORT_PENDING",
    "REPORT_READY",
    "FOLLOW_UP_PENDING",
    "FOLLOW_UP_SCHEDULED",
})


class JourneyMover:
    """Applies validated state transitions, updates optimistic version, and records append-only audit events."""

    def __init__(self, queue: EventBusAndQueue | None = None) -> None:
        self.queue = queue

    async def move(
        self,
        uow: Any,
        journey: Any,
        dst: str,
        actor: Any,
        *,
        event: str | None = None,
        source: str = "ENGINE",
        ctx: TransitionContext | None = None,
        cid: UUID | None = None,
        payload: dict[str, Any] | None = None,
        simulation_run_id: UUID | None = None,
        verified_lifecycle: bool = False,
    ) -> Any:
        effective_ctx = ctx or TransitionContext(actor_role=getattr(actor, "role", "engine"))
        decision = decide(journey, dst, effective_ctx)
        if not decision.ok:
            raise InvalidTransition(decision.reason, details={"from": journey.state, "to": dst})

        src = journey.state
        now = datetime.now(timezone.utc)
        journey.state = dst
        journey.version += 1
        journey.updated_at = now
        if dst in VERIFIED_MILESTONES or verified_lifecycle:
            journey.last_verified_state = dst
        if dst in TERMINAL_STATES:
            journey.closed_at = now

        ev = await uow.events.append(
            journey,
            event or f"STATE_{dst}",
            actor=actor,
            source=source,
            from_state=src,
            to_state=dst,
            payload=payload or {},
            correlation_id=cid,
            simulation_run_id=simulation_run_id,
        )
        if self.queue is not None:
            q = self.queue
            jid = journey.journey_id
            jcode = journey.journey_code
            seq = ev.seq
            etype = ev.event_type
            ts = ev.created_at
            uow.after_commit(
                lambda: q.publish_envelope(
                    journey_id=jid,
                    journey_code=jcode,
                    seq=seq,
                    event_type=etype,
                    state=dst,
                    ts=ts,
                )
            )
        return ev
