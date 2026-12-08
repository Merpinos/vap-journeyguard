from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt

from app.journeyguard.config import settings
from app.journeyguard.schemas.errors import AccessDenied, Forbidden, Unauthenticated

_bearer = HTTPBearer(auto_error=False)

ROLE_TO_ACTOR_TYPE: dict[str, str] = {
    "patient": "PATIENT",
    "caregiver": "CAREGIVER",
    "voice_agent": "VOICE_AGENT",
    "staff": "STAFF",
    "admin": "STAFF",
    "judge": "SIMULATOR",
    "system": "SYSTEM",
    "engine": "ENGINE",
    "worker": "WORKER",
}


@dataclass(frozen=True)
class Actor:
    sub: str
    role: str
    patient_id: str | None = None
    identity_verified: bool = False
    consent_id: str | None = None
    scopes: tuple[str, ...] = ()

    @property
    def actor_type(self) -> str:
        return ROLE_TO_ACTOR_TYPE.get(self.role, "SYSTEM")


SYSTEM_ACTOR = Actor(sub="system", role="system", identity_verified=True)
ENGINE_ACTOR = Actor(sub="engine", role="engine", identity_verified=True)
WORKER_ACTOR = Actor(sub="worker", role="worker", identity_verified=True)


def issue_token(
    *,
    sub: str,
    role: str,
    patient_id: str | None = None,
    identity_verified: bool = False,
    consent_id: str | None = None,
    scopes: list[str] | tuple[str, ...] = (),
    expires_minutes: int = 60,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": sub,
        "role": role,
        "identity_verified": identity_verified,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    if patient_id is not None:
        payload["patient_id"] = patient_id
    if consent_id is not None:
        payload["consent_id"] = consent_id
    if scopes:
        payload["scopes"] = list(scopes)
    return jwt.encode(payload, settings.JG_JWT_SECRET, algorithm=settings.JG_JWT_ALGORITHM)


def decode_token(token: str) -> Actor:
    try:
        claims = jwt.decode(
            token,
            settings.JG_JWT_SECRET,
            algorithms=[settings.JG_JWT_ALGORITHM],
        )
    except jwt.PyJWTError as exc:
        raise Unauthenticated("Invalid or expired authentication token") from exc

    role = claims.get("role")
    sub = claims.get("sub")
    if not role or not sub:
        raise Unauthenticated("Token missing required claims")
    return Actor(
        sub=str(sub),
        role=str(role),
        patient_id=claims.get("patient_id"),
        identity_verified=bool(claims.get("identity_verified", False)),
        consent_id=claims.get("consent_id"),
        scopes=tuple(claims.get("scopes") or ()),
    )


async def get_current_actor(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Actor:
    if creds is None or not creds.credentials:
        raise Unauthenticated("Missing bearer token")
    return decode_token(creds.credentials)


def require_roles(*allowed_roles: str):
    allowed = frozenset(allowed_roles)

    async def _dependency(actor: Actor = Depends(get_current_actor)) -> Actor:
        if actor.role not in allowed:
            raise Forbidden(f"Role '{actor.role}' is not permitted for this action")
        return actor

    return _dependency


def can_access_journey(actor: Actor, journey: Any, *, required_scope: str | None = None) -> bool:
    """Enforce ownership, identity verification, and caregiver consent scope (Section 15)."""
    if actor.role in ("staff", "admin", "system", "engine", "worker"):
        return True
    if actor.role == "judge":
        return bool(getattr(journey, "is_synthetic", False))
    if actor.role == "voice_agent":
        return True
    if actor.role == "patient":
        return actor.patient_id == journey.patient_id and actor.identity_verified
    if actor.role == "caregiver":
        if actor.patient_id != journey.patient_id or not actor.identity_verified or not actor.consent_id:
            return False
        if required_scope and required_scope not in actor.scopes:
            return False
        return True
    return False


def assert_journey_access(actor: Actor, journey: Any, *, required_scope: str | None = None) -> None:
    if not can_access_journey(actor, journey, required_scope=required_scope):
        raise AccessDenied("Access denied for this journey")
