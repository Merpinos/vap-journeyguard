from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel


class BookAppointmentIn(BaseModel):
    doctor_id: str
    slot_id: str
    kind: Literal["INITIAL", "FOLLOW_UP"] = "INITIAL"
    slot_start: datetime | None = None
    report_id: str | None = None


class VoiceOut(BaseModel):
    template_id: str
    facts: dict[str, Any] = {}


class BookingOut(BaseModel):
    request_id: UUID
    journey_code: str
    status: str
    verified: bool
    duplicate: bool = False
    journey_state: str
    appointment: dict[str, Any] | None = None
    next_retry_at: datetime | None = None
    voice: VoiceOut


class TaskActionIn(BaseModel):
    action: Literal["CANCEL", "RESOLVE", "RETRY_NOW"]
    note: str
