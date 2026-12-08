from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import ExternalEvent, JourneyEvent
from app.journeyguard.security.hashing import compute_event_hash
from app.journeyguard.security.redaction import redact_payload


class EventRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def append(
        self,
        journey: Any,
        event_type: str,
        *,
        actor: Any,
        source: str,
        from_state: str | None = None,
        to_state: str | None = None,
        payload: dict[str, Any] | None = None,
        correlation_id: UUID | None = None,
        simulation_run_id: UUID | None = None,
    ) -> JourneyEvent:
        last = (
            await self.s.execute(
                select(JourneyEvent.seq, JourneyEvent.event_hash)
                .where(JourneyEvent.journey_id == journey.journey_id)
                .order_by(JourneyEvent.seq.desc())
                .limit(1)
            )
        ).first()
        seq = (last[0] + 1) if last is not None else 1
        prev_hash = last[1] if last is not None else None
        clean_payload = redact_payload(event_type, payload)
        created_at = datetime.now(timezone.utc)
        actor_type = getattr(actor, "actor_type", "SYSTEM")
        actor_id = getattr(actor, "sub", None)
        event_hash = compute_event_hash(
            prev_hash=prev_hash,
            journey_id=journey.journey_id,
            seq=seq,
            event_type=event_type,
            payload=clean_payload,
            created_at=created_at,
        )
        ev = JourneyEvent(
            journey_id=journey.journey_id,
            seq=seq,
            event_type=event_type,
            from_state=from_state,
            to_state=to_state,
            actor_type=actor_type,
            actor_id=actor_id,
            source=source,
            correlation_id=correlation_id,
            payload=clean_payload,
            simulation_run_id=simulation_run_id,
            prev_hash=prev_hash,
            event_hash=event_hash,
            created_at=created_at,
        )
        self.s.add(ev)
        await self.s.flush()
        return ev

    async def list_for_journey(
        self,
        journey_id: UUID,
        *,
        event_type: str | None = None,
        limit: int = 100,
    ) -> list[JourneyEvent]:
        stmt = (
            select(JourneyEvent)
            .where(JourneyEvent.journey_id == journey_id)
            .order_by(JourneyEvent.seq.asc())
            .limit(limit)
        )
        if event_type is not None:
            stmt = stmt.where(JourneyEvent.event_type == event_type)
        return list((await self.s.execute(stmt)).scalars().all())

    async def claim_external_event(self, event_id: str, source: str = "HOSPITAL_WEBHOOK") -> bool:
        stmt = (
            pg_insert(ExternalEvent)
            .values(event_id=event_id, source=source)
            .on_conflict_do_nothing(index_elements=["event_id"])
            .returning(ExternalEvent.event_id)
        )
        claimed = (await self.s.execute(stmt)).scalar_one_or_none()
        return claimed is not None
