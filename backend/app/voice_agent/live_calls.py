"""Live call board: what the AI receptionist is doing on each call, for front-desk staff.

Every voice turn is summarised (redacted transcript, reply, tools used and their outcome, extracted
booking details, escalation reason) and pushed to the staff stream as a `voice.call` event, so the staff
dashboard can watch calls in progress and step in. Kept in process memory with a small bound: the
journey engine in Postgres stays the source of truth; this board is an operational view.

A call is Live while its line is open (web call page, staff console or phone stream) and Ended as soon as the
caller hangs up or the line drops. A call whose line this process never saw (an API restart, or the console's
one-off turns) counts as Live for ACTIVE_WINDOW_S after its last turn.
"""

from __future__ import annotations

import asyncio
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
    "transfer_to_staff": "Staff handoff",
    "reschedule_appointment": "Reschedule",
    "book_appointment": "Booking",
    "list_available_slots": "Booking",
    "record_intake": "Pre-visit intake",
    "check_report_status": "Report status",
    "check_queue_status": "Queue status",
    "request_follow_up": "Follow-up",
    "search_hospital_knowledge": "Hospital information",
    "register_new_patient": "New registration",
    "verify_caller": "Identity check",
    "get_patient_context": "Appointment details",
}
_INTENT_PRIORITY = list(_INTENT_BY_TOOL)

_HANDOFF_LABELS = {
    "CALLER_REQUEST": "Caller asked for a person",
    "CALLER_UPSET": "Caller is upset",
    "CALLER_CONFUSED": "Caller is confused",
    "AGENT_CANNOT_HELP": "AI could not help",
    "VERIFICATION_FAILED": "Could not verify caller",
}
_INTAKE_KEYS = ("visit_reason", "existing_conditions", "allergies", "current_medications", "insurance", "assistance_needs")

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
    if name == "record_intake":
        return "SAVED" if result.get("saved") else "NOT_SAVED"
    if name == "transfer_to_staff":
        return "QUEUED" if result.get("handoff_id") else "FAILED"
    if name == "check_report_status":
        reports = result.get("reports") or []
        return "READY" if any(r.get("status") == "READY" for r in reports) else ("PENDING" if reports else "NONE")
    if name == "request_follow_up":
        return str(result.get("status") or "done")
    return "done"


class LiveCallBoard:
    def __init__(self) -> None:
        self._calls: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._open_lines: set[str] = set()
        # Front-desk instructions for an open line (take over, transfer, escalate, end), read by its socket.
        self._controls: dict[str, asyncio.Queue[dict[str, Any]]] = {}

    def line_opened(self, session_id: str) -> asyncio.Queue[dict[str, Any]]:
        """The caller's line is open: their call shows Live until it closes, however quiet it gets. Returns the
        queue the line's socket reads front-desk instructions from."""
        self._open_lines.add(session_id)
        controls = self._controls.setdefault(session_id, asyncio.Queue())
        call = self._calls.get(session_id)
        if call is not None:
            call.pop("ended_at", None)
        return controls

    def is_open(self, session_id: str) -> bool:
        return session_id in self._open_lines

    def send_control(self, session_id: str, instruction: dict[str, Any]) -> bool:
        """Pass a front-desk instruction to the caller's open line. False if the line is not open here."""
        controls = self._controls.get(session_id)
        if controls is None or session_id not in self._open_lines:
            return False
        controls.put_nowait(instruction)
        return True

    def note_staff_action(
        self, session_id: str, *, action: str, by: str, escalation: str | None = None, handoff: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Record on the call card what the front desk did, so every console shows it. None if the call is unknown."""
        call = self._calls.get(session_id)
        if call is None:
            return None
        now = _now().isoformat()
        call.setdefault("staff_actions", []).append({"action": action, "by": by, "at": now})
        if escalation and not call.get("escalation"):
            call["escalation"] = {"reason": escalation, "at": now, "source": "staff"}
        if handoff and not call.get("handoff"):
            call["handoff"] = {**handoff, "at": now}
        return self._view(call)

    def line_closed(self, session_id: str) -> dict[str, Any] | None:
        """The caller hung up or the line dropped: the call shows Ended at once. None if it never had a turn."""
        self._open_lines.discard(session_id)
        self._controls.pop(session_id, None)
        call = self._calls.get(session_id)
        if call is None or not call.get("last_activity_at"):
            return None
        call["ended_at"] = _now().isoformat()
        return self._view(call)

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
            "handoff": None,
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
            if name == "verify_caller" and res.get("unfinished_from_last_call"):
                ex["recalled"] = str(res["unfinished_from_last_call"])
            if name == "record_intake" and res.get("saved"):
                intake = ex.setdefault("intake", {})
                for key in res.get("recorded") or []:
                    if key in _INTAKE_KEYS and args.get(key):
                        intake[key] = redact_text(str(args[key]))[:200]
            if name == "transfer_to_staff" and res.get("handoff_id") and not call.get("handoff"):
                reason = str(args.get("reason") or "CALLER_REQUEST")
                call["handoff"] = {
                    "reason": _HANDOFF_LABELS.get(reason, reason),
                    "summary": redact_text(str(args.get("summary") or ""))[:300],
                    "at": now.isoformat(),
                    "handoff_id": res["handoff_id"],
                }
                self._notify(call, now, "Queue", "Front desk callback queue",
                             f"Voice caller needs a person: {call['handoff']['reason']}. "
                             "Call them back from Callers waiting for a person.")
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
        elif call.get("handoff"):
            call["intent"] = "Staff handoff"
        else:
            for tool in _INTENT_PRIORITY:
                if tool in names and tool != "verify_caller":
                    call["intent"] = _INTENT_BY_TOOL[tool]
                    break

        call["turns"].append({
            "at": now.isoformat(),
            "caller": redact_text(str(payload.get("transcript") or "")),
            # A read-back of the caller's number is spoken to them but never shown on the board or saved.
            "reply": str(payload.get("reply_text_private") or payload.get("reply_text") or ""),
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
            "patient_id": payload.get("patient_id") if payload.get("identity_verified") else None,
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

    def hydrate(self, call: dict[str, Any]) -> None:
        """Put back a call saved in Postgres (after an API restart), so its next turn continues the same card."""
        sid = str(call.get("session_id") or "")
        if not sid or sid in self._calls:
            return
        restored = {k: v for k, v in call.items() if k not in ("status", "turn_count")}
        for key, default in (("turns", []), ("extracted", {}), ("notifications", [])):
            restored.setdefault(key, default)
        self._calls[sid] = restored
        while len(self._calls) > MAX_CALLS:
            self._calls.popitem(last=False)

    def view(self, call: dict[str, Any]) -> dict[str, Any]:
        return self._view(call)

    def _view(self, call: dict[str, Any]) -> dict[str, Any]:
        if call.get("session_id") in self._open_lines:
            active = True
        elif call.get("ended_at"):
            active = False
        else:
            last = datetime.fromisoformat(call["last_activity_at"])
            active = (_now() - last).total_seconds() <= ACTIVE_WINDOW_S
        return {**call, "status": "ACTIVE" if active else "ENDED", "turn_count": len(call["turns"])}

    def list_calls(self) -> list[dict[str, Any]]:
        return [self._view(c) for c in reversed(self._calls.values()) if c.get("last_activity_at")]

    @staticmethod
    def event(call: dict[str, Any]) -> str:
        return json.dumps({"v": 1, "type": "voice.call", "ts": _now().isoformat(), "call": call}, default=str)


live_calls = LiveCallBoard()
