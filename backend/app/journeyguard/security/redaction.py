import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Matches 12+ digit identifiers (e.g. Aadhaar / national ID / card numbers) with optional spaces/hyphens
_LONG_DIGIT_RE = re.compile(r"(?<!\d)(?:\d[\s-]?){11,}\d(?!\d)")
# Matches 10-11 digit phone numbers with optional country prefix (+91, etc.) and separators
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?){2}\d{3,5}(?!\d)")

DEFAULT_ALLOWED_KEYS: frozenset[str] = frozenset({
    "journey_id",
    "journey_code",
    "patient_id",
    "request_id",
    "appointment_id",
    "doctor_id",
    "slot_id",
    "report_id",
    "task_id",
    "escalation_id",
    "session_id",
    "recovery_id",
    "simulation_run_id",
    "consent_id",
    "status",
    "state",
    "from_state",
    "to_state",
    "kind",
    "error_code",
    "template_id",
    "verification_source",
    "fault_type",
    "service",
    "mode",
    "urgency",
    "risk_source",
    "resolution",
    "method",
    "reason",
})

EVENT_KEY_WHITELIST: dict[str, frozenset[str]] = {
    "DUPLICATE_REQUEST_BLOCKED": frozenset({"request_id", "status", "slot_id"}),
    "APPOINTMENT_VERIFIED": frozenset({"appointment_id", "request_id", "verification_source"}),
    "REPORT_READY_DEFERRED": frozenset({"report_id", "state"}),
    "ESCALATION_RAISED": frozenset({"escalation_id", "urgency", "risk_source", "consent_id"}),
    "FAULT_INJECTED": frozenset({"fault_type", "service", "mode", "report_id"}),
    "TEMPLATE_DELIVERED": frozenset({"template_id", "verified", "request_id"}),
}


def redact_text(value: str) -> str:
    """Best-effort regex redaction of emails, phone numbers, and 12+ digit numbers (Section 15)."""
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    redacted = _LONG_DIGIT_RE.sub("[REDACTED_NUMBER]", redacted)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, str):
        return redact_text(val)
    if isinstance(val, dict):
        return {k: _sanitize_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_value(item) for item in val]
    return val


def redact_payload(event_type: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    """Filter payload to whitelisted keys for event_type and redact sensitive strings (UT-06)."""
    if not payload:
        return {}
    allowed = EVENT_KEY_WHITELIST.get(event_type, DEFAULT_ALLOWED_KEYS)
    return {
        k: _sanitize_value(v)
        for k, v in payload.items()
        if k in allowed
    }
