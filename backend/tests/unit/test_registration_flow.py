"""A new caller registering in Hindi, English or Hinglish: the number Vaani reads back and the caller confirms is the
number that reaches the registration API, and a failure keeps what the caller already gave.

The bug these tests pin down: Vaani read the number back, the caller said "हाँ बिल्कुल सही है", and registration
still failed with "the system did not get your 10-digit number". Python's `\\b` never matches after a Hindi word
that ends in a vowel sign or nasal mark ("हाँ", "सही"), so every Hindi "yes" to a read-back was ignored, the number
thrown away, and the registration tool found no number (PHONE_REQUIRED). Replays of that call are at the end.

The model (OpenAI) and the hospital API are mocked at the HTTP level; phone capture, confirmation, redaction, the
forced registration and the payload are the real code. The hospital mock checks every payload against the API's
own schema (RegisterPatientIn).
"""

import asyncio
import json
import logging

import httpx
import pytest
from pydantic import ValidationError

from app.journeyguard.config import settings
from app.journeyguard.schemas.journeys import RegisterPatientIn
from app.voice_agent.orchestrator import (
    ConversationState,
    VoiceReceptionistOrchestrator,
    caller_said_name,
    registration_stage,
)
from app.voice_agent.phone_numbers import PhoneCapture, capture_phone, confirmation_answer, phone_prompt

# Test numbers only (valid-looking Indian mobiles); production code never contains a number.
NUMBER = "9876543210"
OTHER = "9123456780"
SPOKEN = {NUMBER: "98765 43210", OTHER: "91234 56780"}


# -- Mocks ---------------------------------------------------------------------------------------------------------


class Hospital:
    """The registration API. `failures` are answered first, in order: (status, body) or an httpx exception."""

    def __init__(self, failures: list | None = None) -> None:
        self.registered: list[dict] = []
        self.failures = list(failures or [])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/jg/v1/patients/register":
            payload = json.loads(request.content)
            self.registered.append(payload)
            if self.failures:
                failure = self.failures.pop(0)
                if isinstance(failure, Exception):
                    raise failure
                return httpx.Response(failure[0], json=failure[1])
            try:  # exactly what FastAPI does with the request body
                RegisterPatientIn.model_validate(payload)
            except ValidationError as exc:
                return httpx.Response(422, json={"detail": exc.errors(include_input=False, include_url=False)})
            return httpx.Response(201, json={"patient_id": "PAT-V-1", "journey_id": "j-9", "journey_code": "JG-9"})
        if request.method == "GET" and path == "/api/jg/v1/journeys/j-9":
            return httpx.Response(200, json={"journey_id": "j-9", "journey_code": "JG-9", "state": "REGISTERED"})
        return httpx.Response(200, json={})


class Model:
    """Answers like the model would. Asked to register, it passes the name it heard (`name`) and, for the number,
    [REDACTED_PHONE] (or made-up digits, `phone_arg`): it never sees the real number."""

    def __init__(self, *, name: str = "राहुल वर्मा", phone_arg: str = "[REDACTED_PHONE]") -> None:
        self.requests: list[dict] = []
        self.name = name
        self.phone_arg = phone_arg

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        choice = body.get("tool_choice")
        last = body["messages"][-1]
        if isinstance(choice, dict) and choice["function"]["name"] == "register_new_patient":
            args = {"full_name": self.name, "phone": self.phone_arg, "language": "hi"}
            call = {"id": f"c{len(self.requests)}", "type": "function",
                    "function": {"name": "register_new_patient", "arguments": json.dumps(args, ensure_ascii=False)}}
            return _message({"role": "assistant", "content": None, "tool_calls": [call]})
        if last["role"] == "tool":
            result = json.loads(last["content"])
            if result.get("error"):
                return _message({"role": "assistant", "content": f"माफ़ कीजिए, रजिस्ट्रेशन नहीं हो पाया ({result.get('code')})।"})
            return _message({"role": "assistant", "content": "धन्यवाद, आपका रजिस्ट्रेशन हो गया है। मैं आपकी क्या मदद करूँ?"})
        return _message({"role": "assistant", "content": "कृपया अपना 10 अंकों का मोबाइल नंबर बताइए।"})


