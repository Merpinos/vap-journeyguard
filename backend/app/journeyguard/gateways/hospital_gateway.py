from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Confirmed:
    appointment_id: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Found:
    appointment_id: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Rejected:
    code: str


@dataclass
class Unavailable:
    code: str


@dataclass
class Unknown:
    code: str


@dataclass
class NotFound:
    pass


@dataclass
class Unreachable:
    code: str


@dataclass
class Cancelled:
    appointment_id: str


class HospitalGateway(Protocol):
    async def create_appointment(
        self,
        client_ref: str,
        patient_id: str,
        doctor_id: str,
        slot_id: str,
    ) -> Confirmed | Rejected | Unavailable | Unknown: ...

    async def find_by_client_ref(
        self,
        client_ref: str,
    ) -> Found | NotFound | Unreachable: ...

    async def get_report_status(self, report_id: str) -> str: ...

    async def cancel_appointment(
        self,
        appointment_id: str,
    ) -> Cancelled | NotFound | Unreachable: ...
