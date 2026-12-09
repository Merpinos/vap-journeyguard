"""Phone line: mu-law codec, resampling, end-of-utterance detection, Twilio signatures, and a simulated Twilio
call through the webhook and media-stream WebSocket (receptionist faked, no network)."""

import base64
import math
from array import array

import pytest
from starlette.testclient import TestClient

from app.journeyguard.config import settings
from app.voice_agent.telephony import (
    PHONE_RATE,
    UtteranceDetector,
    pcm16_to_ulaw,
    pcm16_to_wav,
    phone_audio_to_wav,
    resample_pcm16,
    stream_token,
    stream_token_valid,
    twilio_signature,
    ulaw_to_pcm16,
    wav_to_pcm16,
    wav_to_phone_payload,
)


def _tone(ms: int, amp: int = 8000, rate: int = PHONE_RATE) -> bytes:
    n = rate * ms // 1000
    return array("h", (int(amp * math.sin(2 * math.pi * 440 * i / rate)) for i in range(n))).tobytes()


def _frames(pcm: bytes) -> list[bytes]:
    ulaw = pcm16_to_ulaw(pcm)
    return [ulaw[i : i + 160] for i in range(0, len(ulaw), 160)]


def test_mulaw_round_trip_keeps_the_signal():
    pcm = _tone(100)
    back = array("h")
    back.frombytes(ulaw_to_pcm16(pcm16_to_ulaw(pcm)))
    orig = array("h")
    orig.frombytes(pcm)
    assert len(back) == len(orig)
    assert max(abs(a - b) for a, b in zip(orig, back)) < 400  # mu-law quantisation error at this level
    assert pcm16_to_ulaw(array("h", [0]).tobytes()) == b"\xff"


def test_resample_and_wav_conversions():
    pcm24 = _tone(500, rate=24000)
    assert len(resample_pcm16(pcm24, 24000, 8000)) == len(pcm24) // 3
    wav = pcm16_to_wav(pcm24, 24000)
    pcm, rate = wav_to_pcm16(wav)
    assert rate == 24000 and pcm == pcm24
    assert len(base64.b64decode(wav_to_phone_payload(wav))) == 4000  # 0.5 s of 8 kHz mu-law
    _, rate16 = wav_to_pcm16(phone_audio_to_wav(pcm16_to_ulaw(_tone(200))))
    assert rate16 == 16000


def test_detector_returns_an_utterance_after_the_caller_stops():
    det = UtteranceDetector()
    out = [det.feed(f) for f in _frames(_tone(400, amp=40) + _tone(800) + _tone(1000, amp=40))]
    utterances = [u for u in out if u]
    assert len(utterances) == 1
    assert 800 * 8 <= len(utterances[0]) <= (800 + 700 + 200) * 8  # speech plus trailing silence, in bytes
    assert not det.speaking


def test_detector_ignores_noise_and_short_clicks():
    det = UtteranceDetector()
    assert not any(det.feed(f) for f in _frames(_tone(2000, amp=150)))  # line noise
    assert not any(det.feed(f) for f in _frames(_tone(100) + _tone(1000, amp=40)))  # 100 ms click


def test_twilio_signature_and_stream_token():
    params = {"CallSid": "CA1", "From": "+919812345678", "To": "+911234"}
    sig = twilio_signature("https://x.test/api/jg/v1/telephony/twilio/voice", params, "secret")
    assert sig == twilio_signature("https://x.test/api/jg/v1/telephony/twilio/voice", dict(reversed(params.items())), "secret")
    assert sig != twilio_signature("https://x.test/api/jg/v1/telephony/twilio/voice", {**params, "From": "+91999"}, "secret")
    tok = stream_token("CA1", "k", now=1000)
    assert stream_token_valid(tok, "CA1", "k", now=1050)
    assert not stream_token_valid(tok, "CA2", "k", now=1050)
    assert not stream_token_valid(tok, "CA1", "k", now=2000)
    assert not stream_token_valid("garbage", "CA1", "k")