def _message(msg: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": msg}]})


@pytest.fixture
def receptionist(monkeypatch, caplog):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    # The app gives the voice agent's logs their own console handler (app.main._voice_logs); let caplog see them.
    monkeypatch.setattr(logging.getLogger("app.voice_agent"), "propagate", True)
    caplog.set_level(logging.INFO, logger="app.voice_agent.orchestrator")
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


class Call:
    """One phone call through the real receptionist, with the mocked model and hospital."""

    def __init__(self, orch, hospital: Hospital, model: Model) -> None:
        self.orch, self.hospital, self.model = orch, hospital, model
        self.n = 0

    async def __aenter__(self):
        self.orch._openai_http = httpx.AsyncClient(transport=httpx.MockTransport(self.model))
        self.orch._openai_loop = asyncio.get_running_loop()
        self.api = httpx.AsyncClient(transport=httpx.MockTransport(self.hospital), base_url="http://jg")
        return self

    async def __aexit__(self, *exc):
        await self.api.aclose()
        await self.orch._openai_http.aclose()

    async def say(self, text: str, lang: str = "hi") -> dict:
        self.n += 1
        events = [ev async for ev in self.orch.stream_turn_events(
            api_client=self.api, token="t", turn_id=f"t{self.n}", utterance=text, session_id="call-1",
            language_hint=lang, synthesize_audio=False,
        )]
        return next(e for e in events if e["type"] == "reply.text")

    @property
    def st(self) -> ConversationState:
        return self.orch._sessions["call-1"]


def _read_back(number: str, lang: str = "hi") -> str:
    from app.voice_agent.phone_numbers import PhoneOutcome

    return phone_prompt(PhoneOutcome("confirm", number), lang)


def _asks_for_number(reply: str) -> bool:
    return any(w in reply for w in ("नंबर बताइए", "नंबर फिर से", "mobile number again", "10-digit mobile number"))


def _tool_results(model: Model) -> list[dict]:
    return [json.loads(m["content"]) for body in model.requests for m in body["messages"] if m["role"] == "tool"]


def _assert_number_never_shown(call: Call, published: list[dict], caplog, *numbers: str) -> None:
    shown = json.dumps(call.model.requests, ensure_ascii=False) + json.dumps(call.st.messages, ensure_ascii=False)
    shown += json.dumps([[p["transcript"], p["reply_text_private"]] for p in published], ensure_ascii=False)
    for number in numbers:
        for leak in (number, number[:5], number[5:]):
            assert leak not in shown, f"model/board/saved call saw {leak}"
            assert leak not in caplog.text, f"logs have {leak}"


# -- 1. "हाँ बिल्कुल सही है" confirms the read-back number ------------------------------------------------------


# Every confirmation the caller of the failed call said, and other everyday ones. Each used to be ignored.
HINDI_AND_HINGLISH_YES = [
    "हाँ बिल्कुल सही है", "हाँ बिलकुल सही है मेरा ये number", "हाँ", "हां", "हाँ हाँ सही है", "हाँ जी", "जी हाँ",
    "जी", "हा सही है।", "अः हाँ सही है", "ठीक है", "बिल्कुल", "सही है", "मेरा ये number सही है",
    "haan ji bilkul sahi hai", "haan sahi hai", "yes", "Yes, that's right.", "correct",
]


@pytest.mark.parametrize("said", HINDI_AND_HINGLISH_YES)
def test_1_every_yes_confirms_the_read_back_number(said: str):
    cap = PhoneCapture(pending_confirm=NUMBER, status="pending_confirm")
    out = capture_phone(cap, said)
    assert (out.kind, out.digits) == ("confirmed", NUMBER)
    assert cap.status == "captured" and cap.pending_confirm is None
    assert confirmation_answer(said) == "yes"


@pytest.mark.asyncio
async def test_1_a_hindi_yes_registers_the_caller_with_the_number_read_back(receptionist, caplog):
    orch, published = receptionist
    async with Call(orch, Hospital(), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        r2 = await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        assert r2["reply_text"] == _read_back(NUMBER)
        assert registration_stage(call.st) == "AWAITING_PHONE_CONFIRMATION"
        assert call.hospital.registered == []

        r3 = await call.say("हाँ बिल्कुल सही है")
        assert not _asks_for_number(r3["reply_text"])
        assert "रजिस्ट्रेशन हो गया" in r3["reply_text"]

    assert call.hospital.registered == [
        {"full_name": "राहुल वर्मा", "phone": NUMBER, "language": "hi", "is_synthetic": True}
    ]
    st = call.st
    assert (st.spoken_phone, st.phone_verified, st.identity_verified, st.patient_id) == (NUMBER, True, True, "PAT-V-1")
    assert registration_stage(st) == "REGISTRATION_SUCCESS"
    # Every step was logged, in order, and never with the number.
    events = [line.split("event=")[1].split()[0] for line in caplog.text.splitlines() if "voice.flow event=" in line]
    for step in ("phone_extracted", "phone_validated", "phone_confirmation", "registration_attempt", "registration_response"):
        assert step in events, step
    assert events.index("phone_confirmation") < events.index("registration_attempt") < events.index("registration_response")
    assert "answer=yes" in caplog.text and "ok=True status=201" in caplog.text
    _assert_number_never_shown(call, published, caplog, NUMBER)


# -- 2. The API gets the same normalized 10-digit string ------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [
    f"मेरा नंबर {SPOKEN[NUMBER]} है",
    "मेरा नंबर नौ आठ सात छह पाँच चार तीन दो एक शून्य है",
    "my number is plus nine one nine eight seven six five four three two one zero",
    "मेरा नंबर 0 98765 43210 है",
])
async def test_2_registration_receives_the_confirmed_number_as_a_10_digit_string(receptionist, said):
    orch, _ = receptionist
    # The model passes made-up digits for the number (it only ever sees [REDACTED_PHONE]): never used.
    async with Call(orch, Hospital(), Model(phone_arg="9000000001")) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        assert (await call.say(said))["reply_text"] == _read_back(NUMBER)
        await call.say("जी हाँ")
    (payload,) = call.hospital.registered
    assert payload["phone"] == NUMBER and isinstance(payload["phone"], str)
    assert len(payload["phone"]) == 10 and payload["phone"].isdigit()
    assert call.st.spoken_phone == payload["phone"]


