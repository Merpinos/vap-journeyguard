from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import AppointmentRequest

OPEN_REQUEST_STATUSES = ("RECEIVED", "SUBMITTING", "PENDING_RETRY", "UNKNOWN_OUTCOME")
ACTIVE_REQUEST_STATUSES = ("RECEIVED", "SUBMITTING", "CONFIRMED", "PENDING_RETRY", "UNKNOWN_OUTCOME")
# Sent to the hospital, or being retried or verified: the outcome is not known yet, so the slot is held for this
# patient. The database allows one such request per slot (uq_inflight_request_per_slot, migration jg_0005).
INFLIGHT_REQUEST_STATUSES = ("SUBMITTING", "PENDING_RETRY", "UNKNOWN_OUTCOME")


class RequestRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def insert_if_absent(self, **vals) -> tuple[AppointmentRequest, bool]:
        stmt = (
            pg_insert(AppointmentRequest)
            .values(**vals)
            .on_conflict_do_nothing(constraint="uq_idempotency")
            .returning(AppointmentRequest)
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        if row is not None:
            return row, True
        existing = (
            await self.s.execute(
                select(AppointmentRequest).where(
                    AppointmentRequest.idempotency_key == vals["idempotency_key"]
                )
            )
        ).scalar_one()
        return existing, False

    async def active_for_slot(self, patient_id: str, slot_id: str) -> AppointmentRequest | None:
        return (
            await self.s.execute(
                select(AppointmentRequest).where(
                    AppointmentRequest.patient_id == patient_id,
                    AppointmentRequest.slot_id == slot_id,
                    AppointmentRequest.status.in_(ACTIVE_REQUEST_STATUSES),
                )
            )
        ).scalar_one_or_none()

    async def inflight_for_slot(self, slot_id: str) -> AppointmentRequest | None:
        """The request holding this slot while its outcome is pending, if any (at most one, by the unique index)."""
        return (
            await self.s.execute(
                select(AppointmentRequest).where(
                    AppointmentRequest.slot_id == slot_id,
                    AppointmentRequest.status.in_(INFLIGHT_REQUEST_STATUSES),
                )
            )
        ).scalars().first()

    async def inflight_slot_ids(self) -> set[str]:
        """Slots held by a booking whose outcome is still pending: not to be offered to other callers."""
        rows = await self.s.execute(
            select(AppointmentRequest.slot_id).where(AppointmentRequest.status.in_(INFLIGHT_REQUEST_STATUSES))
        )
        return {str(r) for r in rows.scalars().all()}

    async def active_for_journey_other_slot(
        self,
        journey_id: UUID,
        kind: str,
        slot_id: str,
    ) -> AppointmentRequest | None:
        return (
            await self.s.execute(
                select(AppointmentRequest).where(
                    AppointmentRequest.journey_id == journey_id,
                    AppointmentRequest.kind == kind,
                    AppointmentRequest.slot_id != slot_id,
                    AppointmentRequest.status.in_(ACTIVE_REQUEST_STATUSES),
                )
            )
        ).scalar_one_or_none()

    async def next_epoch(self, journey_id: UUID, kind: str, slot_id: str) -> int:
        count = (
            await self.s.execute(
                select(func.count(AppointmentRequest.request_id)).where(
                    AppointmentRequest.journey_id == journey_id,
                    AppointmentRequest.kind == kind,
                    AppointmentRequest.slot_id == slot_id,
                    AppointmentRequest.status.in_(("CANCELLED", "REJECTED")),
                )
            )
        ).scalar_one()
        return int(count or 0)

    async def get(self, request_id: UUID) -> AppointmentRequest | None:
        return (
            await self.s.execute(
                select(AppointmentRequest).where(AppointmentRequest.request_id == request_id)
            )
        ).scalar_one_or_none()

    async def get_for_update(self, request_id: UUID) -> AppointmentRequest | None:
        return (
            await self.s.execute(
                select(AppointmentRequest)
                .where(AppointmentRequest.request_id == request_id)
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def open_for_journey(self, journey_id: UUID) -> list[AppointmentRequest]:
        stmt = (
            select(AppointmentRequest)
            .where(
                AppointmentRequest.journey_id == journey_id,
                AppointmentRequest.status.in_(OPEN_REQUEST_STATUSES),
            )
            .order_by(AppointmentRequest.created_at.asc())
        )
        return list((await self.s.execute(stmt)).scalars().all())

    async def latest_confirmed_for_journey(self, journey_id: UUID) -> AppointmentRequest | None:
        stmt = (
            select(AppointmentRequest)
            .where(
                AppointmentRequest.journey_id == journey_id,
                AppointmentRequest.status == "CONFIRMED",
            )
            .order_by(AppointmentRequest.verified_at.desc())
            .limit(1)
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def stuck_submitting(self, older_than_s: int = 10) -> list[AppointmentRequest]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=older_than_s)
        stmt = select(AppointmentRequest).where(
            AppointmentRequest.status == "SUBMITTING",
            AppointmentRequest.updated_at <= cutoff,
        )
        return list((await self.s.execute(stmt)).scalars().all())
