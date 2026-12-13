"""What a public deployment keeps to itself (PUBLIC_DEPLOYMENT, e.g. the API on Render facing the internet).

The mock hospital stands in for the hospital's own systems and has no sign-in: anyone reaching it could reset the
hospital, inject faults or book slots. On a public deployment it answers only this machine (the API calls it over
loopback), apart from the console's "release the lab report" demo step, which must carry the console's access code.
The interactive API docs are not published either.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.journeyguard.config import settings
from app.journeyguard.deps.network import has_console_access, is_local_request

LAB_RELEASE_PATH = "/mock-hospital/v1/admin/release-report"
_DOCS_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})


def kept_internal(request: Request) -> bool:
    path = request.url.path
    if path not in _DOCS_PATHS and not path.startswith("/mock-hospital/"):
        return False
    if is_local_request(request):
        return False
    return not (path == LAB_RELEASE_PATH and has_console_access(request))


class PublicDeploymentGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and settings.PUBLIC_DEPLOYMENT and kept_internal(Request(scope)):
            await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
            return
        await self.app(scope, receive, send)
