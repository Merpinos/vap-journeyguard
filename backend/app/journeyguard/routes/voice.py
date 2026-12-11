import asyncio
import base64
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import uuid4

import logging
from datetime import datetime, timezone
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from httpx import ASGITransport
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, decode_token, issue_token, require_roles
from app.journeyguard.deps.services import get_uow_factory
from app.journeyguard.routes.web_call import WEB_CALLER_ROLE, caller_view, lines as web_lines, web_call_session_id
from app.journeyguard.schemas.errors import DependencyUnavailable, NotFound, Unauthenticated
from app.journeyguard.services.phone_numbers import normalize_phone
from app.journeyguard.uow import UnitOfWorkFactory
from app.voice_agent.live_calls import live_calls
from app.voice_agent.orchestrator import VoiceReceptionistOrchestrator
from app.voice_agent.turn_taking import TurnPolicy, TurnRequest, TurnTaker

router = APIRouter(prefix="/api/jg/v1/voice", tags=["voice"])
logger = logging.getLogger(__name__)

_ORCHESTRATOR = VoiceReceptionistOrchestrator()


def get_orchestrator() -> VoiceReceptionistOrchestrator:
    return _ORCHESTRATOR


# Front-desk roles: the console, the voice agent itself, and testers running the demo.
CONSOLE_ROLES = frozenset({"voice_agent", "staff", "admin", "judge"})
FRONT_DESK_CLOSE_DELAY_S = 12.0  # long enough for the caller to hear what happens next
_WS_ROLES = CONSOLE_ROLES | {"patient", WEB_CALLER_ROLE}
_LANGUAGES = ("en", "hi", "hinglish")
_SAFE_ID = re.compile(r"[^A-Za-z0-9-]")
MAX_CALLER_AUDIO_B64 = 2_000_000  # about 45 s of 16 kHz speech; the call page ends an utterance at 18 s
MAX_CALLER_TEXT = 500
WATCHDOG_TICK_S = 5.0


def _caller_patient_id(explicit: str | None, actor: Actor) -> str | None:
    """Front-desk roles may say who is calling (the console's caller-ID pick). A patient's verified token identifies
    only that patient. Anyone else, such as a web caller, stays unidentified until they verify on the call."""
    if actor.role in CONSOLE_ROLES:
        return explicit or None
    if actor.role == "patient" and actor.identity_verified and actor.patient_id:
        return actor.patient_id
    return None


def _caller_session(actor: Actor, requested: Any) -> str | None:
    """Front-desk roles may continue any session. A web caller gets only the session in their call token, and a
    patient only sessions of their own."""
    if actor.role in CONSOLE_ROLES:
        return str(requested) if requested else None
    if actor.role == WEB_CALLER_ROLE:
        return web_call_session_id(actor)
    if requested:
        owner = _SAFE_ID.sub("", actor.patient_id or actor.sub)[:40]
        return f"pt-{owner}-{_SAFE_ID.sub('', str(requested))[:40]}"
    return None


def _language(value: Any, default: str = "hinglish") -> str:
    return str(value) if value in _LANGUAGES else default


class VoiceTurnIn(BaseModel):
    utterance: str | None = None
    audio_wav_b64: str | None = None
    patient_id: str | None = None
    journey_id: str | None = None
    session_id: str | None = None
    language_hint: Literal["en", "hi", "hinglish"] | None = None
    synthesize_audio: bool = True


class VoiceTtsIn(BaseModel):
    text: str
    voice_id: str | None = None


@router.get("/status")
async def voice_status(
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge", "patient")),
) -> dict[str, Any]:
    return {
        "speech_configured": bool(settings.SMALLEST_API_KEY),
        "llm_configured": bool(settings.OPENAI_API_KEY),
        "stt_provider": "smallest-pulse",
        "tts_provider": "smallest-lightning-v3.1",
        "voice_id": settings.SMALLEST_VOICE_ID,
        "stt_language": settings.SMALLEST_STT_LANGUAGE,
        "llm_model": settings.OPENAI_CHAT_MODEL,
        "embedding_model": settings.OPENAI_EMBEDDING_MODEL,
    }


class CallRecordIn(BaseModel):
    call: dict[str, Any]
    state: dict[str, Any] = Field(default_factory=dict)