# -- 3. An API error keeps the number (and the name), and says why ---------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("failure", "code"), [
    ((422, {"detail": [{"loc": ["body", "language"], "msg": "Input should be 'en', 'hi' or 'hinglish'",
                        "type": "literal_error"}]}), "VALIDATION_ERROR"),
    ((500, {"detail": "database unavailable"}), "HTTP_500"),
    ((409, {"detail": {"code": "DUPLICATE_PATIENT", "message": "already registered"}}), "DUPLICATE_PATIENT"),
    (httpx.ConnectError("refused"), "REGISTRATION_UNREACHABLE"),
])
async def test_3_an_api_error_keeps_the_number_and_reports_the_real_reason(receptionist, caplog, failure, code):
    orch, published = receptionist
    async with Call(orch, Hospital(failures=[failure]), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        r3 = await call.say("हाँ सही है")

        st = call.st
        assert (st.spoken_phone, st.phone_verified, st.registration_name) == (NUMBER, True, "राहुल वर्मा")
        assert (st.registration_status, st.registration_error, st.identity_verified) == ("failed", code, False)
        assert registration_stage(st) == "REGISTRATION_FAILED"
        # The model is told the real reason, and that the name and number are kept.
        result = _tool_results(call.model)[-1]
        assert (result["code"], result["name_received"], result["phone_received"]) == (code, True, True)
        assert "do not ask for them again" in result["message"]
        assert "PHONE_REQUIRED" not in json.dumps(_tool_results(call.model))
        assert code in r3["reply_text"] and not _asks_for_number(r3["reply_text"])
        assert f"code={code}" in caplog.text and "event=registration_response" in caplog.text

        # The next turn tries again with the same number, without asking for it.
        r4 = await call.say("ठीक है, फिर से कोशिश कीजिए")
        assert not _asks_for_number(r4["reply_text"])
    assert [p["phone"] for p in call.hospital.registered] == [NUMBER, NUMBER]
    assert call.st.registration_status == "success" and call.st.identity_verified
    _assert_number_never_shown(call, published, caplog, NUMBER)


@pytest.mark.asyncio
async def test_3b_validation_errors_are_logged_by_field_never_by_value(receptionist, caplog):
    orch, _ = receptionist
    failure = (422, {"detail": [{"loc": ["body", "phone"], "msg": "String should match pattern", "type": "string_pattern_mismatch",
                                 "input": NUMBER}]})
    async with Call(orch, Hospital(failures=[failure]), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        await call.say("हाँ")
    line = next(line for line in caplog.text.splitlines() if "event=registration_response" in line)
    assert "status=422" in line and "code=VALIDATION_ERROR" in line and "detail=phone:string_pattern_mismatch" in line
    assert NUMBER not in caplog.text
    assert _tool_results(call.model)[-1]["detail"] == "phone:string_pattern_mismatch"


# -- 4. Name and number in one breath -------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("said", "yes", "name", "lang"), [
    (f"मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है और मेरा नंबर {SPOKEN[NUMBER]} है", "हाँ", "राहुल वर्मा", "hi"),
    (f"I'm a new patient, my name is Rahul Verma and my number is {SPOKEN[NUMBER]}", "yes", "Rahul Verma", "en"),
    (f"main naya patient hoon, mera naam Rahul Verma hai aur number {SPOKEN[NUMBER]} hai", "haan ji", "Rahul Verma",
     "hinglish"),
])
async def test_4_name_and_number_in_one_utterance_are_both_kept(receptionist, said, yes, name, lang):
    orch, _ = receptionist
    async with Call(orch, Hospital(), Model(name=name)) as call:
        r1 = await call.say(said, lang)
        assert r1["reply_text"] == _read_back(NUMBER, "hi" if lang == "hi" else "en")
        assert len(call.model.requests) == 0  # Vaani reads it back herself
        await call.say(yes, lang)
    assert call.hospital.registered == [{"full_name": name, "phone": NUMBER, "language": lang, "is_synthetic": True}]
    assert len(call.model.requests) == 2  # one forced registration, one reply: nothing asked again


