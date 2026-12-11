"""Phone line for the AI receptionist: a Twilio number connects callers to the same receptionist as the console.

1. Twilio calls POST /telephony/twilio/voice when someone rings the number. The request signature is checked and
   the reply (TwiML) connects the call's audio to our media-stream WebSocket, with a short-lived stream token.
2. /telephony/twilio/stream receives the caller's audio (8 kHz mu-law), detects when they stop speaking, runs
   the turn through the receptionist (speech-to-text, safety rules, tools, model, text-to-speech) and plays the
   reply back. If the caller talks over the reply, playback is cleared (barge-in).

The caller-ID number is used like a spoken phone number: the caller still has to give their name to be
verified. Calls appear on the staff Live Calls panel and are saved like console calls.
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
import re
from typing import Any
from urllib.parse import parse_qsl
from uuid import uuid4
from xml.sax.saxutils import quoteattr

import httpx
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect
from httpx import ASGITransport

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import issue_token
from app.journeyguard.routes.voice import get_orchestrator
from app.voice_agent.live_calls import live_calls
from app.voice_agent.telephony import (
    UtteranceDetector,
    phone_audio_to_wav,
    stream_token,
    stream_token_valid,
    twilio_signature,
    wav_to_phone_payload,
)

router = APIRouter(prefix="/api/jg/v1/telephony", tags=["telephony"])
logger = logging.getLogger(__name__)

STREAM_PATH = "/api/jg/v1/telephony/twilio/stream"


def telephony_enabled() -> bool:
    return bool(settings.TWILIO_AUTH_TOKEN and settings.TELEPHONY_PUBLIC_BASE_URL)


def _stream_secret() -> str:
    return f"{settings.TWILIO_AUTH_TOKEN}:{settings.JG_JWT_SECRET}"


def caller_digits(raw: str) -> str | None:
    """A 10-digit Indian mobile number from a caller-ID like +919812345678."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in "6789" else None


@router.post("/twilio/voice")
async def twilio_voice(request: Request) -> Response:
    if not telephony_enabled():
        return Response(status_code=404)
    params = dict(parse_qsl((await request.body()).decode("utf-8", "replace"), keep_blank_values=True))
    url = settings.TELEPHONY_PUBLIC_BASE_URL.rstrip("/") + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    expected = twilio_signature(url, params, settings.TWILIO_AUTH_TOKEN)
    if not hmac.compare_digest(expected, request.headers.get("X-Twilio-Signature", "")):
        logger.warning("rejected telephony webhook with a bad signature")
        return Response(status_code=403)
    call_sid = params.get("CallSid") or ""
    if not call_sid:
        return Response(status_code=400)
    ws_url = re.sub(r"^http", "ws", settings.TELEPHONY_PUBLIC_BASE_URL.rstrip("/")) + STREAM_PATH
    # Inbound: the patient is the caller (From). A call the hospital places (outbound) rings the patient (To).
    outbound = (params.get("Direction") or "").startswith("outbound")
    caller = caller_digits(params.get("To" if outbound else "From") or "") or ""
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
        f"<Stream url={quoteattr(ws_url)}>"
        f'<Parameter name="token" value={quoteattr(stream_token(call_sid, _stream_secret()))}/>'
        f'<Parameter name="caller" value={quoteattr(caller)}/>'
        "</Stream></Connect></Response>"
    )
    return Response(content=twiml, media_type="application/xml")


