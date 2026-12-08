"""Live call board: what the AI receptionist is doing on each call, for front-desk staff.

Every voice turn is summarised (redacted transcript, reply, tools used and their outcome, extracted
booking details, escalation reason) and pushed to the staff stream as a `voice.call` event, so the staff
dashboard can watch calls in progress and step in. Kept in process memory with a small bound: the
journey engine in Postgres stays the source of truth; this board is an operational view.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import json
from typing import Any

from app.journeyguard.security.redaction import redact_text

MAX_CALLS = 25
MAX_TURNS = 30
ACTIVE_WINDOW_S = 120

# Tool -> the caller intent it serves, used to label the call.
_INTENT_BY_TOOL = {
    "escalate_to_human_staff": "Emergency / handoff",
    "reschedule_appointment": "Reschedule",
    "book_appointment": "Booking",
    "list_available_slots": "Booking",
    "check_report_status": "Report status",
    "check_queue_status": "Queue status",
    "request_follow_up": "Follow-up",
    "search_hospital_knowledge": "Hospital information",
    "register_new_patient": "New registration",
    "verify_caller": "Identity check",
    "get_patient_context": "Appointment details",
}
_INTENT_PRIORITY = list(_INTENT_BY_TOOL)

_SAFETY_LABELS = {
    "chest_pain_cardiac": "Chest pain / cardiac symptoms",
    "respiratory_distress": "Breathing difficulty",
    "neurological_stroke": "Possible stroke or seizure",
    "severe_bleeding_or_collapse": "Severe bleeding or collapse",
    "poisoning_overdose_anaphylaxis": "Poisoning, overdose or severe allergy",
    "self_harm_crisis": "Self-harm risk",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _outcome(name: str, result: dict[str, Any]) -> str:
    """One short word staff can scan: what happened when the agent used this tool."""
    if not isinstance(result, dict):
        return "done"
    if result.get("code"):
        return str(result["code"])
    if result.get("error"):
        return "FAILED"
    if name == "verify_caller":
        return "VERIFIED" if result.get("verified") else "NOT_VERIFIED"
    if name == "book_appointment":
        return "CONFIRMED" if result.get("verified") else "PENDING"
    if name == "reschedule_appointment":
        return "MOVED" if (result.get("new_booking") or {}).get("verified") else "PENDING"
    if name == "register_new_patient":
        return "REGISTERED" if result.get("patient_id") else "done"
    return "done"


class LiveCallBoard:
    def __init__(self) -> None:
        self._calls: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def record_turn(self, *, payload: dict[str, Any], latencies: dict[str, float]) -> dict[str, Any]:
        sid = str(payload.get("session_id") or "unknown")
        now = _now()
        call = self._calls.pop(sid, None) or {
            "session_id": sid,
            "started_at": now.isoformat(),
            "caller_name": None,
            "turns": [],
            "extracted": {},
            "escalation": None,
            "intent": None,
            "notifications": [],
        }
        self._calls[sid] = call  # most recent last
        while len(self._calls) > MAX_CALLS:
            self._calls.popitem(last=False)

        tools = [tc for tc in payload.get("tool_calls") or [] if isinstance(tc, dict)]
        safety = payload.get("safety_trigger") or None
        ex = call["extracted"]

        for tc in tools:
            name, args, res = tc.get("name"), tc.get("args") or {}, tc.get("result") or {}
            if not isinstance(res, dict):
                continue
            if name in ("register_new_patient", "verify_caller") and not res.get("error") and (
                res.get("patient_id") or res.get("verified")
            ):
                call["caller_name"] = str(args.get("full_name") or res.get("first_name") or call["caller_name"] or "")
            if name in ("list_available_slots", "book_appointment", "reschedule_appointment"):
                if args.get("department"):
                    ex["department"] = str(args["department"])
                if args.get("doctor_name"):
                    ex["doctor"] = str(args["doctor_name"])
                if args.get("preferred_time"):
                    ex["preferred_time"] = str(args["preferred_time"])
            if name == "book_appointment" and res.get("verified"):
                ex["appointment"] = " · ".join(
                    str(v) for v in (res.get("doctor_name"), res.get("department"), res.get("display_time_ist")) if v
                )
                self._notify(call, now, "SMS", "Patient's registered mobile",
                             f"Team VAP Hospital: your appointment is confirmed. {ex['appointment']}."
                             + (f" Ref {res['hospital_appointment_id']}." if res.get("hospital_appointment_id") else "")
                             + " Please arrive 15 minutes early.")
            if name == "reschedule_appointment" and (res.get("new_booking") or {}).get("verified"):
                nb = res["new_booking"]
                ex["appointment"] = " · ".join(
                    str(v) for v in (nb.get("doctor_name"), nb.get("department"), nb.get("display_time_ist")) if v
                ) or "Moved"
                self._notify(call, now, "SMS", "Patient's registered mobile",
                             f"Team VAP Hospital: your appointment has been moved to {ex['appointment']}. "
                             "Your earlier slot is cancelled.")
            if name == "escalate_to_human_staff" and call["escalation"] is None:
                call["escalation"] = {
                    "reason": str(args.get("concern_summary") or args.get("reason") or "Caller asked for a person"),
                    "at": now.isoformat(),
                    "source": "agent",
                }

        if safety and safety.get("must_escalate"):
            rule = str(safety.get("matched_rule") or "")
            call["escalation"] = {
                "reason": _SAFETY_LABELS.get(rule, rule.replace("_", " ") or "Emergency red flag"),
                "at": now.isoformat(),
                "source": "safety_rule",
            }

        if call["escalation"] and not any(n["channel"] == "Pager" for n in call["notifications"]):
            self._notify(call, now, "Pager", "On-call front desk",
                         f"URGENT voice call: {call['escalation']['reason']}. Open the staff dashboard Live Calls panel.")

        names = {tc.get("name") for tc in tools}
        if call["escalation"]:
            call["intent"] = "Emergency / handoff"
        else:
            for tool in _INTENT_PRIORITY:
                if tool in names and tool != "verify_caller":
                    call["intent"] = _INTENT_BY_TOOL[tool]
                    break

        call["turns"].append({
            "at": now.isoformat(),
            "caller": redact_text(str(payload.get("transcript") or "")),
            "reply": str(payload.get("reply_text") or ""),
            "tools": [{"name": tc.get("name"), "outcome": _outcome(str(tc.get("name")), tc.get("result") or {})} for tc in tools],
            "sources": [s.get("doc_id") for s in payload.get("grounded_sources") or [] if isinstance(s, dict)],
            "safety": (safety or {}).get("category"),
            "latency_ms": round(float(latencies.get("llm_ms") or latencies.get("total_ms") or 0)),
        })
        del call["turns"][:-MAX_TURNS]
        call.update({
            "last_activity_at": now.isoformat(),
            "language": payload.get("language_detected"),
            "identity_verified": bool(payload.get("identity_verified")),
            "journey_id": payload.get("journey_id"),
            "journey_code": payload.get("journey_code"),
            "journey_state": payload.get("journey_state"),
        })
        return self._view(call)

    @staticmethod
    def _notify(call: dict[str, Any], now: datetime, channel: str, to: str, text: str) -> None:
        """Mock outbox: records what would be sent (no real SMS or pager is contacted)."""
        if any(n["text"] == text for n in call["notifications"]):
            return
        call["notifications"].append({"channel": channel, "to": to, "text": text, "at": now.isoformat(), "status": "QUEUED (mock)"})

    def _view(self, call: dict[str, Any]) -> dict[str, Any]:
        last = datetime.fromisoformat(call["last_activity_at"])
        active = (_now() - last).total_seconds() <= ACTIVE_WINDOW_S
        return {**call, "status": "ACTIVE" if active else "ENDED", "turn_count": len(call["turns"])}

    def list_calls(self) -> list[dict[str, Any]]:
        return [self._view(c) for c in reversed(self._calls.values()) if c.get("last_activity_at")]

    @staticmethod
    def event(call: dict[str, Any]) -> str:
        return json.dumps({"v": 1, "type": "voice.call", "ts": _now().isoformat(), "call": call}, default=str)


live_calls = LiveCallBoard()
