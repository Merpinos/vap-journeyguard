"""A whole call through the real receptionist: a new caller gives their name, then their mobile number in two parts
across turns, hears it read back, says yes, and is registered with exactly that number. The model (OpenAI) and the
hospital API are mocked at the HTTP level; everything else (phone capture, redaction, forced tools) is real.
"""

import asyncio
import json

import httpx
import pytest

from app.journeyguard.config import settings
from app.voice_agent import orchestrator as orch_mod
from app.voice_agent.orchestrator import VoiceReceptionistOrchestrator

NUMBER = "9876543210"


class Hospital:
    def __init__(self) -> None:
        self.registered: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/jg/v1/patients/register":
            self.registered.append(json.loads(request.content))
            return httpx.Response(201, json={"patient_id": "PAT-9", "journey_id": "j-9", "journey_code": "JG-9"})
        if request.method == "GET" and path == "/api/jg/v1/journeys/j-9":
            return httpx.Response(200, json={"journey_id": "j-9", "journey_code": "JG-9", "state": "REGISTERED"})
        return httpx.Response(200, json={})


class Model:
    """Answers like the model would; records every request so we can check what it was shown."""

    def __init__(self, *, slow_first: float = 0.0) -> None:
        self.requests: list[dict] = []
        self.slow_first = slow_first

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        if self.slow_first and len(self.requests) == 1:
            await asyncio.sleep(self.slow_first)
        choice = body.get("tool_choice")
        if isinstance(choice, dict) and choice["function"]["name"] == "register_new_patient":
            # The model never sees the number, so it cannot pass it: the receptionist supplies the captured one.
            args = {"full_name": "Rahul Verma", "phone": "[REDACTED_PHONE]", "language": "en"}
            call = {"id": "c1", "type": "function", "function": {"name": "register_new_patient", "arguments": json.dumps(args)}}
            return _message({"role": "assistant", "content": None, "tool_calls": [call]})
        if body["messages"][-1]["role"] == "tool":
            return _message({"role": "assistant", "content": "Thank you, Rahul. How can I help you today?"})
        return _message({"role": "assistant", "content": "Welcome, Rahul. May I have your 10-digit mobile number?"})