def _ts_or_none(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _uuid_or_none(value: Any) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


@router.get("/calls")
async def list_live_calls(
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Recent AI receptionist calls for the staff Live Calls panel (newest first), from Postgres, so the panel
    survives an API restart. Falls back to this process's memory if the database cannot be read."""
    from app.voice_agent.live_calls import MAX_CALLS, live_calls

    try:
        async with uow_factory() as uow:
            rows = (
                await uow.session.execute(
                    text(
                        "SELECT call FROM journeyguard.voice_calls "
                        "WHERE last_activity_at > now() - interval '24 hours' "
                        "ORDER BY last_activity_at DESC LIMIT :n"
                    ),
                    {"n": MAX_CALLS},
                )
            ).scalars().all()
        return {"items": [live_calls.view(c) for c in rows if isinstance(c, dict) and c.get("last_activity_at")]}
    except Exception:
        logger.warning("voice_calls read failed; serving in-memory calls", exc_info=True)
        return {"items": live_calls.list_calls()}


class CallControlIn(BaseModel):
    action: Literal["takeover", "transfer", "escalate", "end"]


@router.post("/calls/{session_key}/control")
async def control_live_call(
    session_key: str,
    body: CallControlIn,
    request: Request,
    actor: Actor = Depends(require_roles("staff", "admin")),
) -> dict[str, Any]:
    """Front-desk controls on an AI receptionist call: take over, transfer to the front desk (a callback request),
    escalate to the nurse on duty, or end it. Transfer and escalate need the call to be held by this server."""
    voice_token = issue_token(sub=f"voice-orch-{actor.sub}", role="voice_agent", identity_verified=True)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=request.app), base_url="http://voice-internal", timeout=15.0
    ) as internal_client:
        try:
            return await _ORCHESTRATOR.staff_control(
                api_client=internal_client, token=voice_token, session_id=session_key, action=body.action, staff=actor.sub
            )
        except LookupError as exc:
            raise NotFound(str(exc)) from exc
        except RuntimeError as exc:
            raise DependencyUnavailable(str(exc)) from exc


