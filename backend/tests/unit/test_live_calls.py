import json
from datetime import datetime, timedelta, timezone

from app.voice_agent.live_calls import ACTIVE_WINDOW_S, MAX_CALLS, LiveCallBoard


def _turn(sid: str, transcript: str, tools: list[dict] | None = None, safety: dict | None = None, **extra) -> dict:
    return {
        "session_id": sid,
        "transcript": transcript,
        "reply_text": "ok",
        "tool_calls": tools or [],
        "grounded_sources": [],
        "safety_trigger": safety,
        "identity_verified": extra.get("verified", False),
        "journey_state": extra.get("state"),
        "language_detected": "en",
    }


def test_booking_call_is_summarised_for_staff() -> None:
    board = LiveCallBoard()
    board.record_turn(
        payload=_turn("s1", "I'm new, Kiran Shah, 9123400333", [
            {"name": "register_new_patient", "args": {"full_name": "Kiran Shah"}, "result": {"patient_id": "PAT-X"}},
        ], verified=True),
        latencies={"llm_ms": 900},
    )
    call = board.record_turn(
        payload=_turn("s1", "cardiology tomorrow morning", [
            {"name": "book_appointment", "args": {"department": "cardiology", "preferred_time": "tomorrow morning"},
             "result": {"verified": True, "doctor_name": "Dr. Arjun Patel", "department": "Cardiology",
                        "display_time_ist": "Thu 10 Dec 10:00 AM IST"}},
        ], verified=True, state="APPOINTMENT_CONFIRMED"),
        latencies={"llm_ms": 1200},
    )
    assert call["caller_name"] == "Kiran Shah"
    assert call["intent"] == "Booking"
    assert call["extracted"]["department"] == "cardiology"
    assert "Dr. Arjun Patel" in call["extracted"]["appointment"]
    assert call["turns"][-1]["tools"] == [{"name": "book_appointment", "outcome": "CONFIRMED"}]
    assert call["status"] == "ACTIVE" and call["turn_count"] == 2
    # Phone numbers never reach the staff stream.
    assert "9123400333" not in json.dumps(call)


def test_emergency_reason_comes_from_safety_rule() -> None:
    board = LiveCallBoard()
    call = board.record_turn(
        payload=_turn("s2", "chest pain", [{"name": "escalate_to_human_staff", "result": {}}],
                      safety={"category": "EMERGENCY", "matched_rule": "chest_pain_cardiac", "must_escalate": True}),
        latencies={},
    )
    assert call["intent"] == "Emergency / handoff"
    assert call["escalation"]["reason"] == "Chest pain / cardiac symptoms"
    assert json.loads(LiveCallBoard.event(call))["type"] == "voice.call"


def test_board_is_bounded_and_newest_first() -> None:
    board = LiveCallBoard()
    for i in range(MAX_CALLS + 5):
        board.record_turn(payload=_turn(f"s{i}", "hello"), latencies={})
    calls = board.list_calls()
    assert len(calls) == MAX_CALLS
    assert calls[0]["session_id"] == f"s{MAX_CALLS + 4}"


def test_confirmation_and_escalation_queue_mock_notifications() -> None:
    board = LiveCallBoard()
    call = board.record_turn(
        payload=_turn("s3", "book", [{"name": "book_appointment", "args": {},
                                      "result": {"verified": True, "doctor_name": "Dr. A", "hospital_appointment_id": "APT-1"}}]),
        latencies={},
    )
    assert [n["channel"] for n in call["notifications"]] == ["SMS"]
    assert "APT-1" in call["notifications"][0]["text"]
    call = board.record_turn(
        payload=_turn("s3", "chest pain", safety={"category": "EMERGENCY", "matched_rule": "chest_pain_cardiac", "must_escalate": True}),
        latencies={},
    )
    assert [n["channel"] for n in call["notifications"]] == ["SMS", "Pager"]


