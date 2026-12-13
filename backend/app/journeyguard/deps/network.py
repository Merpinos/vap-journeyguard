"""Where a request came from: this machine itself, or a caller reaching the API through a tunnel such as ngrok."""

from __future__ import annotations

import hmac

from fastapi import Request

from app.journeyguard.config import settings

LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")


def client_ip(request: Request) -> str:
    """The caller's address. A local tunnel (ngrok) connects from this machine and adds the address it saw as the
    last X-Forwarded-For entry; earlier entries come from the caller and could say anything."""
    direct = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded and direct in LOCAL_HOSTS:
        return forwarded.split(",")[-1].strip() or direct
    return direct or "unknown"


def is_local_request(request: Request) -> bool:
    """Opened on this machine itself, not through a tunnel or proxy."""
    direct = request.client.host if request.client else ""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
    return direct in LOCAL_HOSTS and host in LOCAL_HOSTS and not request.headers.get("x-forwarded-for")


def has_console_access(request: Request) -> bool:
    """Sent by a hosted console opened from its private link (CONSOLE_ACCESS_CODE). Unset means nobody has it."""
    code = settings.CONSOLE_ACCESS_CODE
    given = request.headers.get("x-console-access", "")
    return bool(code) and hmac.compare_digest(given.encode(), code.encode())
