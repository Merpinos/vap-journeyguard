"""Web call page: a caller talks to the AI receptionist from any phone's browser. No phone number, provider or app.

GET  /call                     the page (mobile first). Share it as /call?k=<WEB_CALL_KEY>.
POST /api/jg/v1/call/session   a short-lived call token, bound to one new session
WS   /api/jg/v1/voice/ws       the call itself: the same receptionist as the console, with a "web_caller" token

A web caller is anonymous until they verify on the call, like any phone caller. Their token is accepted only by the
voice WebSocket (no REST route allows the role), it cannot name a patient, journey or another session, and what it
receives is filtered to what the caller hears and sees: no tool results, record ids or internal errors. The number of
calls at once, the calls per network per hour, a call's length and its quiet time are all capped.
"""

from __future__ import annotations

import hmac
import time
from collections import deque
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, issue_token
from app.journeyguard.deps.network import client_ip, is_local_request

router = APIRouter(tags=["web-call"])

WEB_CALLER_ROLE = "web_caller"
_SUB_PREFIX = "web-call:"
_PAGE_DIR = Path(__file__).resolve().parent.parent / "static" / "call"
_PAGE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' data: blob:; "
        "connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
}


class CallSessionIn(BaseModel):
    key: str = Field(default="", max_length=200)
    language: Literal["en", "hi", "hinglish"] = "hinglish"


def web_call_session_id(actor: Actor) -> str | None:
    """The one session a web caller's token may use."""
    if actor.role != WEB_CALLER_ROLE or not actor.sub.startswith(_SUB_PREFIX):
        return None
    return actor.sub[len(_SUB_PREFIX):] or None


class _Lines:
    """Web calls in progress, so a shared link cannot run up unbounded speech and model costs."""

    def __init__(self) -> None:
        self._active: dict[str, int] = {}

    def acquire(self, session_id: str, limit: int) -> bool:
        if session_id in self._active:  # the same caller reconnecting (e.g. Wi-Fi to mobile data)
            self._active[session_id] += 1
            return True
        if len(self._active) >= max(0, limit):
            return False
        self._active[session_id] = 1
        return True

    def release(self, session_id: str) -> None:
        left = self._active.get(session_id, 0) - 1
        if left > 0:
            self._active[session_id] = left
        else:
            self._active.pop(session_id, None)

    def in_use(self) -> int:
        return len(self._active)


lines = _Lines()
_SESSIONS_BY_NETWORK: dict[str, deque[float]] = {}


def _allow_new_session(network: str, per_hour: int) -> bool:
    now = time.monotonic()
    if len(_SESSIONS_BY_NETWORK) > 5000:
        _SESSIONS_BY_NETWORK.clear()
    recent = _SESSIONS_BY_NETWORK.setdefault(network, deque())
    while recent and now - recent[0] > 3600:
        recent.popleft()
    if len(recent) >= per_hour:
        return False
    recent.append(now)
    return True


def _refuse(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


@router.get("/call", include_in_schema=False)
async def call_page() -> Any:
    if not settings.WEB_CALL_ENABLED:
        return _refuse(404, "WEB_CALL_OFF", "Web calls are switched off.")
    return FileResponse(_PAGE_DIR / "index.html", media_type="text/html", headers=_PAGE_HEADERS)


@router.get("/call/{asset}", include_in_schema=False)
async def call_page_asset(asset: str) -> Any:
    files = {"call.js": "text/javascript", "call.css": "text/css", "icon.svg": "image/svg+xml"}
    if not settings.WEB_CALL_ENABLED or asset not in files:
        return _refuse(404, "NOT_FOUND", "Not found.")
    return FileResponse(_PAGE_DIR / asset, media_type=files[asset], headers=_PAGE_HEADERS)


@router.post("/api/jg/v1/call/session")
async def start_call_session(body: CallSessionIn, request: Request) -> Any:
    """A call token for one new session. This machine itself may always call; anyone else needs the link's key,
    and with no key configured nobody else can call, so a tunnel never opens the page to everyone by accident."""
    if not settings.WEB_CALL_ENABLED:
        return _refuse(404, "WEB_CALL_OFF", "Web calls are switched off.")
    if not is_local_request(request):
        if not settings.WEB_CALL_KEY:
            return _refuse(
                403, "CALL_LINK_NEEDS_KEY", "Set WEB_CALL_KEY on the server to take calls through a public link."
            )
        if not hmac.compare_digest(body.key.encode(), settings.WEB_CALL_KEY.encode()):
            return _refuse(403, "BAD_CALL_LINK", "This call link is not valid. Ask the hospital for the current link.")
    if not _allow_new_session(client_ip(request), settings.WEB_CALL_SESSIONS_PER_HOUR):
        return _refuse(429, "TOO_MANY_CALLS", "Too many calls from this network. Please try again later.")
    if lines.in_use() >= settings.WEB_CALL_MAX_CONCURRENT:
        return _refuse(503, "LINES_BUSY", "All our lines are busy. Please try again in a few minutes.")

    session_id = f"web-{uuid4().hex[:12]}"
    minutes = max(1, int(settings.WEB_CALL_MAX_MINUTES)) + 5
    token = issue_token(sub=_SUB_PREFIX + session_id, role=WEB_CALLER_ROLE, expires_minutes=minutes)
    return {"token": token, "session_id": session_id, "expires_in_s": minutes * 60, "language": body.language}


_CALLER_EVENTS = frozenset({"ready", "state", "turn.ignored", "interrupted", "pong", "call.ended", "callback.saved"})
_GENERIC_ERROR = "Sorry, something went wrong on our side. Please say that again."


def caller_view(ev: dict[str, Any]) -> dict[str, Any] | None:
    """What a web caller receives: the conversation itself, never tool results, record ids or internal errors."""
    kind = ev.get("type")
    if kind == "reply.text":
        calls = [c for c in ev.get("tool_calls") or [] if isinstance(c, dict)]
        handoff = any(
            c.get("name") == "transfer_to_staff" and isinstance(c.get("result"), dict) and c["result"].get("handoff_id")
            for c in calls
        )
        emergency = bool((ev.get("safety_trigger") or {}).get("must_escalate")) or any(
            c.get("name") == "escalate_to_human_staff" for c in calls
        )
        return {
            "type": "reply.text",
            "turn_id": ev.get("turn_id"),
            "reply_text": str(ev.get("reply_text") or ""),
            "language_detected": ev.get("language_detected"),
            "identity_verified": bool(ev.get("identity_verified")),
            "handoff": handoff,
            "emergency": emergency,
        }
    if kind == "stt.final":
        return {"type": kind, "turn_id": ev.get("turn_id"), "transcript": str(ev.get("transcript") or "")}
    if kind == "tts.chunk":
        keep = ("turn_id", "seq", "total_chunks", "text", "audio_wav_b64", "acknowledgement")
        return {"type": kind, **{k: ev[k] for k in keep if k in ev}}
    if kind == "turn.complete":
        return {"type": kind, "turn_id": ev.get("turn_id")}
    if kind == "error":
        return {"type": "error", "turn_id": ev.get("turn_id"), "message": _GENERIC_ERROR}
    if kind in _CALLER_EVENTS:
        return ev
    return None