@pytest.fixture
def phone_app(monkeypatch):
    from app.journeyguard.routes import telephony as tel
    from app.main import create_app

    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "tw-secret")
    monkeypatch.setattr(settings, "TELEPHONY_PUBLIC_BASE_URL", "https://phone.test")
    orch = tel.get_orchestrator()
    reply_wav = base64.b64encode(pcm16_to_wav(_tone(300, rate=24000), 24000)).decode()
    seen: dict = {}

    async def fake_greeting(**kwargs):
        return {"text": "Namaste", "audio_wav_b64": reply_wav}

    async def fake_turn(**kwargs):
        seen.update(kwargs)
        yield {"type": "reply.text", "reply_text": "Sure."}
        yield {"type": "tts.chunk", "seq": 0, "audio_wav_b64": reply_wav}

    monkeypatch.setattr(orch, "get_greeting", fake_greeting)
    monkeypatch.setattr(orch, "stream_turn_events", fake_turn)
    yield TestClient(create_app()), seen, orch


def test_webhook_checks_the_signature_and_returns_a_stream(phone_app):
    client, _, _ = phone_app
    form = {"CallSid": "CA77", "From": "+919812345678"}
    url = "https://phone.test/api/jg/v1/telephony/twilio/voice"
    bad = client.post("/api/jg/v1/telephony/twilio/voice", data=form, headers={"X-Twilio-Signature": "nope"})
    assert bad.status_code == 403
    ok = client.post(
        "/api/jg/v1/telephony/twilio/voice", data=form,
        headers={"X-Twilio-Signature": twilio_signature(url, form, "tw-secret")},
    )
    assert ok.status_code == 200 and 'url="wss://phone.test/api/jg/v1/telephony/twilio/stream"' in ok.text
    assert 'name="caller" value="9812345678"' in ok.text
    out = {"CallSid": "CA78", "From": "+17372212163", "To": "+919812345678", "Direction": "outbound-api"}
    ok2 = client.post(
        "/api/jg/v1/telephony/twilio/voice", data=out,
        headers={"X-Twilio-Signature": twilio_signature(url, out, "tw-secret")},
    )
    assert 'name="caller" value="9812345678"' in ok2.text


def test_phone_line_is_off_without_twilio_settings(monkeypatch):
    from app.main import create_app

    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "")
    r = TestClient(create_app()).post("/api/jg/v1/telephony/twilio/voice", data={"CallSid": "CA1"})
    assert r.status_code == 404


def test_simulated_call_greets_hears_the_caller_and_replies(phone_app):
    from app.journeyguard.routes.telephony import _stream_secret

    client, seen, orch = phone_app
    with client.websocket_connect("/api/jg/v1/telephony/twilio/stream") as ws:
        ws.send_json({"event": "connected"})
        ws.send_json({"event": "start", "streamSid": "MZ1", "start": {
            "callSid": "CA9", "customParameters": {"token": stream_token("CA9", _stream_secret()), "caller": "9812345678"},
        }})
        greet = ws.receive_json()
        assert greet["event"] == "media" and greet["streamSid"] == "MZ1"
        assert ws.receive_json()["event"] == "mark"
        ws.send_json({"event": "mark", "streamSid": "MZ1", "mark": {"name": "greeting"}})
        for f in _frames(_tone(300, amp=40) + _tone(800) + _tone(900, amp=40)):
            ws.send_json({"event": "media", "streamSid": "MZ1", "media": {"payload": base64.b64encode(f).decode()}})
        reply = ws.receive_json()
        assert reply["event"] == "media" and len(base64.b64decode(reply["media"]["payload"])) == 2400
        assert ws.receive_json()["event"] == "mark"
        ws.send_json({"event": "stop", "streamSid": "MZ1"})
    assert seen["session_id"] == "phone-CA9"
    assert orch._sessions["phone-CA9"].spoken_phone == "9812345678"
    orch._sessions.pop("phone-CA9", None)


def test_media_stream_without_a_valid_token_is_closed(phone_app):
    client, _, _ = phone_app
    with client.websocket_connect("/api/jg/v1/telephony/twilio/stream") as ws:
        ws.send_json({"event": "start", "streamSid": "MZ2", "start": {"callSid": "CA2", "customParameters": {"token": "x"}}})
        with pytest.raises(Exception):
            ws.receive_json()
