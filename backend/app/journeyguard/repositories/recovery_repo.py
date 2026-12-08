from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import RecoveryLog


class RecoveryRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def log(
        self,
        journey: Any,
        failure_type: str,
        *,
        detected_by: str,
        action: str,
        outcome: str = "IN_PROGRESS",
        trigger_event_id: int | None = None,
        staff_intervention: bool = False,
        staff_user_id: str | None = None,
        details: dict[str, Any] | None = None,
        simulation_run_id: UUID | None = None,
    ) -> RecoveryLog:
        now = datetime.now(timezone.utc)
        resolved_at = now if outcome in ("RECOVERED", "FAILED") else None
        row = RecoveryLog(
            journey_id=journey.journey_id,
            failure_type=failure_type,
            trigger_event_id=trigger_event_id,
            detected_at=now,
            detected_by=detected_by,
            recovery_action=action,
            outcome=outcome,
            resolved_at=resolved_at,
            staff_intervention=staff_intervention,
            staff_user_id=staff_user_id,
            details=details or {},
            simulation_run_id=simulation_run_id,
        )
        self.s.add(row)
        await self.s.flush()
        return row

    async def current_or_open(
        self,
        journey: Any,
        failure_type: str,
        *,
        detected_by: str,
    ) -> RecoveryLog:
        existing = (
            await self.s.execute(
                select(RecoveryLog)
                .where(
                    RecoveryLog.journey_id == journey.journey_id,
                    RecoveryLog.failure_type == failure_type,
                    RecoveryLog.outcome == "IN_PROGRESS",
                )
                .order_by(RecoveryLog.detected_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        return await self.log(
            journey,
            failure_type,
            detected_by=detected_by,
            action="RECOVERY_STARTED",
            outcome="IN_PROGRESS",
        )

    async def close(
        self,
        rlog: RecoveryLog,
        *,
        outcome: str,
        action: str | None = None,
        staff_intervention: bool | None = None,
        staff_user_id: str | None = None,
    ) -> RecoveryLog:
        rlog.outcome = outcome
        if action is not None:
            rlog.recovery_action = action
        if staff_intervention is not None:
            rlog.staff_intervention = staff_intervention
        if staff_user_id is not None:
            rlog.staff_user_id = staff_user_id
        if outcome in ("RECOVERED", "FAILED"):
            rlog.resolved_at = datetime.now(timezone.utc)
        await self.s.flush()
        return rlog

    async def list_logs(
        self,
        *,
        journey_id: UUID | None = None,
        failure_type: str | None = None,
        outcome: str | None = None,
        limit: int = 100,
    ) -> list[RecoveryLog]:
        stmt = select(RecoveryLog).order_by(RecoveryLog.detected_at.desc()).limit(min(limit, 200))
        if journey_id is not None:
            stmt = stmt.where(RecoveryLog.journey_id == journey_id)
        if failure_type is not None:
            stmt = stmt.where(RecoveryLog.failure_type == failure_type)
        if outcome is not None:
            stmt = stmt.where(RecoveryLog.outcome == outcome)
        return list((await self.s.execute(stmt)).scalars().all())
