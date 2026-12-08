from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import Patient


class PatientAdapter:
    """Read-only adapter for public.patients (Contract I1). Never mutates patient records."""

    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get_patient(self, patient_id: str) -> Patient | None:
        return (
            await self.s.execute(select(Patient).where(Patient.patient_id == patient_id))
        ).scalar_one_or_none()
