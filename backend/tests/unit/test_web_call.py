"""Web call page: who a web caller can be, what they see, and the limits on a shared link. The receptionist is
faked (no network); the page, session endpoint and voice WebSocket are the real ones."""

import pytest
from starlette.testclient import TestClient

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, decode_token
from app.journeyguard.routes import voice, web_call
from app.journeyguard.routes.voice import _caller_patient_id, _caller_session
from app.journeyguard.routes.web_call import caller_view
from app.voice_agent.live_calls import live_calls

SESSION = "/api/jg/v1/call/session"
SOCKET = "/api/jg/v1/voice/ws"


@pytest.fixture
def web_app(monkeypatch):
    from app.main import create_app

    monkeypatch.setattr(settings, "WEB_CALL_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_CALL_KEY", "k-test")
    monkeypatch.setattr(settings, "WEB_CALL_MAX_CONCURRENT", 4)
    monkeypatch.setattr(settings, "WEB_CALL_SESSIONS_PER_HOUR", 20)
    web_call._SESSIONS_BY_NETWORK.clear()
    orch = voice.get_orchestrator()
    seen: dict = {"turns": [], "callbacks": []}

    async def fake_greeting(**kwargs):
        return {"text": "Namaste! I am Vaani.", "audio_wav_b64": "UklGRg=="}

    async def fake_warm_up():
        return None

    async def fake_turn(**kwargs):
        seen["turns"].append(kwargs)
        tid = kwargs["turn_id"]
        yield {"type": "stt.final", "turn_id": tid, "session_id": kwargs["session_id"], "transcript": "I need a person"}
        yield {
            "type": "reply.text", "turn_id": tid, "session_id": kwargs["session_id"],
            "reply_text": "The front desk will call you back.", "patient_id": "PAT-1001", "journey_id": "j-1",
            "tool_calls": [{"name": "transfer_to_staff", "args": {"summary": "x"}, "result": {"handoff_id": "h-1"}}],
            "grounded_sources": [{"doc_id": "kb-1"}], "identity_verified": False, "safety_trigger": None,
        }
        yield {"type": "tts.chunk", "turn_id": tid, "seq": 0, "total_chunks": 1, "text": "The front desk",
               "audio_wav_b64": "AAAA", "tts_ms": 12.5}
        yield {"type": "turn.complete", "turn_id": tid, "latencies_ms": {"total_ms": 900.0}}

    async def fake_add_callback_phone(**kwargs):
        seen["callbacks"].append(kwargs)
        return {"saved": True, "handoff_updated": True}

    monkeypatch.setattr(orch, "get_greeting", fake_greeting)
    monkeypatch.setattr(orch, "stream_turn_events", fake_turn)
    monkeypatch.setattr(orch, "add_callback_phone", fake_add_callback_phone)
    monkeypatch.setattr(orch.speech, "warm_up", fake_warm_up)
    yield TestClient(create_app()), seen
    web_call._SESSIONS_BY_NETWORK.clear()


def _new_call(client) -> dict:
    r = client.post(SESSION, json={"key": "k-test", "language": "en"})
    assert r.status_code == 200, r.text
    return r.json()


def _until(ws, kind: str, state: str | None = None) -> list[dict]:
    frames = []
    for _ in range(20):
        frame = ws.receive_json()
        frames.append(frame)
        if frame["type"] == kind and (state is None or frame.get("state") == state):
            return frames
    raise AssertionError(f"no {kind} in {frames}")


def test_the_page_is_served_with_strict_headers(web_app):
    client, _ = web_app
    page = client.get("/call")
    assert page.status_code == 200 and "Call the front desk" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["referrer-policy"] == "no-referrer"
    assert client.get("/call/call.js").status_code == 200
    assert client.get("/call/index.py").status_code == 404


