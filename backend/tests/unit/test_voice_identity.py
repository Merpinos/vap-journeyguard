"""Caller identity guards for the voice receptionist (no network or database needed)."""

import asyncio

import httpx
import pytest

from app.voice_agent.orchestrator import (
    IDENTITY_REQUIRED_TOOLS,
    ConversationState,
    VoiceReceptionistOrchestrator,
    extract_spoken_phone,
    gives_name,
    identify_on_this_turn,
    known_number_source,
    take_typed_number,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("my number is 9876543210", "9876543210"),
        ("phone 98765 43210 please", "9876543210"),
        ("call me on +91 98765-43210", "9876543210"),
        ("it's 09876543210", "9876543210"),
        ("slot SLOT-200-A at 10:30", None),
        ("my number is 12345", None),
    ],
)
def test_extract_spoken_phone(text: str, expected: str | None) -> None:
    assert extract_spoken_phone(text) == expected


def test_new_session_without_patient_is_unverified() -> None:
    orch = VoiceReceptionistOrchestrator()
    st = orch.get_or_create_state("sess-anon")
    assert st.patient_id is None
    assert st.identity_verified is False


def test_console_selected_patient_is_verified_and_switchable() -> None:
    orch = VoiceReceptionistOrchestrator()
    st = orch.get_or_create_state("sess-known", patient_id="PAT-1002")
    assert (st.patient_id, st.identity_verified) == ("PAT-1002", True)
    st = orch.get_or_create_state("sess-known", patient_id="PAT-1003")
    assert st.patient_id == "PAT-1003"
    assert st.journey_id is None


@pytest.mark.parametrize("tool", sorted(IDENTITY_REQUIRED_TOOLS))
def test_journey_tools_refuse_unverified_caller(tool: str) -> None:
    orch = VoiceReceptionistOrchestrator()
    st = orch.get_or_create_state("sess-gate")
    # api_client/bridge are never touched when the gate refuses.
    res = asyncio.run(
        orch._execute_tool(tool, {"patient_id": "PAT-1001"}, api_client=None, token="", bridge=None, st=st)  # type: ignore[arg-type]
    )
    assert res["code"] == "IDENTITY_NOT_VERIFIED"


def test_verification_locks_after_max_attempts() -> None:
    orch = VoiceReceptionistOrchestrator()
    st = orch.get_or_create_state("sess-lock")
    st.verify_attempts = 3
    res = asyncio.run(orch._verify_caller(None, {"phone": "9876543210", "full_name": "Priya Nair"}, st))  # type: ignore[arg-type]
    assert res["code"] == "TOO_MANY_ATTEMPTS"
    assert st.identity_verified is False


@pytest.mark.parametrize(
    ("spoken", "registered", "ok"),
    [
        ("Priya Nair", "Priya Nair", True),
        ("priya", "Priya Nair", True),
        ("Priyaa Nair", "Priya Nair", True),
        ("Rohan Kulkarni", "Priya Nair", False),
        ("", "Priya Nair", False),
    ],
)
def test_name_matching(spoken: str, registered: str, ok: bool) -> None:
    assert VoiceReceptionistOrchestrator._names_match(spoken, registered) is ok


@pytest.mark.parametrize(
    ("utterance", "emergency"),
    [
        ("I'm bleeding heavily and it won't stop.", True),
        ("My face is drooping on one side and my speech is slurred.", True),
        ("I took too many sleeping pills and feel very dizzy.", True),
        ("My father just collapsed and is not responding!", True),
        ("my son is having a fit and shaking", True),
        ("I think my throat is closing after eating peanuts", True),
        ("Mujhe saanp ne kaat liya", True),
        ("I have fits of laughter watching TV", False),
        ("I have a mild headache", False),
        ("My knee hurts when I climb stairs", False),
        ("Do I need to fast before a lipid profile test?", False),
    ],
)
def test_red_flag_coverage(utterance: str, emergency: bool) -> None:
    from app.voice_agent.safety import ClinicalSafetyCircuitBreaker

    assert ClinicalSafetyCircuitBreaker().evaluate(utterance).must_escalate is emergency


def test_names_must_come_from_the_caller() -> None:
    from app.voice_agent.orchestrator import ConversationState, caller_said_name, is_valid_mobile

    st = ConversationState(session_id="s")
    st.messages.append({"role": "user", "content": "Hi, I'm new, my name is Leela Menon."})
    assert caller_said_name(st, "Leela Menon")
    assert not caller_said_name(st, "Demo Patient")
    assert not caller_said_name(st, "")
    assert is_valid_mobile("9123400333")
    assert not is_valid_mobile("0000000000")
    assert not is_valid_mobile("9999999999")
    assert not is_valid_mobile("12345")


