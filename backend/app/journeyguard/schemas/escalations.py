from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class RaiseEscalationIn(BaseModel):
    risk_source: Literal["CIRCUIT_BREAKER", "KEYWORD_FALLBACK", "STAFF", "SIMULATOR"] = "CIRCUIT_BREAKER"
    urgency: Literal["URGENT", "EMERGENT", "UNCERTAIN"] = "URGENT"
    concern_summary: str = Field(..., max_length=500)
    unfinished_request: dict[str, Any] | None = None
    session_id: UUID | None = None
    # The number the desk should call back (web call page or phone line caller ID); only used for the desk alert.
    callback_phone: str | None = Field(default=None, max_length=24)


class HandoffCompleteIn(BaseModel):
    method: Literal["DASHBOARD", "PHONE"] = "DASHBOARD"


class ResolveEscalationIn(BaseModel):
    resolution: Literal["RESUME", "CLOSE", "CANCEL_JOURNEY"]
    note: str