def test_queue_status_counts_bookings_ahead_today() -> None:
    from datetime import datetime, timedelta, timezone

    from app.voice_agent.orchestrator import queue_status

    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime(2026, 12, 9, 10, 0, tzinfo=ist)
    day = "2026-12-09"
    slots = [
        {"slot_id": "a", "date_ist": day, "time_24h": "09:00", "status": "BOOKED"},  # already past
        {"slot_id": "b", "date_ist": day, "time_24h": "10:30", "status": "BOOKED"},
        {"slot_id": "c", "date_ist": day, "time_24h": "11:00", "status": "OPEN"},
        {"slot_id": "d", "date_ist": day, "time_24h": "11:30", "status": "BOOKED"},
        {"slot_id": "me", "date_ist": day, "time_24h": "12:00", "time_12h": "12:00 PM", "status": "BOOKED", "doctor_name": "Dr. A"},
    ]
    res = queue_status(slots, "me", now=now)
    assert res["patients_ahead"] == 2 and res["is_today"] is True
    assert res["appointment"].startswith("today")
    assert queue_status(slots, "missing", now=now)["code"] == "APPOINTMENT_NOT_FOUND"


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def test_a_call_is_live_while_its_line_is_open_and_ends_when_the_caller_hangs_up() -> None:
    board = LiveCallBoard()
    board.line_opened("w1")
    board.record_turn(payload=_turn("w1", "hello"), latencies={})
    board._calls["w1"]["last_activity_at"] = _ago(10 * 60)  # quiet, but still on the line
    assert board.list_calls()[0]["status"] == "ACTIVE"

    board._calls["w1"]["last_activity_at"] = _ago(1)
    ended = board.line_closed("w1")
    assert ended is not None and ended["status"] == "ENDED" and ended["ended_at"]
    assert board.list_calls()[0]["status"] == "ENDED"  # at once, not two minutes later

    board.line_opened("w1")  # the same session calls again (the staff console)
    assert board.list_calls()[0]["status"] == "ACTIVE" and "ended_at" not in board._calls["w1"]

    board.line_opened("w2")
    assert board.line_closed("w2") is None  # hung up before saying anything: no call to show


def test_a_call_whose_line_was_never_seen_falls_back_to_its_last_turn() -> None:
    board = LiveCallBoard()
    board.record_turn(payload=_turn("r1", "hello"), latencies={})  # e.g. carried over an API restart
    assert board.list_calls()[0]["status"] == "ACTIVE"
    board._calls["r1"]["last_activity_at"] = _ago(ACTIVE_WINDOW_S + 5)
    assert board.list_calls()[0]["status"] == "ENDED"


def test_a_handoff_points_staff_to_where_they_call_back() -> None:
    board = LiveCallBoard()
    call = board.record_turn(
        payload=_turn("h1", "I want to talk to a person", [
            {"name": "transfer_to_staff", "args": {"reason": "CALLER_REQUEST"}, "result": {"handoff_id": "ho-1"}},
        ]),
        latencies={},
    )
    queued = next(n for n in call["notifications"] if n["channel"] == "Queue")
    assert "Callers waiting for a person" in queued["text"]


def test_front_desk_actions_are_recorded_on_the_card_and_reach_an_open_line():
    import asyncio

    from app.voice_agent.live_calls import LiveCallBoard

    board = LiveCallBoard()
    board.record_turn(payload={"session_id": "web-a", "transcript": "hi", "reply_text": "Hello"}, latencies={})
    assert board.send_control("web-a", {"action": "end"}) is False  # no open line yet
    controls = board.line_opened("web-a")
    assert board.send_control("web-a", {"action": "escalate", "message": "m"}) is True
    assert controls.get_nowait()["action"] == "escalate"
    card = board.note_staff_action("web-a", action="escalate", by="desk-1", escalation="Escalated by the front desk")
    assert card["escalation"]["source"] == "staff" and card["staff_actions"][0]["by"] == "desk-1"
    assert board.note_staff_action("unknown", action="end", by="desk-1") is None
    board.line_closed("web-a")
    assert board.send_control("web-a", {"action": "end"}) is False
    assert isinstance(controls, asyncio.Queue)