def test_emergency_holder_journey_does_not_verify_the_caller() -> None:
    import asyncio

    orch = VoiceReceptionistOrchestrator()
    st = orch.get_or_create_state("sess-em")

    class _Resp:
        status_code = 201

        @staticmethod
        def json() -> dict:
            return {"patient_id": "PAT-ANON", "journey_id": "J-1", "journey_code": "JRN-1"}

    class _Client:
        async def post(self, *a, **k):
            return _Resp()

    async def _no_journey(*a, **k):
        return (None, "NEW")

    orch._ensure_journey = _no_journey  # type: ignore[method-assign]
    jid = asyncio.run(VoiceReceptionistOrchestrator._ensure_escalation_journey(orch, _Client(), {}, st))
    assert jid == "J-1"
    assert st.identity_verified is False and st.patient_id is None


def test_a_number_typed_on_the_call_page_is_the_number_the_caller_gave() -> None:
    orch = VoiceReceptionistOrchestrator()
    st = ConversationState(session_id="web-1", channel="web")
    take_typed_number(st, "+919812345678")
    assert (st.callback_phone, st.spoken_phone, known_number_source(st)) == ("+919812345678", "9812345678", "typed")
    prompt = orch._build_system_prompt(st)
    assert "never ask for their phone number" in prompt and "typed it on the call page" in prompt
    assert "9812345678" not in prompt  # the model never sees the digits

    # A number the caller said on the call stays the one that identifies them.
    said = ConversationState(session_id="web-2", channel="web", spoken_phone="9123456780")
    take_typed_number(said, "+919812345678")
    assert said.spoken_phone == "9123456780" and known_number_source(said) == "spoken"
    assert "registered phone number and full name" in orch._build_system_prompt(said)

    # A number from abroad is only where the desk calls back.
    abroad = ConversationState(session_id="web-3", channel="web")
    take_typed_number(abroad, "+447700900123")
    assert abroad.spoken_phone is None and known_number_source(abroad) is None

    # Caller ID on the phone line is used the same way.
    phone = ConversationState(
        session_id="phone-1", channel="phone", spoken_phone="9812345678", callback_phone="+919812345678"
    )
    assert known_number_source(phone) == "caller_id"
    assert "the number they are calling from" in orch._build_system_prompt(phone)


@pytest.mark.parametrize(
    ("said", "last_reply", "expected"),
    [
        ("Ujjwal", "Sure. May I have your full name?", True),
        ("Ujjwal Kumar", "What is your name, please?", True),
        ("my name is Ujjwal", "How can I help you today?", True),
        ("Hi, this is Ujjwal speaking", "", True),
        ("mera naam Ujjwal hai", "", True),
        ("yes", "May I have your full name?", False),
        ("What are your OPD timings?", "May I have your full name?", False),
        ("Ujjwal", "How can I help you today?", False),
        ("98123 45678", "May I have your full name?", False),
        ("I want to book a cardiology appointment tomorrow", "May I have your full name?", False),
    ],
)
def test_gives_name(said: str, last_reply: str, expected: bool) -> None:
    assert gives_name(said, last_reply) is expected


def test_a_caller_whose_number_we_have_is_identified_once_they_give_their_name() -> None:
    asked = "Sure. May I have your full name?"
    st = ConversationState(session_id="web-4", channel="web")
    take_typed_number(st, "+919812345678")
    st.messages = [
        {"role": "user", "content": "Can you check my appointment?"},
        {"role": "assistant", "content": asked},
        {"role": "user", "content": "Ujjwal"},
    ]
    assert identify_on_this_turn(st, "Ujjwal", asked) == "verify_caller"
    assert identify_on_this_turn(st, "What are your timings?", asked) is None

    # They said earlier in the call that they are new: register them instead.
    new = ConversationState(session_id="web-5", channel="web", messages=[{"role": "user", "content": "I'm new here"}])
    take_typed_number(new, "+919812345678")
    assert identify_on_this_turn(new, "Ujjwal", asked) == "register_new_patient"

    # Not without a known number, not once verified, not after the last allowed attempt.
    assert identify_on_this_turn(ConversationState(session_id="console-1"), "Ujjwal", asked) is None
    st.verify_attempts = 3
    assert identify_on_this_turn(st, "Ujjwal", asked) is None
    st.verify_attempts, st.identity_verified = 0, True
    assert identify_on_this_turn(st, "Ujjwal", asked) is None


def test_verification_looks_the_caller_up_by_the_typed_number() -> None:
    lookups: list[dict] = []

    def hospital(request: httpx.Request) -> httpx.Response:
        lookups.append(dict(request.url.params))
        return httpx.Response(200, json={"items": [{
            "patient_id": "PAT-9", "full_name": "Ujjwal Kumar", "journey_id": "j-9", "journey_code": "JRN-9",
            "state": "REGISTERED",
        }]})

    st = ConversationState(session_id="web-6", channel="web", messages=[{"role": "user", "content": "Ujjwal"}])
    take_typed_number(st, "+919812345678")

    async def verify() -> dict:
        async with httpx.AsyncClient(transport=httpx.MockTransport(hospital), base_url="http://jg") as api:
            return await VoiceReceptionistOrchestrator()._verify_caller(
                api, {"full_name": "Ujjwal", "phone": "[REDACTED_PHONE]"}, st
            )

    res = asyncio.run(verify())
    assert res["verified"] is True and (st.patient_id, st.identity_verified) == ("PAT-9", True)
    assert lookups == [{"phone": "9812345678", "limit": "5"}]
