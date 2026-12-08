from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import EscalationEvent
from app.journeyguard.security.redaction import redact_text


class EscalationRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def open_for(self, journey_id: UUID) -> EscalationEvent | None:
        return (
            await self.s.execute(
                select(EscalationEvent).where(
                    EscalationEvent.journey_id == journey_id,
                    EscalationEvent.status != "RESOLVED",
                )
            )
        ).scalar_one_or_none()

    async def open_or_merge(self, journey: Any, signal: Any) -> tuple[EscalationEvent, bool]:
        existing = await self.open_for(journey.journey_id)
        summary = redact_text((signal.concern_summary or "")[:500])
        if existing is not None:
            if summary and summary not in (existing.concern_summary or ""):
                combined = f"{existing.concern_summary or ''}; {summary}".strip("; ")
                existing.concern_summary = combined[:500]
            if signal.urgency == "EMERGENT":
                existing.urgency = "EMERGENT"
            await self.s.flush()
            return existing, False

        row = EscalationEvent(
            journey_id=journey.journey_id,
            session_id=getattr(signal, "session_id", None),
            risk_source=signal.risk_source,
            urgency=signal.urgency,
            status="CREATED",
            concern_summary=summary,
            unfinished_request=getattr(signal, "unfinished_request", None),
            context={"state": journey.state, "language": journey.language},
            triggered_at=datetime.now(timezone.utc),
        )
        self.s.add(row)
        await self.s.flush()
        return row, True

    async def get(self, escalation_id: UUID) -> EscalationEvent | None:
        return (
            await self.s.execute(
                select(EscalationEvent).where(EscalationEvent.escalation_id == escalation_id)
            )
        ).scalar_one_or_none()

    async def get_for_update(self, escalation_id: UUID) -> EscalationEvent | None:
        return (
            await self.s.execute(
                select(EscalationEvent)
                .where(EscalationEvent.escalation_id == escalation_id)
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def list_escalations(self, status: str | None = None) -> list[EscalationEvent]:
        stmt = select(EscalationEvent).order_by(EscalationEvent.triggered_at.desc())
        if status is not None:
            stmt = stmt.where(EscalationEvent.status == status)
        else:
            stmt = stmt.where(EscalationEvent.status != "RESOLVED")
        return list((await self.s.execute(stmt)).scalars().all())

    async def overdue_unacknowledged(self) -> list[EscalationEvent]:
        now = datetime.now(timezone.utc)
        stmt = select(EscalationEvent).where(
            EscalationEvent.status.in_(("CREATED", "NOTIFIED")),
            EscalationEvent.ack_deadline_at.is_not(None),
            EscalationEvent.ack_deadline_at <= now,
        )
        return list((await self.s.execute(stmt)).scalars().all())