class PhoneCall:
    """One Twilio media stream: caller audio in, receptionist audio out."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.orch = get_orchestrator()
        self.detector = UtteranceDetector()
        self.stream_sid = ""
        self.session_id = ""
        self.voice_token = ""
        self.language = settings.TELEPHONY_LANGUAGE
        self.turn_task: asyncio.Task[None] | None = None
        self.unplayed_marks = 0
        self._send_lock = asyncio.Lock()

    async def send(self, msg: dict[str, Any]) -> None:
        async with self._send_lock:
            await self.ws.send_text(json.dumps(msg))

    async def play(self, wav_b64: str) -> None:
        payload = await asyncio.to_thread(wav_to_phone_payload, base64.b64decode(wav_b64))
        await self.send({"event": "media", "streamSid": self.stream_sid, "media": {"payload": payload}})
        self.unplayed_marks += 1
        await self.send({"event": "mark", "streamSid": self.stream_sid, "mark": {"name": f"reply-{uuid4().hex[:6]}"}})

    async def start(self, msg: dict[str, Any]) -> bool:
        start = msg.get("start") or {}
        call_sid = str(start.get("callSid") or "")
        custom = start.get("customParameters") or {}
        if not call_sid or not stream_token_valid(str(custom.get("token") or ""), call_sid, _stream_secret()):
            logger.warning("rejected media stream with a missing or invalid stream token")
            return False
        self.stream_sid = str(msg.get("streamSid") or start.get("streamSid") or "")
        self.session_id = f"phone-{call_sid}"
        self.voice_token = issue_token(sub=f"voice-phone-{call_sid}", role="voice_agent", identity_verified=True)
        st = self.orch.get_or_create_state(self.session_id, patient_id=None, journey_id=None, language=self.language)
        caller = caller_digits(str(custom.get("caller") or ""))
        if caller:
            st.spoken_phone = caller  # caller-ID: the caller still gives their name to be verified
            st.phone_verified = True  # the line's own number, not a number heard in speech
            st.callback_phone = "+91" + caller  # where the desk calls back after a handoff
        st.channel = "phone"
        live_calls.line_opened(self.session_id)
        greeting = await self.orch.get_greeting(language=self.language, synthesize_audio=True)
        if greeting.get("audio_wav_b64"):
            await self.play(greeting["audio_wav_b64"])
        return True

    async def run_turn(self, utterance_ulaw: bytes) -> None:
        wav = await asyncio.to_thread(phone_audio_to_wav, utterance_ulaw)
        turn_id = uuid4().hex[:8]
        try:
            async with httpx.AsyncClient(
                transport=ASGITransport(app=self.ws.app), base_url="http://voice-phone-internal", timeout=25.0
            ) as internal:
                async for ev in self.orch.stream_turn_events(
                    api_client=internal,
                    token=self.voice_token,
                    turn_id=turn_id,
                    audio_wav_b64=base64.b64encode(wav).decode("ascii"),
                    session_id=self.session_id,
                    language_hint=self.language,
                    synthesize_audio=True,
                ):
                    if ev.get("type") == "tts.chunk" and ev.get("audio_wav_b64"):
                        await self.play(str(ev["audio_wav_b64"]))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("phone turn failed")

    async def media(self, msg: dict[str, Any]) -> None:
        frame = base64.b64decode((msg.get("media") or {}).get("payload") or "")
        was_speaking = self.detector.speaking
        utterance = self.detector.feed(frame)
        if self.detector.speaking and not was_speaking and self.unplayed_marks > 0:
            # Barge-in: the caller talks over the reply, so stop playing it.
            await self.send({"event": "clear", "streamSid": self.stream_sid})
            self.unplayed_marks = 0
        if utterance:
            if self.turn_task and not self.turn_task.done():
                self.turn_task.cancel()  # newer speech replaces a turn still being worked out
            self.turn_task = asyncio.create_task(self.run_turn(utterance))

    async def run(self) -> None:
        started = False
        try:
            while True:
                msg = json.loads(await self.ws.receive_text())
                event = msg.get("event")
                if event == "start":
                    started = await self.start(msg)
                    if not started:
                        await self.ws.close(code=4401)
                        return
                elif event == "media" and started:
                    await self.media(msg)
                elif event == "mark":
                    self.unplayed_marks = max(0, self.unplayed_marks - 1)
                elif event == "stop":
                    break
        except (WebSocketDisconnect, json.JSONDecodeError):
            pass
        finally:
            if self.turn_task and not self.turn_task.done():
                self.turn_task.cancel()
            if started:
                await self.end()

    async def end(self) -> None:
        """The phone call is over: staff see it Ended at once."""
        try:
            async with httpx.AsyncClient(
                transport=ASGITransport(app=self.ws.app), base_url="http://voice-phone-internal", timeout=10.0
            ) as internal:
                await self.orch.end_call(api_client=internal, token=self.voice_token, session_id=self.session_id)
        except Exception:
            logger.warning("phone call end not recorded", exc_info=True)


@router.websocket("/twilio/stream")
async def twilio_stream(ws: WebSocket) -> None:
    if not telephony_enabled():
        await ws.close(code=4404)
        return
    await ws.accept()
    await PhoneCall(ws).run()
