from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CreateJourneyIn(BaseModel):
    patient_id: str
    language: Literal["en", "hi", "hinglish"] = "en"
    is_synthetic: bool = False


class RegisterPatientIn(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    phone: str = "0000000000"
    language: Literal["en", "hi", "hinglish"] = "en"
    is_synthetic: bool = True


class JourneyOut(BaseModel):
    journey_id: UUID
    journey_code: str
    patient_id: str
    state: str
    last_verified_state: str
    resume_state: str | None = None
    version: int
    language: str
    is_synthetic: bool
    needs_human: bool
    opened_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None


class ActiveJourneyOut(JourneyOut):
    next_actions: list[dict[str, Any]] = Field(default_factory=list)


class CheckpointIn(BaseModel):
    kind: str = "INTENT"
    state: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    session_id: UUID | None = None


class CreateSessionIn(BaseModel):
    journey_id: UUID
    livekit_room: str | None = None
    channel: Literal["VOICE", "SCRIPTED", "WEB"] = "VOICE"
    identity_verified: bool | None = None


class RecoverIn(BaseModel):
    session_id: UUID | None = None


class AckRecoveryIn(BaseModel):
    target_state: str | None = None


class TakeoverIn(BaseModel):
    note: str = "Staff took over journey"


class TemplateDeliveredIn(BaseModel):
    template_id: str
    request_id: UUID | None = None
    session_id: UUID | None = None
    verified: bool = False