# -- 5. Name first, number later --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_5_a_name_given_first_is_kept_while_the_number_is_collected(receptionist):
    orch, _ = receptionist
    # The caller says the name in Hindi script; the model writes it in Latin letters. Both are the same name.
    async with Call(orch, Hospital(), Model(name="Rahul Verma")) as call:
        r1 = await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        assert "नंबर" in r1["reply_text"]
        assert (await call.say("मेरा नंबर नौ आठ सात छह पाँच"))["reply_text"].startswith("अभी तक मुझे 5 अंक मिले हैं")
        assert (await call.say("चार तीन दो एक शून्य"))["reply_text"] == _read_back(NUMBER)
        await call.say("हाँ जी")
    assert call.hospital.registered == [{"full_name": "Rahul Verma", "phone": NUMBER, "language": "hi", "is_synthetic": True}]


@pytest.mark.asyncio
async def test_5b_a_registration_tried_before_the_number_keeps_the_name_and_asks_only_for_the_number(receptionist):
    orch, _ = receptionist
    async with Call(orch, Hospital(), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        # The model tries to register before it has a number (it does this on its own sometimes).
        res = await orch._execute_tool(
            "register_new_patient", {"full_name": "राहुल वर्मा", "phone": "[REDACTED_PHONE]"},
            api_client=call.api, token="t", bridge=None, st=call.st,
        )
        assert (res["code"], res["name_received"], res["phone_received"]) == ("PHONE_REQUIRED", True, False)
        assert "do not ask for it again" in res["message"]
        assert call.st.registration_name == "राहुल वर्मा" and call.hospital.registered == []

        # Later the model passes no usable name (it lost it): the name the caller gave is still used.
        call.model.name = ""
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        await call.say("हाँ")
    assert call.hospital.registered == [{"full_name": "राहुल वर्मा", "phone": NUMBER, "language": "hi", "is_synthetic": True}]


@pytest.mark.asyncio
async def test_5c_a_missing_name_is_asked_for_alone_and_the_number_is_kept(receptionist):
    orch, _ = receptionist
    async with Call(orch, Hospital(), Model(name="")) as call:
        await call.say(f"मैं नया मरीज़ हूँ, मेरा नंबर {SPOKEN[NUMBER]} है")
        await call.say("हाँ")  # confirmed; the model has no name to register with
        result = _tool_results(call.model)[-1]
        assert (result["code"], result["phone_received"]) == ("NAME_REQUIRED", True)
        assert "never ask for it again" in result["message"]
        assert (call.st.spoken_phone, call.st.phone_verified) == (NUMBER, True)

        call.model.name = "राहुल वर्मा"
        await call.say("मेरा नाम राहुल वर्मा है")
    assert [(p["full_name"], p["phone"]) for p in call.hospital.registered] == [("राहुल वर्मा", NUMBER)]


# -- 6. "हाँ" is never read as a new number ---------------------------------------------------------------------


@pytest.mark.parametrize("said", ["हाँ जी, एक दम सही", "yes that's the one", "हाँ हाँ", "हाँ, दो बार बता चुका हूँ", "हाँ"])
def test_6_a_yes_is_never_searched_for_a_new_number(said: str):
    cap = PhoneCapture(pending_confirm=NUMBER, status="pending_confirm")
    out = capture_phone(cap, said, asked_for_number=True)
    assert (out.kind, out.digits) == ("confirmed", NUMBER)
    assert not cap.buffer and not cap.collecting


@pytest.mark.asyncio
async def test_6b_on_the_yes_turn_nothing_is_extracted(receptionist, caplog):
    orch, _ = receptionist
    async with Call(orch, Hospital(), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        caplog.clear()
        await call.say("हाँ")
    assert "event=phone_extracted" not in caplog.text
    assert "event=phone_confirmation" in caplog.text and "answer=yes" in caplog.text
    assert call.hospital.registered[0]["phone"] == NUMBER


def test_6c_the_same_number_said_again_with_the_yes_confirms_it():
    cap = PhoneCapture(pending_confirm=NUMBER, status="pending_confirm")
    out = capture_phone(cap, f"हाँ ये सही है और मेरे को register कर {NUMBER} please")
    assert (out.kind, out.digits) == ("confirmed", NUMBER)


@pytest.mark.parametrize("said", ["क्या?", "sorry?", "हाँ, लेकिन आखिरी अंक पाँच है", "नहीं नहीं, सही है"])
def test_6d_an_unclear_answer_reads_the_number_again_and_keeps_it(said: str):
    cap = PhoneCapture(pending_confirm=NUMBER, status="pending_confirm")
    out = capture_phone(cap, said)
    assert (out.kind, out.digits, out.reason) == ("confirm", NUMBER, "repeat")
    assert cap.pending_confirm == NUMBER
    assert phone_prompt(out, "hi").endswith("कृपया हाँ या नहीं बताइए।")
    # Not forever: after two more tries, an answer that is still not a yes or no lets the number go (unused).
    capture_phone(cap, said)
    assert capture_phone(cap, said).kind == "unconfirmed" and cap.pending_confirm is None


# -- 7. "No" replaces the number only once a new one is confirmed --------------------------------------------------


@pytest.mark.parametrize("said", ["नहीं", "नहीं, गलत है", "जी नहीं", "no", "nahi", "ये मेरा नंबर नहीं है"])
def test_7_every_no_rejects_the_read_back(said: str):
    cap = PhoneCapture(pending_confirm=NUMBER, status="pending_confirm")
    out = capture_phone(cap, said)
    assert out.kind == "rejected" and cap.pending_confirm is None and cap.collecting


@pytest.mark.asyncio
async def test_7_a_rejected_number_is_never_used_and_the_new_one_is(receptionist, caplog):
    orch, published = receptionist
    async with Call(orch, Hospital(), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        r = await call.say("नहीं")
        assert "फिर से" in r["reply_text"]
        assert call.st.spoken_phone is None and registration_stage(call.st) == "COLLECTING_PHONE"
        assert "event=phone_rejected" in caplog.text

        assert (await call.say(SPOKEN[OTHER]))["reply_text"] == _read_back(OTHER)
        assert call.st.spoken_phone is None  # not until the caller confirms it
        await call.say("हाँ")
    assert [p["phone"] for p in call.hospital.registered] == [OTHER]
    _assert_number_never_shown(call, published, caplog, NUMBER, OTHER)


@pytest.mark.asyncio
async def test_7b_a_confirmed_number_stays_until_a_new_one_is_confirmed(receptionist):
    orch, _ = receptionist
    async with Call(orch, Hospital(failures=[(500, {"detail": "down"})]), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        await call.say("हाँ")  # registration fails; NUMBER is kept
        assert call.st.spoken_phone == NUMBER

        await call.say(f"दूसरा नंबर लीजिए {SPOKEN[OTHER]}")  # read back
        await call.say("नहीं")
        assert call.st.spoken_phone == NUMBER  # the rejected one never replaced it

        await call.say(f"मेरा नंबर {SPOKEN[OTHER]} है")
        assert call.st.spoken_phone == NUMBER
        await call.say("हाँ सही है")
    assert [p["phone"] for p in call.hospital.registered] == [NUMBER, OTHER]
    assert call.st.spoken_phone == OTHER and call.st.registration_status == "success"


# -- 8. The payload is what the API expects -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_8_the_payload_field_names_and_types_match_the_backend_schema(receptionist):
    orch, _ = receptionist
    async with Call(orch, Hospital(), Model()) as call:
        await call.say("मैं नया मरीज़ हूँ, मेरा नाम राहुल वर्मा है")
        await call.say(f"मेरा नंबर {SPOKEN[NUMBER]} है")
        await call.say("हाँ")
    (payload,) = call.hospital.registered
    assert set(payload) == set(RegisterPatientIn.model_fields)
    parsed = RegisterPatientIn.model_validate(payload)
    assert parsed.model_dump() == payload  # nothing coerced: every value already has the API's type
    assert isinstance(payload["phone"], str) and isinstance(payload["is_synthetic"], bool)


# -- Names in Hindi script --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("said", "name", "ok"), [
    ("मेरा नाम राहुल वर्मा है", "राहुल वर्मा", True),
    ("मेरा नाम राहुल वर्मा है", "Rahul Verma", True),
    ("my name is Rahul Verma", "राहुल वर्मा", True),
    ("मेरा नाम hello hello hello है", "Hello", True),
    ("मेरा नाम hello hello hello है", "हेलो", True),
    ("मेरा नाम प्रिया शर्मा है", "Priya Sharma", True),
    ("मेरा नाम राहुल वर्मा है", "Amit Kumar", False),
    ("मेरा नाम राहुल वर्मा है", "अमित कुमार", False),
    ("हाँ", "", False),
])
def test_a_name_is_accepted_in_either_script_only_if_the_caller_said_it(said, name, ok):
    st = ConversationState(session_id="s", messages=[{"role": "user", "content": said}])
    assert caller_said_name(st, name) is ok


@pytest.mark.parametrize(("spoken", "registered", "ok"), [
    ("राहुल वर्मा", "राहुल वर्मा", True),
    ("Rahul Verma", "राहुल वर्मा", True),
    ("राहुल", "Rahul Verma", True),
    ("Amit Kumar", "राहुल वर्मा", False),
])
def test_a_returning_caller_registered_in_hindi_script_can_be_matched(spoken, registered, ok):
    assert VoiceReceptionistOrchestrator._names_match(spoken, registered) is ok


# -- The failed call, replayed ----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_failed_call_now_registers_the_caller_on_their_first_yes(receptionist, caplog):
    """The call from the bug report, turn by turn (with a test number): it used to fail with PHONE_REQUIRED."""
    orch, published = receptionist
    async with Call(orch, Hospital(), Model(name="hello hello hello")) as call:
        await call.say("अः मेरे को एक appointment book कर देना अः अः optician के साथ में मतलब मेरे को अपनी आंखें दिखानी है।")
        r2 = await call.say(f"अः मैं एक नया मरीज़ हूँ मेरा नाम hello hello hello है और अः मेरा number है {SPOKEN[NUMBER]}")
        assert r2["reply_text"] == _read_back(NUMBER)
        r3 = await call.say("हाँ बिलकुल सही है मेरा ये number")
        assert "रजिस्ट्रेशन हो गया" in r3["reply_text"]
    assert call.hospital.registered == [
        {"full_name": "hello hello hello", "phone": NUMBER, "language": "hi", "is_synthetic": True}
    ]
    assert not any(r.get("code") in ("PHONE_REQUIRED", "NAME_REQUIRED") for r in _tool_results(call.model))
    _assert_number_never_shown(call, published, caplog, NUMBER)


@pytest.mark.asyncio
async def test_a_number_heard_once_is_read_back_before_it_makes_a_new_record(receptionist):
    """Said in one go before the caller says they are new (used at once to look them up): read back first."""
    orch, _ = receptionist
    async with Call(orch, Hospital(), Model(name="Rahul Verma")) as call:
        await call.say(f"my number is {SPOKEN[NUMBER]}", "en")
        assert call.st.spoken_phone == NUMBER and not call.st.phone_verified
        r = await call.say("I'm a new patient, my name is Rahul Verma", "en")
        assert r["reply_text"] == _read_back(NUMBER, "en") and call.hospital.registered == []
        await call.say("yes", "en")
    assert [p["phone"] for p in call.hospital.registered] == [NUMBER]
