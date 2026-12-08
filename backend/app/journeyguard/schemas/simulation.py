from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CreateRunIn(BaseModel):
    scenario_code: Literal["CALL_DROP", "DUPLICATE_REQUEST", "API_FAILURE", "REPORT_DELAY", "EMERGENCY"]
    journey_id: UUID
    channel: Literal["SCRIPTED", "VOICE"] = "SCRIPTED"


class FaultIn(BaseModel):
    fault_type: Literal["HOSPITAL_UNAVAILABLE", "HOSPITAL_RESPONSE_LOST", "HOSPITAL_SLOW", "LAB_REPORT_DELAY"]
    params: dict[str, Any] = Field(default_factory=dict)


class ActionIn(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)
