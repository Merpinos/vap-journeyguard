from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import JourneyCheckpoint


class CheckpointRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def save(
        self,
        journey: Any,
        *,
        kind: str,
        state: str | None = None,
        data: dict[str, Any] | None = None,
        verification_source: str | None = None,
        session_id: UUID | None = None,
    ) -> JourneyCheckpoint:
        last_seq = (
            await self.s.execute(
                select(JourneyCheckpoint.seq)
                .where(JourneyCheckpoint.journey_id == journey.journey_id)
                .order_by(JourneyCheckpoint.seq.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        seq = (last_seq or 0) + 1
        verified = kind == "VERIFIED"
        src = verification_source if verification_source is not None else ("HOSPITAL_API" if verified else "NONE")
        ckpt = JourneyCheckpoint(
            journey_id=journey.journey_id,
            seq=seq,
            kind=kind,
            state=state or journey.state,
            data=data or {},
            verified=verified,
            verification_source=src,
            session_id=session_id,
        )
        self.s.add(ckpt)
        await self.s.flush()
        return ckpt

    async def latest(self, journey: Any, kind: str | None = None) -> JourneyCheckpoint | None:
        stmt = select(JourneyCheckpoint).where(JourneyCheckpoint.journey_id == journey.journey_id)
        if kind is not None:
            stmt = stmt.where(JourneyCheckpoint.kind == kind)
        stmt = stmt.order_by(JourneyCheckpoint.seq.desc()).limit(1)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def latest_intent_after(
        self,
        journey: Any,
        verified_ckpt: JourneyCheckpoint | None,
    ) -> JourneyCheckpoint | None:
        stmt = select(JourneyCheckpoint).where(
            JourneyCheckpoint.journey_id == journey.journey_id,
            JourneyCheckpoint.kind == "INTENT",
        )
        if verified_ckpt is not None:
            stmt = stmt.where(JourneyCheckpoint.seq > verified_ckpt.seq)
        stmt = stmt.order_by(JourneyCheckpoint.seq.desc()).limit(1)
        return (await self.s.execute(stmt)).scalar_one_or_none()
