from typing import Any
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse


class JGError(Exception):
    """Domain error serialized into the canonical Section 10.1 error envelope."""

    status_code: int = 400
    code: str = "BAD_REQUEST"

    def __init__(
        self,
        message: str = "",
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> None:
        super().__init__(message or self.code)
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.message = message or self.code
        self.details = details or {}
        self.correlation_id = correlation_id or str(uuid4())


class Unauthenticated(JGError):
    status_code = 401
    code = "UNAUTHENTICATED"


class Forbidden(JGError):
    status_code = 403
    code = "FORBIDDEN"


class AccessDenied(JGError):
    status_code = 403
    code = "ACCESS_DENIED"


class NotFound(JGError):
    status_code = 404
    code = "NOT_FOUND"


class InvalidTransition(JGError):
    status_code = 409
    code = "INVALID_TRANSITION"


class JourneyBlocked(JGError):
    status_code = 409
    code = "JOURNEY_BLOCKED"


class ReportNotReady(JGError):
    status_code = 409
    code = "REPORT_NOT_READY"


class ActiveBookingExists(JGError):
    status_code = 409
    code = "ACTIVE_BOOKING_EXISTS"


class SlotTaken(JGError):
    status_code = 409
    code = "SLOT_TAKEN"


class NotRetryable(JGError):
    status_code = 409
    code = "NOT_RETRYABLE"


class ConflictError(JGError):
    status_code = 409
    code = "CONFLICT"


class ValidationErrorJG(JGError):
    status_code = 422
    code = "VALIDATION_ERROR"


class DependencyUnavailable(JGError):
    status_code = 503
    code = "DEPENDENCY_UNAVAILABLE"


async def jg_error_handler(request: Request, exc: JGError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
                "correlation_id": exc.correlation_id,
            }
        },
    )