def test_a_call_session_needs_the_link_key_and_its_token_opens_no_rest_route(web_app, monkeypatch):
    client, _ = web_app
    assert client.post(SESSION, json={"key": "nope"}).status_code == 403
    call = _new_call(client)
    actor = decode_token(call["token"])
    assert actor.role == "web_caller" and actor.sub == "web-call:" + call["session_id"]
    assert call["session_id"].startswith("web-")
    for path in ("/api/jg/v1/handoffs", "/api/jg/v1/voice/calls", f"/api/jg/v1/voice/calls/{call['session_id']}"):
        r = client.get(path, headers={"Authorization": f"Bearer {call['token']}"})
        assert r.status_code == 403, path

    # Without a key only this machine may call: a tunnel (forwarded request) is refused.
    monkeypatch.setattr(settings, "WEB_CALL_KEY", "")
    r = client.post(SESSION, json={}, headers={"X-Forwarded-For": "203.0.113.9"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "CALL_LINK_NEEDS_KEY"
    local = TestClient(client.app, base_url="http://localhost:8000", client=("127.0.0.1", 50000))
    assert local.post(SESSION, json={}).status_code == 200
    assert local.post(SESSION, json={}, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 403
    monkeypatch.setattr(settings, "WEB_CALL_KEY", "k-test")
    assert local.post(SESSION, json={}).status_code == 200  # this machine itself never needs the key

    monkeypatch.setattr(settings, "WEB_CALL_ENABLED", False)
    assert client.post(SESSION, json={"key": "k-test"}).status_code == 404
    assert client.get("/call").status_code == 404


def test_call_sessions_are_rate_limited_per_network(web_app, monkeypatch):
    client, _ = web_app
    monkeypatch.setattr(settings, "WEB_CALL_SESSIONS_PER_HOUR", 2)
    # The tunnel (ngrok) runs on this machine and passes the caller's address on in X-Forwarded-For.
    tunnel = TestClient(client.app, base_url="https://calls.example", client=("127.0.0.1", 50000))
    first = [tunnel.post(SESSION, json={"key": "k-test"}, headers={"X-Forwarded-For": "198.51.100.7"}) for _ in range(3)]
    assert [r.status_code for r in first] == [200, 200, 429]
    # The caller's own X-Forwarded-For entries come first; the tunnel adds the address it saw last.
    faked = tunnel.post(SESSION, json={"key": "k-test"}, headers={"X-Forwarded-For": "10.9.9.9, 198.51.100.7"})
    assert faked.status_code == 429
    other = tunnel.post(SESSION, json={"key": "k-test"}, headers={"X-Forwarded-For": "198.51.100.8"})
    assert other.status_code == 200  # a different network still gets through
    # A forwarded address is only believed from a local proxy, so a remote client cannot dodge the limit with it.
    spoofed = [client.post(SESSION, json={"key": "k-test"}, headers={"X-Forwarded-For": f"10.0.0.{i}"}) for i in range(3)]
    assert [r.status_code for r in spoofed] == [200, 200, 429]



def test_dev_tokens_are_never_issued_through_the_tunnel(web_app, monkeypatch):
    """Sharing the public call link must not let anyone mint a staff or admin token."""
    client, _ = web_app
    monkeypatch.setattr(settings, "JG_ENV", "demo")
    url = "/api/jg/v1/auth/dev-token"
    local = TestClient(client.app, base_url="http://localhost:8000", client=("127.0.0.1", 50000))
    assert local.post(url, json={"role": "admin"}).status_code == 200
    tunnel = TestClient(client.app, base_url="https://calls.example", client=("127.0.0.1", 50000))
    assert tunnel.post(url, json={"role": "admin"}, headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 403
    assert tunnel.post(url, json={"role": "admin"}).status_code == 403
    assert local.post(url, json={"role": "admin"}, headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 403
    assert client.post(url, json={"role": "admin"}).status_code == 403  # another machine on the network


def test_a_hosted_console_needs_its_access_code_and_never_gets_admin(web_app, monkeypatch):
    """Visitors open the hosted console from its private link; the address alone hands out nothing."""
    client, _ = web_app
    monkeypatch.setattr(settings, "JG_ENV", "demo")
    url = "/api/jg/v1/auth/dev-token"
    hosted = TestClient(client.app, base_url="https://vaani.example", client=("127.0.0.1", 50000))
    via_proxy = {"X-Forwarded-For": "198.51.100.7"}
    monkeypatch.setattr(settings, "CONSOLE_ACCESS_CODE", "")
    assert hosted.post(url, json={"role": "staff"}, headers={**via_proxy, "X-Console-Access": ""}).status_code == 403

    monkeypatch.setattr(settings, "CONSOLE_ACCESS_CODE", "c-test")
    assert hosted.post(url, json={"role": "staff"}, headers=via_proxy).status_code == 403
    assert hosted.post(url, json={"role": "staff"}, headers={**via_proxy, "X-Console-Access": "wrong"}).status_code == 403
    ok = hosted.post(url, json={"role": "staff"}, headers={**via_proxy, "X-Console-Access": "c-test"})
    assert ok.status_code == 200 and decode_token(ok.json()["token"]).role == "staff"
    for role in ("judge", "patient"):
        assert hosted.post(url, json={"role": role}, headers={**via_proxy, "X-Console-Access": "c-test"}).status_code == 200
    assert hosted.post(url, json={"role": "admin"}, headers={**via_proxy, "X-Console-Access": "c-test"}).status_code == 403

def test_only_front_desk_roles_pick_the_caller_or_session():
    staff = Actor(sub="s", role="staff")
    patient = Actor(sub="p", role="patient", patient_id="PAT-1", identity_verified=True)
    web = Actor(sub="web-call:web-abc", role="web_caller")
    assert _caller_patient_id("PAT-2", staff) == "PAT-2"
    assert _caller_patient_id("PAT-2", patient) == "PAT-1"  # a patient can only be themselves
    assert _caller_patient_id("PAT-2", Actor(sub="p", role="patient", patient_id="PAT-1")) is None  # not verified
    assert _caller_patient_id("PAT-2", web) is None
    assert _caller_session(staff, "ws-voice-1") == "ws-voice-1"
    assert _caller_session(web, "ws-voice-1") == "web-abc"
    assert _caller_session(patient, "ws-voice-1") == "pt-PAT-1-ws-voice-1"


def test_what_a_web_caller_receives_is_only_the_conversation():
    reply = caller_view({
        "type": "reply.text", "turn_id": "t1", "reply_text": "Hello", "patient_id": "PAT-1", "journey_id": "j",
        "tool_calls": [{"name": "verify_caller", "result": {"patient_id": "PAT-1", "phone": "9812345678"}}],
        "safety_trigger": {"category": "EMERGENCY", "must_escalate": True}, "grounded_sources": [{"doc_id": "kb"}],
    })
    assert reply == {
        "type": "reply.text", "turn_id": "t1", "reply_text": "Hello", "language_detected": None,
        "identity_verified": False, "handoff": False, "emergency": True,
    }
    assert caller_view({"type": "error", "message": "Traceback: db password wrong"})["message"].startswith("Sorry")
    assert caller_view({"type": "turn.complete", "turn_id": "t1", "latencies_ms": {"llm_ms": 1}}) == {
        "type": "turn.complete", "turn_id": "t1"}
    assert caller_view({"type": "tts.chunk", "turn_id": "t1", "seq": 0, "audio_wav_b64": "AA", "tts_ms": 3})[
        "audio_wav_b64"] == "AA"
    assert caller_view({"type": "voice.call", "call": {}}) is None


def test_a_web_call_is_held_to_its_own_session_and_sees_only_the_conversation(web_app):
    client, seen = web_app
    call = _new_call(client)
    with client.websocket_connect(SOCKET) as ws:
        ws.send_json({
            "token": call["token"], "patient_id": "PAT-1001", "journey_id": "someone-elses-journey",
            "session_id": "ws-voice-staff", "callback_phone": "98123 45678", "language_hint": "en",
        })
        opening = _until(ws, "state", "listening")
        assert opening[0] == {"type": "ready", "session_id": call["session_id"]}
        greeting = next(f for f in opening if f["type"] == "reply.text")
        assert greeting["reply_text"].startswith("Namaste") and "patient_id" not in greeting

        ws.send_json({"type": "text_utterance", "utterance": "I need a person", "patient_id": "PAT-1001",
                      "journey_id": "someone-elses-journey", "turn_id": "w1"})
        turn = _until(ws, "turn.complete")

    asked = seen["turns"][0]
    assert asked["session_id"] == call["session_id"]
    assert asked["patient_id"] is None and asked["journey_id"] is None
    assert asked["callback_phone"] == "+919812345678"
    reply = next(f for f in turn if f["type"] == "reply.text")
    assert reply["handoff"] is True and reply["emergency"] is False
    assert not {"tool_calls", "patient_id", "journey_id", "grounded_sources"} & set(reply)
    assert next(f for f in turn if f["type"] == "tts.chunk")["audio_wav_b64"] == "AAAA"
    assert "latencies_ms" not in next(f for f in turn if f["type"] == "turn.complete")


def test_a_caller_can_add_a_call_back_number_during_the_call(web_app):
    client, seen = web_app
    call = _new_call(client)
    with client.websocket_connect(SOCKET) as ws:
        ws.send_json({"token": call["token"], "greet": False})
        _until(ws, "state", "listening")
        ws.send_json({"type": "callback_phone", "phone": "12"})
        assert _until(ws, "callback.saved")[-1] == {"type": "callback.saved", "saved": False, "handoff_updated": False}
        ws.send_json({"type": "callback_phone", "phone": "098123 45678"})
        assert _until(ws, "callback.saved")[-1] == {"type": "callback.saved", "saved": True, "handoff_updated": True}
        ws.send_json({"type": "text_utterance", "utterance": "hello", "turn_id": "w2"})
        _until(ws, "turn.complete")
    assert seen["callbacks"] == [
        {"api_client": seen["callbacks"][0]["api_client"], "token": seen["callbacks"][0]["token"],
         "session_id": call["session_id"], "phone": "+919812345678"}
    ]
    assert seen["turns"][-1]["callback_phone"] == "+919812345678"  # later turns carry it too


def test_web_calls_are_capped_by_lines_in_use(web_app, monkeypatch):
    client, _ = web_app
    first, second = _new_call(client), _new_call(client)
    monkeypatch.setattr(settings, "WEB_CALL_MAX_CONCURRENT", 1)
    with client.websocket_connect(SOCKET) as ws1:
        ws1.send_json({"token": first["token"], "greet": False})
        _until(ws1, "state", "listening")
        assert client.post(SESSION, json={"key": "k-test"}).status_code == 503
        with client.websocket_connect(SOCKET) as ws2:
            ws2.send_json({"token": second["token"], "greet": False})
            rejected = ws2.receive_json()
            assert rejected["type"] == "call.rejected" and rejected["reason"] == "busy"
    assert web_call.lines.in_use() == 0


def test_long_utterances_are_refused_and_quiet_calls_end(web_app, monkeypatch):
    client, _ = web_app
    monkeypatch.setattr(voice, "MAX_CALLER_AUDIO_B64", 10)
    monkeypatch.setattr(voice, "WATCHDOG_TICK_S", 0.05)
    monkeypatch.setattr(settings, "WEB_CALL_IDLE_MINUTES", 0.004)  # about a quarter of a second
    call = _new_call(client)
    with client.websocket_connect(SOCKET) as ws:
        ws.send_json({"token": call["token"], "greet": False})
        _until(ws, "state", "listening")
        ws.send_json({"type": "audio_utterance", "audio_wav_b64": "A" * 11, "turn_id": "big"})
        assert _until(ws, "turn.ignored")[-1] == {"type": "turn.ignored", "turn_id": "big", "reason": "too_long"}
        assert _until(ws, "call.ended")[-1] == {"type": "call.ended", "reason": "idle"}
    assert web_call.lines.in_use() == 0


def test_hanging_up_ends_the_call_for_staff_at_once(web_app):
    client, _ = web_app
    call = _new_call(client)
    sid = call["session_id"]
    try:
        with client.websocket_connect(SOCKET) as ws:
            ws.send_json({"token": call["token"], "greet": False})
            _until(ws, "state", "listening")
            live_calls.record_turn(payload={"session_id": sid, "transcript": "hello", "reply_text": "Hi"}, latencies={})
            live_calls._calls[sid]["last_activity_at"] = "2026-01-01T00:00:00+00:00"  # quiet for a long time
            assert live_calls.view(live_calls._calls[sid])["status"] == "ACTIVE"  # but still on the line
            ws.send_json({"type": "hangup"})
        assert live_calls.view(live_calls._calls[sid])["status"] == "ENDED"
    finally:
        live_calls._calls.pop(sid, None)


def test_front_desk_can_end_a_live_call_and_the_caller_is_told(web_app, monkeypatch):
    from app.journeyguard.deps.auth import issue_token

    client, _ = web_app
    orch = voice.get_orchestrator()
    monkeypatch.setattr(type(orch.speech), "is_configured", property(lambda self: False))
    monkeypatch.setattr(voice, "FRONT_DESK_CLOSE_DELAY_S", 0.01)
    call = _new_call(client)
    sid = call["session_id"]
    staff = {"Authorization": f"Bearer {issue_token(sub='desk-1', role='staff', identity_verified=True)}"}
    try:
        with client.websocket_connect(SOCKET) as ws:
            ws.send_json({"token": call["token"], "greet": False})
            _until(ws, "state", "listening")
            live_calls.record_turn(payload={"session_id": sid, "transcript": "hello", "reply_text": "Hi"}, latencies={})
            r = client.post(f"/api/jg/v1/voice/calls/{sid}/control", json={"action": "end"}, headers=staff)
            assert r.status_code == 200 and r.json()["caller_told"] is True
            frames = _until(ws, "call.ended")
            told = [f for f in frames if f["type"] == "reply.text"][-1]
            assert "front desk has ended this call" in told["reply_text"]
            assert frames[-1]["reason"] == "front_desk" and frames[-1]["action"] == "end"
        card = live_calls.view(live_calls._calls[sid])
        assert card["status"] == "ENDED"
        assert card["staff_actions"][-1]["action"] == "end" and card["staff_actions"][-1]["by"] == "desk-1"
    finally:
        live_calls._calls.pop(sid, None)


def test_only_the_front_desk_can_control_calls_and_transfer_needs_a_held_call(web_app):
    from app.journeyguard.deps.auth import issue_token

    client, _ = web_app
    caller = {"Authorization": f"Bearer {issue_token(sub='p', role='patient', patient_id='PAT-1001')}"}
    staff = {"Authorization": f"Bearer {issue_token(sub='desk-1', role='staff', identity_verified=True)}"}
    assert client.post("/api/jg/v1/voice/calls/web-x/control", json={"action": "end"}, headers=caller).status_code == 403
    assert client.post("/api/jg/v1/voice/calls/web-x/control", json={"action": "hack"}, headers=staff).status_code == 422
    assert client.post("/api/jg/v1/voice/calls/web-unknown/control", json={"action": "transfer"}, headers=staff).status_code == 404
