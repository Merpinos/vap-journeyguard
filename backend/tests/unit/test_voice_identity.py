"""Caller identity guards for the voice receptionist (no network or database needed)."""

import asyncio

import pytest

from app.voice_agent.orchestrator import (
    IDENTITY_REQUIRED_TOOLS,
    VoiceReceptionistOrchestrator,
    extract_spoken_phone,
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
