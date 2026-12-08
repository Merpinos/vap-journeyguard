from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import CallSession


class SessionRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def create(
        self,
        *,
        journey_id: UUID,
        livekit_room: str | None = None,
        channel: str = "VOICE",
        identity_verified_at: datetime | None = None,
    ) -> CallSession:
        sid = uuid4()
        room = livekit_room or f"jg-sess-{sid}"
        now = datetime.now(timezone.utc)
        row = CallSession(
            session_id=sid,
            journey_id=journey_id,
            livekit_room=room,
            channel=channel,
            identity_verified_at=identity_verified_at,
            started_at=now,
            last_heartbeat_at=now,
        )
        self.s.add(row)
        await self.s.flush()
        return row

    async def get(self, session_id: UUID) -> CallSession | None:
        return (
            await self.s.execute(select(CallSession).where(CallSession.session_id == session_id))
        ).scalar_one_or_none()

    async def get_by_room(self, livekit_room: str) -> CallSession | None:
        return (
            await self.s.execute(select(CallSession).where(CallSession.livekit_room == livekit_room))
        ).scalar_one_or_none()

    async def heartbeat(self, session_id: UUID) -> CallSession | None:
        row = await self.get(session_id)
        if row is not None and row.ended_at is None:
            row.last_heartbeat_at = datetime.now(timezone.utc)
            await self.s.flush()
        return row

    async def mark_ended(self, session: CallSession, end_reason: str) -> CallSession:
        if session.ended_at is None:
            session.ended_at = datetime.now(timezone.utc)
            session.end_reason = end_reason
            await self.s.flush()
        return session

    async def stale_open_sessions(self, stale_seconds: int = 45) -> list[CallSession]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_seconds)
        stmt = select(CallSession).where(
            CallSession.ended_at.is_(None),
            CallSession.channel == "VOICE",
            CallSession.last_heartbeat_at < cutoff,
        )
        return list((await self.s.execute(stmt)).scalars().all())