def _message(msg: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": msg}]})


@pytest.fixture
def receptionist(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    orch = VoiceReceptionistOrchestrator()
    published: list[dict] = []

    async def _no_restore(*a, **k):
        return None

    async def _no_kb(query):
        return []

    async def _publish(payload, latencies, **kwargs):
        published.append(payload)

    monkeypatch.setattr(orch, "_restore_session", _no_restore)
    monkeypatch.setattr(orch, "_safe_kb_search", _no_kb)
    monkeypatch.setattr(orch, "_publish_live_call", _publish)
    return orch, published


async def _turn(orch, api, said: str, turn_id: str, **kwargs) -> list[dict]:
    return [ev async for ev in orch.stream_turn_events(
        api_client=api, token="t", turn_id=turn_id, utterance=said, session_id="call-1", language_hint="en",
        synthesize_audio=False, **kwargs,
    )]


def _reply(events: list[dict]) -> dict:
    return next(e for e in events if e["type"] == "reply.text")


@pytest.mark.asyncio
async def test_a_new_caller_is_registered_with_the_number_they_said_in_parts(receptionist):
    orch, published = receptionist
    hospital, model = Hospital(), Model()
    orch._openai_http = httpx.AsyncClient(transport=httpx.MockTransport(model))
    orch._openai_loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(transport=httpx.MockTransport(hospital), base_url="http://jg") as api:
        r1 = _reply(await _turn(orch, api, "Hi, I'm a new patient. My name is Rahul Verma.", "t1"))
        assert "mobile number" in r1["reply_text"]

        calls = len(model.requests)
        e2 = await _turn(orch, api, "My number is nine eight seven six five.", "t2")
        assert _reply(e2)["reply_text"] == (
            "I have 5 digits so far: 9 8 7 6 5. Please tell me the remaining 5 digits."
        )
        e3 = await _turn(orch, api, "four three two one zero", "t3")
        assert _reply(e3)["reply_text"] == "I heard 9 8 7 6 5, 4 3 2 1 0. Is that correct?"
        assert len(model.requests) == calls  # Vaani asked for the rest and read it back herself
        assert hospital.registered == []  # nothing is registered before the caller confirms

        r4 = _reply(await _turn(orch, api, "Yes, that's correct.", "t4"))
        assert r4["reply_text"] == "Thank you, Rahul. How can I help you today?"

    assert hospital.registered == [{"full_name": "Rahul Verma", "phone": NUMBER, "language": "en", "is_synthetic": True}]
    st = orch._sessions["call-1"]
    assert (st.identity_verified, st.patient_id, st.caller_name, st.spoken_phone) == (True, "PAT-9", "Rahul Verma", NUMBER)
    assert st.phone.status == "captured"

    # The number never reached the model, the staff board or the saved call: not as digits, not as words. (The
    # read-back in reply_text is spoken to the caller; staff and the saved call get reply_text_private.)
    board = [{"caller": p["transcript"], "reply": p["reply_text_private"]} for p in published]
    shown = json.dumps(model.requests) + json.dumps(board) + json.dumps(st.messages)
    for leak in (NUMBER, "98765", "9 8 7 6 5", "nine eight seven", "four three two"):
        assert leak not in shown, leak
    assert published[2]["reply_text_private"] == "I heard [REDACTED_PHONE]. Is that correct?"
    assert published[1]["reply_text_private"] == (
        "I have 5 digits so far: [REDACTED_PHONE]. Please tell me the remaining 5 digits."
    )
    assert published[1]["transcript"] == "My number is [REDACTED_PHONE]."
    await orch._openai_http.aclose()


@pytest.mark.asyncio
async def test_a_turn_answered_again_with_more_words_is_counted_once(receptionist):
    """The caller carried on talking before Vaani replied: the first attempt is dropped and the turn answered again
    with everything they said. The conversation holds their words once, not twice."""
    orch, _ = receptionist
    model = Model(slow_first=1.0)
    orch._openai_http = httpx.AsyncClient(transport=httpx.MockTransport(model))
    orch._openai_loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(transport=httpx.MockTransport(Hospital()), base_url="http://jg") as api:
        first = asyncio.create_task(_turn(orch, api, "Hi, I'm a new patient.", "t1"))
        await asyncio.sleep(0.3)  # the model is working on it
        assert orch.can_replace("call-1", "t1")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        await _turn(orch, api, "Hi, I'm a new patient. My name is Rahul Verma.", "t1", replaces_unfinished=True)
    users = [m["content"] for m in orch._sessions["call-1"].messages if m["role"] == "user"]
    assert users == ["Hi, I'm a new patient. My name is Rahul Verma."]
    assert not orch.can_replace("call-1", "t1")  # answered: never answered again
    await orch._openai_http.aclose()


def test_turn_context_knows_when_a_number_is_expected(receptionist):
    orch, _ = receptionist
    st = orch.get_or_create_state("call-2")
    assert not orch.turn_context("call-2").collecting_phone
    st.messages.append({"role": "assistant", "content": "Could you tell me your registered mobile number?"})
    assert orch.turn_context("call-2").collecting_phone
    st.phone.buffer = "98765"
    assert orch.turn_context("call-2").phone_digits == 5
    shown = orch.caller_words("call-2", "nine eight seven")
    assert shown["transcript"] == "[REDACTED_PHONE]"


def test_phone_capture_is_never_saved_with_the_call(receptionist):
    orch, _ = receptionist
    st = orch.get_or_create_state("call-3")
    st.phone.buffer = "98765"
    st.phone.heard = ["my number is nine eight seven six five"]
    snap = orch_mod.state_snapshot(st)
    assert not {"phone", "spoken_phone", "turn_snapshot"} & set(snap)


@pytest.mark.asyncio
async def test_a_number_said_across_a_pause_is_read_back_and_a_lookup_number_is_not(receptionist):
    orch, _ = receptionist
    model = Model()
    orch._openai_http = httpx.AsyncClient(transport=httpx.MockTransport(model))
    orch._openai_loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(transport=httpx.MockTransport(Hospital()), base_url="http://jg") as api:
        # One turn, two segments (the caller paused mid-number): read back before it is used.
        parts = ("My number is nine eight seven six five", "four three two one zero.")
        e = await _turn(orch, api, " ".join(parts), "t1", utterance_parts=parts)
        assert _reply(e)["reply_text"] == "I heard 9 8 7 6 5, 4 3 2 1 0. Is that correct?"
        assert model.requests == []
    async with httpx.AsyncClient(transport=httpx.MockTransport(Hospital()), base_url="http://jg") as api:
        # Said in one go by a caller who is not registering: used at once to look them up.
        orch._sessions.clear()
        await _turn(orch, api, "My number is nine eight seven six five four three two one zero.", "t2")
        assert model.requests[0]["tool_choice"] == {"type": "function", "function": {"name": "verify_caller"}}
    await orch._openai_http.aclose()


@pytest.mark.asyncio
async def test_a_number_that_will_create_a_record_is_read_back_first(receptionist):
    orch, _ = receptionist
    hospital, model = Hospital(), Model()
    orch._openai_http = httpx.AsyncClient(transport=httpx.MockTransport(model))
    orch._openai_loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(transport=httpx.MockTransport(hospital), base_url="http://jg") as api:
        await _turn(orch, api, "Hi, I'm a new patient. My name is Rahul Verma.", "t1")
        e = await _turn(orch, api, "My number is nine eight seven six five four three two one zero.", "t2")
        assert _reply(e)["reply_text"] == "I heard 9 8 7 6 5, 4 3 2 1 0. Is that correct?"
        assert hospital.registered == []
        await _turn(orch, api, "yes", "t3")
    assert [r["phone"] for r in hospital.registered] == [NUMBER]
    await orch._openai_http.aclose()
