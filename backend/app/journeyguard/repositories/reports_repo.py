from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import LabReportLink


class ReportRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def upsert_status(
        self,
        journey_id: UUID,
        report_id: str,
        status: str,
        *,
        test_name: str | None = None,
    ) -> LabReportLink:
        now = datetime.now(timezone.utc)
        ready_at = now if status == "READY" else None
        stmt = (
            pg_insert(LabReportLink)
            .values(
                journey_id=journey_id,
                hospital_report_id=report_id,
                test_name=test_name,
                last_known_status=status,
                last_checked_at=now,
                ready_at=ready_at,
            )
            .on_conflict_do_update(
                index_elements=["journey_id", "hospital_report_id"],
                set_={
                    "last_known_status": status,
                    "last_checked_at": now,
                    "ready_at": ready_at,
                },
            )
            .returning(LabReportLink)
        )
        return (await self.s.execute(stmt)).scalar_one()

    async def mark_ready(self, journey_id: UUID, report_id: str) -> LabReportLink:
        return await self.upsert_status(journey_id, report_id, "READY")

    async def list_for_journey(self, journey_id: UUID) -> list[LabReportLink]:
        stmt = select(LabReportLink).where(LabReportLink.journey_id == journey_id)
        return list((await self.s.execute(stmt)).scalars().all())

    async def get_for_journey(self, journey_id: UUID, report_id: str) -> LabReportLink | None:
        stmt = select(LabReportLink).where(
            LabReportLink.journey_id == journey_id,
            LabReportLink.hospital_report_id == report_id,
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def list_by_report_id(self, report_id: str) -> list[LabReportLink]:
        stmt = select(LabReportLink).where(LabReportLink.hospital_report_id == report_id)
        return list((await self.s.execute(stmt)).scalars().all())
