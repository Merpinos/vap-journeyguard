"""Confirmation fact checks, the model's view of tool results, saved call state, spoken acknowledgement and
ordered parallel speech, IST template times, and redaction of spoken Indian mobile numbers."""

import asyncio

import pytest

import app.voice_agent.orchestrator as orch_mod
from app.journeyguard.security.redaction import redact_text
from app.journeyguard.services.timefmt import ist_facts
from app.voice_agent.orchestrator import (
    ConversationState,
    VoiceReceptionistOrchestrator,
    fact_problems,
    model_view,
    spoken_times,
    state_from_snapshot,
    state_snapshot,
    strip_utc_asides,
)

BOOKED = {
    "appointment": {"reference": "APT-7221DB", "starts_at": "2026-12-10T06:00:00+00:00"},
    "display_time_ist": "10 Dec 2026, 11:30 AM IST",
}


def test_template_times_are_spoken_in_ist_not_utc():
    assert ist_facts("2026-12-10T06:00:00+00:00") == {"date": "10 Dec 2026", "time": "11:30 AM IST"}
    assert ist_facts("2026-12-10T09:00:00Z")["time"] == "2:30 PM IST"


def test_model_never_sees_utc_timestamps_or_internal_ids():
    seen = model_view({**BOOKED, "voice": {"facts": {"time": "06:00"}}, "journey_id": "j", "request_id": "r",
                       "slots": [{"slot_id": "S1", "starts_at": "2026-12-10T09:00:00Z"}]})
    assert seen["appointment"] == {"reference": "APT-7221DB", "when_ist": "Thu 10 Dec 2026, 11:30 AM IST"}
    assert seen["slots"] == [{"slot_id": "S1", "when_ist": "Thu 10 Dec 2026, 02:30 PM IST"}]
    assert "voice" not in seen and "journey_id" not in seen and "request_id" not in seen


def test_confirmation_with_invented_time_or_reference_is_flagged():
    sources = str(model_view(BOOKED)) + " OPD 8:00 AM to 6:00 PM"
    assert fact_problems("Booked for tomorrow at 11:30 AM. Reference APT-7221DB.", sources) == []
    assert fact_problems("Booked for 11:30 AM; OPD opens at 8 AM.", sources) == []
    problems = fact_problems("Booked for 10:30 AM, reference APT-999999.", sources)
    assert any("APT-999999" in p for p in problems) and any("10:30" in p for p in problems)
    assert fact_problems("Booked at 11:30 AM IST (06:00 UTC).", sources) == ["UTC time"]
    assert strip_utc_asides("at 11:30 AM IST (06:00 UTC). Ref APT-1.") == "at 11:30 AM IST. Ref APT-1."


def test_spoken_times_read_12h_24h_and_ignore_dates_and_phone_numbers():
    assert spoken_times("2:30 p.m., 14:30 and 9am") == [{870}, {870}, {540}]
    assert spoken_times("on 10.12.2026, call 98123 45678") == []


def test_reply_is_replaced_by_the_systems_confirmation_when_facts_do_not_match():
    orch = VoiceReceptionistOrchestrator()
    st = ConversationState(session_id="s")
    tool_calls = [{"name": "book_appointment", "result": {
        **BOOKED, "verified": True, "spoken_text": "Your appointment with Dr. Arjun Patel on 10 Dec 2026 at 11:30 AM IST "
        "is confirmed. Your reference is APT-7221DB."}}]
    bad = "Done! You're booked at 10:00 AM, reference APT-123456. What is the visit for?"
    fixed = orch._check_confirmation_facts(bad, st=st, transcript="book it", tool_calls=tool_calls, kb_hits=[], lang="en")
    assert fixed.startswith("Your appointment with Dr. Arjun Patel on 10 Dec 2026 at 11:30 AM IST")
    assert fixed.endswith("What is the visit for?")
    no_ref = "You're booked with Dr. Arjun Patel tomorrow at 11:30 AM."
    out = orch._check_confirmation_facts(no_ref, st=st, transcript="", tool_calls=tool_calls, kb_hits=[], lang="en")
    assert out == no_ref + " Your reference is APT-7221DB."


def test_saved_state_round_trips_without_the_spoken_phone():
    st = ConversationState(session_id="call-1", patient_id="PAT-1", identity_verified=True, spoken_phone="9876543210")
    st.messages = [{"role": "user", "content": f"turn {i}"} for i in range(30)]
    snap = state_snapshot(st)
    assert "spoken_phone" not in snap and len(snap["messages"]) == 20
    back = state_from_snapshot({**snap, "unknown_field": 1})
    assert back is not None and back.patient_id == "PAT-1" and back.identity_verified and back.spoken_phone is None
    assert state_from_snapshot({}) is None


def test_spoken_indian_mobile_numbers_are_redacted():
    for said in ("98765 43210", "98123-45678", "9 8 7 6 5 4 3 2 1 0", "0 98765 43210", "9876543210"):
        assert "REDACTED" in redact_text(f"my number is {said}"), said
    assert redact_text("at 10:30 on 10.12.2026, ref APT-7221DB") == "at 10:30 on 10.12.2026, ref APT-7221DB"


class _FakeSpeech:
    is_configured = True

    def __init__(self):
        self.started: list[str] = []

    async def synthesize_wav(self, text: str):
        self.started.append(text)
        await asyncio.sleep(0.05 if text.startswith("Second") else 0.1)  # later sentence finishes first
        return b"RIFF" + text.encode(), 5.0


@pytest.mark.asyncio
async def test_slow_turn_gets_an_acknowledgement_and_sentences_arrive_in_order(monkeypatch):
    monkeypatch.setattr(orch_mod, "ACK_AFTER_S", 0.05)
    orch = VoiceReceptionistOrchestrator()
    orch.speech = _FakeSpeech()
    orch.__dict__["_ack_cache"] = {"en": ("Let me check that.", "QUNL")}

    async def _no_restore(*a, **k):
        return None

    async def _slow_reply(transcript, **kwargs):
        await asyncio.sleep(0.3)
        return {"reply_text": "First sentence here. Second sentence here.", "session_id": "s"}

    monkeypatch.setattr(orch, "_restore_session", _no_restore)
    monkeypatch.setattr(orch, "_compute_turn_reply", _slow_reply)
    events = [ev async for ev in orch.stream_turn_events(
        api_client=None, token="t", turn_id="t1", utterance="Is my report ready?", session_id="s", language_hint="en",
    )]
    kinds = [(e["type"], e.get("seq")) for e in events if e["type"] in ("tts.chunk", "reply.text")]
    assert kinds == [("tts.chunk", -1), ("reply.text", None), ("tts.chunk", 0), ("tts.chunk", 1)]
    assert events[[e["type"] for e in events].index("tts.chunk")]["acknowledgement"] is True
    done = next(e for e in events if e["type"] == "turn.complete")["latencies_ms"]
    assert done["first_audio_ms"] < done["first_answer_audio_ms"]


def test_audit_payload_keeps_identifiers_but_redacts_free_text():
    from app.journeyguard.security.redaction import redact_payload

    out = redact_payload("DUPLICATE_REQUEST_BLOCKED", {"slot_id": "SLOT-204-1210-1430", "status": "call 98123 45678"})
    assert out["slot_id"] == "SLOT-204-1210-1430"
    assert "98123" not in out["status"]
    assert "98123" not in str(redact_payload("DUPLICATE_REQUEST_BLOCKED", {"slot_id": "my number is 98123 45678"}))
