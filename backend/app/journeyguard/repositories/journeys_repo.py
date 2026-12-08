from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import PatientJourney


class JourneyRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, journey_id: UUID) -> PatientJourney | None:
        return (
            await self.s.execute(select(PatientJourney).where(PatientJourney.journey_id == journey_id))
        ).scalar_one_or_none()

    async def lock(self, journey_id: UUID) -> PatientJourney | None:
        return (
            await self.s.execute(
                select(PatientJourney)
                .where(PatientJourney.journey_id == journey_id)
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def get_by_code(self, journey_code: str) -> PatientJourney | None:
        return (
            await self.s.execute(select(PatientJourney).where(PatientJourney.journey_code == journey_code))
        ).scalar_one_or_none()

    async def get_active_for_patient(self, patient_id: str) -> PatientJourney | None:
        return (
            await self.s.execute(
                select(PatientJourney).where(
                    PatientJourney.patient_id == patient_id,
                    PatientJourney.closed_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    async def create_or_get_open(
        self,
        *,
        patient_id: str,
        language: str = "en",
        is_synthetic: bool = False,
        initial_state: str = "REGISTERED",
    ) -> tuple[PatientJourney, bool]:
        code = f"JRN-{uuid4().hex[:6].upper()}"
        stmt = (
            pg_insert(PatientJourney)
            .values(
                journey_code=code,
                patient_id=patient_id,
                state=initial_state,
                last_verified_state=initial_state,
                language=language,
                is_synthetic=is_synthetic,
            )
            .on_conflict_do_nothing(
                index_elements=["patient_id"],
                index_where=PatientJourney.closed_at.is_(None),
            )
            .returning(PatientJourney)
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        if row is not None:
            return row, True
        existing = await self.get_active_for_patient(patient_id)
        assert existing is not None
        return existing, False

    async def list_journeys(
        self,
        *,
        state: str | None = None,
        needs_human: bool | None = None,
        limit: int = 50,
    ) -> list[PatientJourney]:
        stmt = select(PatientJourney).order_by(PatientJourney.updated_at.desc()).limit(min(limit, 100))
        if state is not None:
            stmt = stmt.where(PatientJourney.state == state)
        if needs_human is not None:
            stmt = stmt.where(PatientJourney.needs_human == needs_human)
        return list((await self.s.execute(stmt)).scalars().all())
