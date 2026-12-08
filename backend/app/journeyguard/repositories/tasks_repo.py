from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.config import settings
from app.journeyguard.models import PendingTask

ROUTINE_TASK_TYPES = ("RETRY_BOOKING", "VERIFY_BOOKING", "FOLLOW_UP_AFTER_REPORT", "PREPARATION_INSTRUCTIONS", "NOTIFY_PATIENT")


class TaskRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def create_unique(
        self,
        journey: Any,
        task_type: str,
        *,
        dedupe: str,
        status: str = "PENDING",
        depends_on_type: str = "NONE",
        depends_on_ref: str | None = None,
        request_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
        max_attempts: int | None = None,
        next_attempt_at: datetime | None = None,
    ) -> PendingTask:
        now = datetime.now(timezone.utc)
        stmt = (
            pg_insert(PendingTask)
            .values(
                journey_id=journey.journey_id,
                task_type=task_type,
                status=status,
                depends_on_type=depends_on_type,
                depends_on_ref=depends_on_ref,
                request_id=request_id,
                dedupe_key=dedupe,
                payload=payload or {},
                max_attempts=max_attempts or settings.JG_MAX_ATTEMPTS,
                next_attempt_at=next_attempt_at or now,
            )
            .on_conflict_do_nothing(index_elements=["dedupe_key"])
            .returning(PendingTask)
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        if row is not None:
            return row
        return (
            await self.s.execute(select(PendingTask).where(PendingTask.dedupe_key == dedupe))
        ).scalar_one()

    async def create_retry(
        self,
        journey: Any,
        req: Any,
        *,
        kind: str,
        delay_s: float | None = None,
    ) -> PendingTask:
        now = datetime.now(timezone.utc)
        if delay_s is None:
            delay_s = settings.JG_VERIFY_FIRST_DELAY_S if kind == "VERIFY_BOOKING" else settings.JG_RETRY_BASE_S
        dedupe = f"{kind}:{req.request_id}"
        return await self.create_unique(
            journey,
            kind,
            dedupe=dedupe,
            status="RETRY_SCHEDULED",
            depends_on_type="APPOINTMENT_REQUEST",
            depends_on_ref=str(req.request_id),
            request_id=req.request_id,
            payload={"doctor_id": req.doctor_id, "slot_id": req.slot_id},
            next_attempt_at=now + timedelta(seconds=delay_s),
        )

    async def ensure_verify_task(self, journey: Any, req: Any) -> PendingTask:
        return await self.create_retry(journey, req, kind="VERIFY_BOOKING")

    async def claim(self, task_id: UUID, *, worker: str, lease_s: int = 60) -> PendingTask | None:
        now = datetime.now(timezone.utc)
        lease_until = now + timedelta(seconds=lease_s)
        stmt = (
            update(PendingTask)
            .where(
                PendingTask.task_id == task_id,
                PendingTask.status.in_(("PENDING", "RETRY_SCHEDULED", "READY")),
                or_(PendingTask.locked_until.is_(None), PendingTask.locked_until < now),
            )
            .values(
                status="IN_PROGRESS",
                locked_by=worker,
                locked_until=lease_until,
                updated_at=now,
            )
            .returning(PendingTask)
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def waiting_on(self, depends_on_type: str, depends_on_ref: str) -> list[PendingTask]:
        stmt = (
            select(PendingTask)
            .where(
                PendingTask.depends_on_type == depends_on_type,
                PendingTask.depends_on_ref == depends_on_ref,
                PendingTask.status == "WAITING_DEPENDENCY",
            )
            .with_for_update(skip_locked=True)
        )
        return list((await self.s.execute(stmt)).scalars().all())

    async def suspend(self, task: PendingTask) -> PendingTask:
        task.status = "SUSPENDED"
        task.locked_by = None
        task.locked_until = None
        task.updated_at = datetime.now(timezone.utc)
        await self.s.flush()
        return task

    async def suspend_routine(self, journey_id: UUID) -> None:
        now = datetime.now(timezone.utc)
        await self.s.execute(
            update(PendingTask)
            .where(
                PendingTask.journey_id == journey_id,
                PendingTask.task_type.in_(ROUTINE_TASK_TYPES),
                PendingTask.status.in_(("WAITING_DEPENDENCY", "READY", "PENDING", "RETRY_SCHEDULED", "IN_PROGRESS")),
            )
            .values(status="SUSPENDED", locked_by=None, locked_until=None, updated_at=now)
        )

    async def resume_suspended(self, journey_id: UUID) -> None:
        now = datetime.now(timezone.utc)
        await self.s.execute(
            update(PendingTask)
            .where(
                PendingTask.journey_id == journey_id,
                PendingTask.status == "SUSPENDED",
                PendingTask.depends_on_type == "LAB_REPORT",
            )
            .values(status="WAITING_DEPENDENCY", updated_at=now)
        )
        await self.s.execute(
            update(PendingTask)
            .where(
                PendingTask.journey_id == journey_id,
                PendingTask.status == "SUSPENDED",
                PendingTask.depends_on_type != "LAB_REPORT",
            )
            .values(status="RETRY_SCHEDULED", next_attempt_at=now, updated_at=now)
        )

    async def close_for_request(self, request_id: UUID) -> None:
        now = datetime.now(timezone.utc)
        await self.s.execute(
            update(PendingTask)
            .where(
                PendingTask.request_id == request_id,
                PendingTask.status.in_(("PENDING", "RETRY_SCHEDULED", "IN_PROGRESS", "WAITING_DEPENDENCY", "READY")),
            )
            .values(status="DONE", completed_at=now, updated_at=now, locked_by=None, locked_until=None)
        )

    async def reschedule(self, task_id: UUID, attempts: int, error: str, delay_s: float) -> PendingTask:
        now = datetime.now(timezone.utc)
        stmt = (
            update(PendingTask)
            .where(PendingTask.task_id == task_id)
            .values(
                status="RETRY_SCHEDULED",
                attempts=attempts,
                last_error=error,
                next_attempt_at=now + timedelta(seconds=delay_s),
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
            .returning(PendingTask)
        )
        return (await self.s.execute(stmt)).scalar_one()

    async def mark_ready(self, task: PendingTask) -> PendingTask:
        task.status = "READY"
        task.updated_at = datetime.now(timezone.utc)
        await self.s.flush()
        return task

    async def mark_done(self, task: PendingTask) -> PendingTask:
        now = datetime.now(timezone.utc)
        task.status = "DONE"
        task.completed_at = now
        task.updated_at = now
        task.locked_by = None
        task.locked_until = None
        await self.s.flush()
        return task

    async def mark_needs_human(self, task: PendingTask, attempts: int, error: str) -> PendingTask:
        now = datetime.now(timezone.utc)
        task.status = "NEEDS_HUMAN"
        task.attempts = attempts
        task.last_error = error
        task.locked_by = None
        task.locked_until = None
        task.updated_at = now
        await self.s.flush()
        return task

    async def get(self, task_id: UUID) -> PendingTask | None:
        return (
            await self.s.execute(select(PendingTask).where(PendingTask.task_id == task_id))
        ).scalar_one_or_none()

    async def get_for_update(self, task_id: UUID) -> PendingTask | None:
        return (
            await self.s.execute(
                select(PendingTask).where(PendingTask.task_id == task_id).with_for_update()
            )
        ).scalar_one_or_none()

    async def list_for_journey(self, journey_id: UUID, status: str | None = None) -> list[PendingTask]:
        stmt = select(PendingTask).where(PendingTask.journey_id == journey_id).order_by(PendingTask.created_at.asc())
        if status is not None:
            stmt = stmt.where(PendingTask.status == status)
        return list((await self.s.execute(stmt)).scalars().all())

    async def due_tasks(self, limit: int = 50) -> list[PendingTask]:
        now = datetime.now(timezone.utc)
        stmt = (
            select(PendingTask)
            .where(
                PendingTask.task_type.in_(("RETRY_BOOKING", "VERIFY_BOOKING")),
                PendingTask.status.in_(("PENDING", "RETRY_SCHEDULED")),
                or_(PendingTask.next_attempt_at.is_(None), PendingTask.next_attempt_at <= now),
                or_(PendingTask.locked_until.is_(None), PendingTask.locked_until < now),
            )
            .order_by(PendingTask.next_attempt_at.asc().nullsfirst())
            .limit(limit)
        )
        return list((await self.s.execute(stmt)).scalars().all())

    async def stale_waiting_tasks(self, max_age_s: int = 3600) -> list[PendingTask]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_age_s)
        stmt = select(PendingTask).where(
            PendingTask.status == "WAITING_DEPENDENCY",
            PendingTask.created_at <= cutoff,
        )
        return list((await self.s.execute(stmt)).scalars().all())
