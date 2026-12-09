"""Intake grounding, cross-call memory and handoff detection in the voice receptionist."""

import json

import httpx

from app.voice_agent.live_calls import LiveCallBoard
from app.voice_agent.orchestrator import (
    _DISTRESS_RE,
    _HUMAN_REQUEST_RE,
    ConversationState,
    VoiceReceptionistOrchestrator,
    caller_said_value,
    describe_pending,
    tools_for_caller,
)


def test_intake_answers_must_be_grounded_in_what_the_caller_said():
    said = "It's a routine check-up for blood pressure. I'm allergic to penicillin and I take thyroid tablets."
    assert caller_said_value(said, "penicillin")
    assert caller_said_value(said, "thyroid tablets daily")
    assert caller_said_value(said, "routine check-up for high blood pressure")
    assert not caller_said_value(said, "sulfa drugs")
    assert not caller_said_value(said, "none")  # never said "no"/"none"
    assert caller_said_value("No, nothing like that.", "none")
    assert caller_said_value("I'll pay cash myself", "self-pay")
    assert not caller_said_value(said, "")


def test_describe_pending_reads_naturally():
    assert describe_pending({"intent": "booking", "department": "Cardiology", "preferred_time": "Friday morning"}) == (
        "booking a Cardiology appointment for Friday morning"
    )
    assert describe_pending({"intent": "booking", "department": "Orthopedics"}) == "booking an Orthopedics appointment"
    assert describe_pending({"intent": "reschedule", "preferred_time": "tomorrow"}) == "moving their appointment for tomorrow"
    assert describe_pending(None) == ""


def test_explicit_requests_for_a_person():
    for text in (
        "Can I talk to a real person please?",
        "Please transfer me to the front desk",
        "I want to speak with someone at reception",
        "human please",
        "I don't want a bot, connect me to staff",
        "Kisi insaan se baat karni hai",
    ):
        assert _HUMAN_REQUEST_RE.search(text), text
    for text in ("Book me with Dr. Patel tomorrow", "Is my person-to-person report ready", "My mother is a staff nurse"):
        assert not _HUMAN_REQUEST_RE.search(text), text


def test_distress_signals():
    for text in ("This is useless", "I'm so confused", "You don't understand me", "kuch samajh nahi aa raha"):
        assert _DISTRESS_RE.search(text), text
    assert not _DISTRESS_RE.search("I understand, thank you")


def test_handoff_tool_is_offered_before_identification():
    names = {t["function"]["name"] for t in tools_for_caller(False)}
    assert "transfer_to_staff" in names and "record_intake" not in names
    verified = {t["function"]["name"] for t in tools_for_caller(True)}
    assert {"transfer_to_staff", "record_intake"} <= verified


def test_pending_request_tracks_department_and_time():
    o = VoiceReceptionistOrchestrator()
    st = ConversationState(session_id="s1", patient_id="P1", identity_verified=True, journey_id="J1")
    o._track_pending(st, "I need to see a cardiologist", [])
    assert st.pending_request == {"intent": "booking", "department": "Cardiology"} and st.pending_dirty
    st.pending_dirty = False
    o._track_pending(st, "Thursday", [{"name": "list_available_slots", "args": {"preferred_time": "Thursday morning"}, "result": {}}])
    assert st.pending_request["preferred_time"] == "Thursday morning" and st.pending_dirty
    # Asking about an existing appointment is not a new request.
    st2 = ConversationState(session_id="s2", patient_id="P2", identity_verified=True)
    o._track_pending(st2, "When is my cardiology appointment?", [])
    assert st2.pending_request is None


def test_live_call_shows_handoff_and_intake():
    board = LiveCallBoard()
    call = board.record_turn(
        payload={
            "session_id": "c1",
            "transcript": "I'm allergic to penicillin",
            "reply_text": "Noted.",
            "tool_calls": [
                {
                    "name": "record_intake",
                    "args": {"allergies": "penicillin", "insurance": "made up"},
                    "result": {"saved": True, "recorded": ["allergies"]},
                }
            ],
        },
        latencies={},
    )
    assert call["extracted"]["intake"] == {"allergies": "penicillin"}
    assert call["intent"] == "Pre-visit intake"
    call = board.record_turn(
        payload={
            "session_id": "c1",
            "transcript": "Can I talk to a person?",
            "reply_text": "Connecting you now.",
            "tool_calls": [
                {
                    "name": "transfer_to_staff",
                    "args": {"reason": "CALLER_REQUEST", "summary": "Wants to discuss billing"},
                    "result": {"handoff_id": "t-1", "status": "QUEUED_FOR_FRONT_DESK"},
                }
            ],
        },
        latencies={},
    )
    assert call["handoff"]["reason"] == "Caller asked for a person"
    assert call["intent"] == "Staff handoff"
    assert call["escalation"] is None  # a handoff is not an emergency
    assert any(n["channel"] == "Queue" for n in call["notifications"])
    assert call["turns"][-1]["tools"] == [{"name": "transfer_to_staff", "outcome": "QUEUED"}]



async def test_handoff_wording_follows_the_call_channel():
    """Console callers hear "stay on the line"; web callers are asked to type a number unless they gave one."""
    sent: list[dict] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(201, json={"handoff_id": "h-1", "status": "QUEUED_FOR_FRONT_DESK"})

    async def handoff(**kw) -> str:
        st = ConversationState(session_id="c1", escalation_journey_id="J-1", **kw)
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="http://jg") as api:
            res = await VoiceReceptionistOrchestrator()._execute_tool(
                "transfer_to_staff", {"summary": "Billing question"}, api_client=api, token="t", bridge=None, st=st
            )
        assert res["handoff_id"] == "h-1" and st.handoff_id == "h-1"
        return res["say"]

    assert "stay on the line" in await handoff()
    web = await handoff(channel="web")
    assert "type their mobile number" in web and "stay on the line" not in web
    known = await handoff(channel="web", callback_phone="+919812345678")
    assert "call them back shortly on the number they gave" in known
    assert sent[0]["callback_phone"] is None and sent[-1]["callback_phone"] == "+919812345678"
