from app.journeyguard.gateways.hospital_gateway import (
    Cancelled,
    Confirmed,
    Found,
    NotFound,
    Rejected,
    Unavailable,
    Unknown,
    Unreachable,
)


class MainHospitalAdapter:
    """Stub adapter for future integration with the main project's booking module (Contract I2)."""

    async def create_appointment(
        self,
        client_ref: str,
        patient_id: str,
        doctor_id: str,
        slot_id: str,
    ) -> Confirmed | Rejected | Unavailable | Unknown:
        raise NotImplementedError("MainHospitalAdapter is a stub until Contract I2 is wired to a real HIS.")

    async def find_by_client_ref(self, client_ref: str) -> Found | NotFound | Unreachable:
        raise NotImplementedError("MainHospitalAdapter is a stub until Contract I2 is wired to a real HIS.")

    async def get_report_status(self, report_id: str) -> str:
        raise NotImplementedError("MainHospitalAdapter is a stub until Contract I2 is wired to a real HIS.")

    async def cancel_appointment(self, appointment_id: str) -> Cancelled | NotFound | Unreachable:
        raise NotImplementedError("MainHospitalAdapter is a stub until Contract I2 is wired to a real HIS.")