@router.put("/calls/{session_key}")
async def save_call_record(
    session_key: str,
    body: CallRecordIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Written by the receptionist after every turn: the call's transcript and board view, plus the conversation
    state needed to carry on the call after a restart (the caller's spoken phone number is never included)."""
    call = body.call
    state = {k: v for k, v in body.state.items() if k != "spoken_phone"}
    async with uow_factory() as uow:
        await uow.session.execute(
            text(
                """
                INSERT INTO journeyguard.voice_calls
                    (session_key, journey_id, patient_id, started_at, last_activity_at, turn_count, escalated, handoff,
                     call, state)
                VALUES (:sk, :jid, :pid, COALESCE(:started, now()), COALESCE(:last, now()), :turns, :esc, :ho,
                        CAST(:call AS jsonb), CAST(:state AS jsonb))
                ON CONFLICT (session_key) DO UPDATE SET
                    journey_id = COALESCE(EXCLUDED.journey_id, journeyguard.voice_calls.journey_id),
                    patient_id = COALESCE(EXCLUDED.patient_id, journeyguard.voice_calls.patient_id),
                    last_activity_at = EXCLUDED.last_activity_at,
                    turn_count = EXCLUDED.turn_count,
                    escalated = EXCLUDED.escalated,
                    handoff = EXCLUDED.handoff,
                    call = EXCLUDED.call,
                    state = EXCLUDED.state
                """
            ),
            {
                "sk": session_key[:200],
                "jid": _uuid_or_none(call.get("journey_id")),
                "pid": (str(state.get("patient_id")) if state.get("patient_id") else None),
                "started": _ts_or_none(call.get("started_at")),
                "last": _ts_or_none(call.get("last_activity_at")),
                "turns": len(call.get("turns") or []),
                "esc": bool(call.get("escalation")),
                "ho": bool(call.get("handoff")),
                "call": json.dumps(call, default=str),
                "state": json.dumps(state, default=str),
            },
        )
    return {"saved": True}


@router.get("/calls/{session_key}")
async def get_call_record(
    session_key: str,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """One call: board view with the full transcript, and (for the receptionist) its saved conversation state."""
    from app.voice_agent.live_calls import live_calls

    async with uow_factory() as uow:
        row = (
            await uow.session.execute(
                text("SELECT call, state FROM journeyguard.voice_calls WHERE session_key = :sk"), {"sk": session_key}
            )
        ).first()
    if row is None:
        raise NotFound("Call not found")
    out: dict[str, Any] = {"call": live_calls.view(row.call)}
    if actor.role == "voice_agent":
        out["state"] = row.state
    return out


@router.post("/turn")
async def voice_turn(
    body: VoiceTurnIn,
    request: Request,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge", "patient")),
) -> dict[str, Any]:
    caller_pid = _caller_patient_id(body.patient_id, actor)
    console = actor.role in CONSOLE_ROLES
    voice_token = issue_token(
        sub=f"voice-orch-{actor.sub}",
        role="voice_agent",
        patient_id=caller_pid,
        identity_verified=True,
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=request.app),
        base_url="http://voice-internal",
        timeout=15.0,
    ) as internal_client:
        return await _ORCHESTRATOR.process_turn(
            api_client=internal_client,
            token=voice_token,
            utterance=body.utterance,
            audio_wav_b64=body.audio_wav_b64,
            patient_id=caller_pid,
            journey_id=body.journey_id if console else None,
            session_id=_caller_session(actor, body.session_id),
            language_hint=body.language_hint,
            synthesize_audio=body.synthesize_audio,
        )


@router.post("/tts")
async def voice_tts(
    body: VoiceTtsIn,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge", "patient")),
) -> dict[str, Any]:
    if not _ORCHESTRATOR.speech.is_configured:
        return {"audio_wav_b64": None, "latency_ms": 0.0, "configured": False}
    wav_bytes, latency_ms = await _ORCHESTRATOR.speech.synthesize_wav(
        body.text, voice_id=body.voice_id
    )
    return {
        "audio_wav_b64": base64.b64encode(wav_bytes).decode("ascii"),
        "latency_ms": latency_ms,
        "configured": True,
    }


@router.websocket("/ws")
async def voice_websocket(websocket: WebSocket) -> None:
    """
    Full-duplex continuous voice conversation WebSocket.
    First frame: {"token": "...", "patient_id"?: "...", "journey_id"?: "...", "session_id"?: "...", "language_hint"?: "hinglish",
                  "greet"?: true, "callback_phone"?: "+919812345678"}
    Subsequent frames:
      - {"type": "audio_utterance", "audio_wav_b64": "...", "turn_id"?: "...", "language_hint"?: "...",
         "end_silence_ms"?: 1000}   one segment of speech, cut at a short silence (see turn_taking.TurnTaker)
      - {"type": "text_utterance", "utterance": "...", "turn_id"?: "...", "language_hint"?: "..."}   typed: a whole turn
      - {"type": "speech.start"}   the caller started speaking (a segment is coming)
      - {"type": "speech.end"}     what started was too short to send: no segment is coming
      - {"type": "interrupt"}
      - {"type": "ping"}
      - {"type": "hangup"}
    Front-desk roles may name the patient, journey and session. A web caller (token from POST /call/session) is held
    to the session in its token, receives only the conversation (web_call.caller_view), and its call is capped:
    lines in use, call length, and quiet time.
    """
    await websocket.accept()
    try:
        raw_init = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
        init_msg = json.loads(raw_init) if raw_init else {}
        if not isinstance(init_msg, dict):
            init_msg = {}
        actor = decode_token(str(init_msg.get("token") or ""))
        if actor.role not in _WS_ROLES:
            raise Unauthenticated("role not allowed on the voice socket")
    except WebSocketDisconnect:
        return
    except (Unauthenticated, asyncio.TimeoutError, json.JSONDecodeError):
        try:
            await websocket.close(code=4401)
        except RuntimeError:
            pass
        return

    console = actor.role in CONSOLE_ROLES
    web_call = actor.role == WEB_CALLER_ROLE
    patient_id: str | None = _caller_patient_id(init_msg.get("patient_id"), actor)
    journey_id: str | None = str(init_msg["journey_id"]) if console and init_msg.get("journey_id") else None
    session_id: str = _caller_session(actor, init_msg.get("session_id")) or f"ws-voice-{uuid4().hex[:8]}"
    language_hint: str = _language(init_msg.get("language_hint"))
    synthesize_audio: bool = bool(init_msg.get("synthesize_audio", True))
    callback_phone: str | None = normalize_phone(init_msg.get("callback_phone"))

    if web_call and not web_lines.acquire(session_id, settings.WEB_CALL_MAX_CONCURRENT):
        await websocket.send_json({
            "type": "call.rejected",
            "reason": "busy",
            "message": "All our lines are busy. Please try again in a few minutes.",
        })
        await websocket.close(code=4429)
        return

    voice_token = issue_token(
        sub=f"voice-ws-{actor.sub}",
        role="voice_agent",
        patient_id=patient_id,
        identity_verified=True,
    )

    warm_task: asyncio.Task[Any] | None = None
    watchdog: asyncio.Task[None] | None = None
    desk_task: asyncio.Task[None] | None = None
    send_lock = asyncio.Lock()
    closed = False
    started = last_heard = time.monotonic()

    async def _safe_send(data: dict[str, Any]) -> None:
        nonlocal closed
        if web_call:
            data = caller_view(data)  # type: ignore[assignment]
            if data is None:
                return
        if closed:
            return
        try:
            async with send_lock:
                await websocket.send_json(data)
        except (WebSocketDisconnect, RuntimeError):
            closed = True  # the caller has gone; the turn finishes quietly

    async def _turn_events(req: TurnRequest) -> AsyncIterator[dict[str, Any]]:
        """One finished turn (possibly several segments of speech) through the receptionist."""
        nonlocal journey_id, patient_id
        async with httpx.AsyncClient(
            transport=ASGITransport(app=websocket.app),
            base_url="http://voice-ws-internal",
            timeout=25.0,
        ) as internal_client:
            async for ev in _ORCHESTRATOR.stream_turn_events(
                api_client=internal_client,
                token=voice_token,
                turn_id=req.turn_id,
                utterance=req.utterance,
                patient_id=patient_id,
                journey_id=journey_id,
                session_id=session_id,
                language_hint=_language(req.language_hint, language_hint),
                synthesize_audio=synthesize_audio,
                callback_phone=callback_phone,
                channel="web" if web_call else None,
                announce_transcript=False,
                replaces_unfinished=req.replaces_unfinished,
                stt_ms=req.stt_ms,
                utterance_parts=req.parts,
            ):
                if ev.get("journey_id"):
                    journey_id = str(ev["journey_id"])
                if ev.get("patient_id"):
                    patient_id = str(ev["patient_id"])
                yield ev

    async def _announce(turn_id: str, heard: str, lang: str | None) -> None:
        shown = _ORCHESTRATOR.caller_words(session_id, heard, _language(lang, language_hint))
        await _safe_send({"type": "stt.final", "turn_id": turn_id, "session_id": session_id, **shown})

    async def _transcribe(audio_b64: str, lang: str | None) -> Any:
        return await _ORCHESTRATOR.transcribe_segment(audio_b64, _language(lang, language_hint))

    turns = TurnTaker(
        transcribe=_transcribe,
        run_turn=_turn_events,
        send=_safe_send,
        announce=_announce,
        context=lambda: _ORCHESTRATOR.turn_context(session_id),
        can_replace=lambda turn_id: _ORCHESTRATOR.can_replace(session_id, turn_id),
        policy=TurnPolicy.from_settings(),
        label=session_id,
    )

    async def _watch_web_call() -> None:
        """End a web call that runs too long or has been quiet for a while (each call costs speech and model time)."""
        while True:
            await asyncio.sleep(WATCHDOG_TICK_S)
            now = time.monotonic()
            turn_running = turns.busy
            if now - started >= settings.WEB_CALL_MAX_MINUTES * 60:
                reason = "time_limit"
            elif not turn_running and now - last_heard >= settings.WEB_CALL_IDLE_MINUTES * 60:
                reason = "idle"
            else:
                continue
            await _safe_send({"type": "call.ended", "reason": reason})
            try:
                await websocket.close(code=1000)
            except RuntimeError:
                pass
            return

    async def _follow_front_desk(controls: asyncio.Queue[dict[str, Any]]) -> None:
        """The front desk took over, transferred, escalated or ended this call from the console: stop the AI,
        tell the caller what happens next, then close the line (the desk rings them back)."""
        instruction = await controls.get()
        await turns.stop()
        message = str(instruction.get("message") or "")
        await _safe_send({"type": "state", "state": "speaking", "turn_id": "front-desk"})
        await _safe_send({"type": "reply.text", "turn_id": "front-desk", "session_id": session_id, "reply_text": message,
                          "tool_calls": [], "grounded_sources": [], "safety_trigger": None})
        if instruction.get("audio_wav_b64"):
            await _safe_send({"type": "tts.chunk", "turn_id": "front-desk", "seq": 0, "total_chunks": 1, "text": message,
                              "audio_wav_b64": instruction["audio_wav_b64"]})
        await _safe_send({"type": "call.ended", "reason": "front_desk", "action": instruction.get("action"),
                          "message": message})
        await asyncio.sleep(FRONT_DESK_CLOSE_DELAY_S)  # time for the caller's page to play the message
        try:
            await websocket.close(code=1000)
        except RuntimeError:
            pass

    try:
        desk_task = asyncio.create_task(_follow_front_desk(live_calls.line_opened(session_id)))
        await _safe_send({"type": "ready", "session_id": session_id})
        warm_task = asyncio.create_task(_ORCHESTRATOR.speech.warm_up())
        if web_call:
            watchdog = asyncio.create_task(_watch_web_call())

        if init_msg.get("greet", True):
            greeting = await _ORCHESTRATOR.get_greeting(
                language=language_hint,
                synthesize_audio=synthesize_audio,
            )
            await _safe_send({"type": "state", "state": "speaking", "turn_id": "greeting"})
            await _safe_send({
                "type": "reply.text",
                "turn_id": "greeting",
                "session_id": session_id,
                "reply_text": greeting["text"],
                "language_detected": "hi" if language_hint == "hi" else "en",
                "journey_id": journey_id,
                "journey_code": None,
                "patient_id": patient_id,
                "journey_state": "REGISTERED",
                "tool_calls": [],
                "grounded_sources": [],
                "safety_trigger": None,
            })
            if greeting.get("audio_wav_b64"):
                await _safe_send({
                    "type": "tts.chunk",
                    "turn_id": "greeting",
                    "seq": 0,
                    "total_chunks": 1,
                    "text": greeting["text"],
                    "audio_wav_b64": greeting["audio_wav_b64"],
                    "tts_ms": greeting.get("tts_ms", 0.0),
                })
        await _safe_send({"type": "state", "state": "listening"})
        turns.start()

        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue

            mtype = msg.get("type")
            if mtype == "ping":
                await _safe_send({"type": "pong"})
            elif mtype == "hangup":
                await turns.stop()
                await websocket.close(code=1000)
                break
            elif mtype == "interrupt":
                await turns.interrupt()
            elif mtype == "speech.start":
                turns.speech_started()
            elif mtype == "speech.end":
                turns.speech_dropped()
            elif mtype == "callback_phone":
                number = normalize_phone(msg.get("phone"))
                saved: dict[str, Any] = {"saved": False, "handoff_updated": False}
                if number:
                    callback_phone = number
                    try:
                        async with httpx.AsyncClient(
                            transport=ASGITransport(app=websocket.app),
                            base_url="http://voice-ws-internal",
                            timeout=10.0,
                        ) as internal_client:
                            saved = await _ORCHESTRATOR.add_callback_phone(
                                api_client=internal_client, token=voice_token, session_id=session_id, phone=number
                            )
                    except Exception:
                        logger.warning("call-back number not added to the handoff", exc_info=True)
                        saved = {"saved": True, "handoff_updated": False}
                await _safe_send({"type": "callback.saved", **saved})
            elif mtype in ("audio_utterance", "text_utterance"):
                if web_call:
                    too_long = (
                        len(str(msg.get("audio_wav_b64") or "")) > MAX_CALLER_AUDIO_B64
                        or len(str(msg.get("utterance") or "")) > MAX_CALLER_TEXT
                    )
                    if too_long:
                        await _safe_send({"type": "turn.ignored", "turn_id": msg.get("turn_id"), "reason": "too_long"})
                        continue
                    last_heard = time.monotonic()
                if msg.get("language_hint"):
                    language_hint = _language(msg["language_hint"], language_hint)
                if console:
                    patient_id = str(msg["patient_id"]) if msg.get("patient_id") else patient_id
                    journey_id = str(msg["journey_id"]) if msg.get("journey_id") else journey_id
                    if "synthesize_audio" in msg:
                        synthesize_audio = bool(msg["synthesize_audio"])
                turn_id = str(msg.get("turn_id") or uuid4().hex[:8])
                if mtype == "text_utterance":
                    turns.segment(turn_id=turn_id, text=str(msg.get("utterance") or ""),
                                  language_hint=msg.get("language_hint"), typed=True)
                else:
                    end_ms = msg.get("end_silence_ms")
                    turns.segment(
                        turn_id=turn_id,
                        audio_b64=str(msg.get("audio_wav_b64") or ""),
                        language_hint=msg.get("language_hint"),
                        end_silence_s=float(end_ms) / 1000 if isinstance(end_ms, (int, float)) and 0 < end_ms < 5000 else None,
                    )
    except (WebSocketDisconnect, RuntimeError):
        pass  # the caller hung up, or the call was ended by the watchdog
    finally:
        try:
            await turns.stop()
        except Exception:
            logger.debug("turn taker stop failed", exc_info=True)
        for task in (warm_task, watchdog, desk_task):
            if task is not None and not task.done():
                task.cancel()
        if web_call:
            web_lines.release(session_id)
        await _end_call(websocket.app, voice_token, session_id)


async def _end_call(app: Any, token: str, session_id: str) -> None:
    """The caller's line closed (they hung up, the page closed, the call timed out or dropped): staff see it Ended."""
    try:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://voice-ws-internal", timeout=10.0
        ) as internal_client:
            await _ORCHESTRATOR.end_call(api_client=internal_client, token=token, session_id=session_id)
    except Exception:
        logger.warning("call end not recorded", exc_info=True)
