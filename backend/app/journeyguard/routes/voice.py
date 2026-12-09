import asyncio
import base64
import json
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
from app.journeyguard.schemas.errors import NotFound, Unauthenticated
from app.journeyguard.uow import UnitOfWorkFactory
from app.voice_agent.orchestrator import VoiceReceptionistOrchestrator

router = APIRouter(prefix="/api/jg/v1/voice", tags=["voice"])
logger = logging.getLogger(__name__)

_ORCHESTRATOR = VoiceReceptionistOrchestrator()


def get_orchestrator() -> VoiceReceptionistOrchestrator:
    return _ORCHESTRATOR


def _caller_patient_id(explicit: str | None, actor: Actor) -> str | None:
    """Only an explicit console selection or a verified patient's own token identifies the caller."""
    if explicit:
        return explicit
    if actor.role == "patient" and actor.identity_verified and actor.patient_id:
        return actor.patient_id
    return None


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
            journey_id=body.journey_id,
            session_id=body.session_id,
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
    First frame: {"token": "...", "patient_id"?: "...", "journey_id"?: "...", "session_id"?: "...", "language_hint"?: "hinglish", "greet"?: true}
    Subsequent frames:
      - {"type": "audio_utterance", "audio_wav_b64": "...", "turn_id"?: "...", "language_hint"?: "..."}
      - {"type": "text_utterance", "utterance": "...", "turn_id"?: "...", "language_hint"?: "..."}
      - {"type": "interrupt"}
      - {"type": "ping"}
      - {"type": "hangup"}
    """
    await websocket.accept()
    try:
        raw_init = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
        init_msg = json.loads(raw_init) if raw_init else {}
        token = str(init_msg.get("token") or "")
        actor = decode_token(token)
        if actor.role not in ("voice_agent", "staff", "admin", "judge", "patient"):
            await websocket.close(code=4401)
            return
    except (Unauthenticated, asyncio.TimeoutError, json.JSONDecodeError):
        await websocket.close(code=4401)
        return

    patient_id: str | None = _caller_patient_id(init_msg.get("patient_id"), actor)
    journey_id: str | None = init_msg.get("journey_id")
    session_id: str = str(init_msg.get("session_id") or f"ws-voice-{uuid4().hex[:8]}")
    language_hint: str = str(init_msg.get("language_hint") or "hinglish")
    synthesize_audio: bool = bool(init_msg.get("synthesize_audio", True))

    voice_token = issue_token(
        sub=f"voice-ws-{actor.sub}",
        role="voice_agent",
        patient_id=patient_id,
        identity_verified=True,
    )

    await websocket.send_json({"type": "ready", "session_id": session_id})
    warm_task = asyncio.create_task(_ORCHESTRATOR.speech.warm_up())

    if init_msg.get("greet", True):
        greeting = await _ORCHESTRATOR.get_greeting(
            language=language_hint,
            synthesize_audio=synthesize_audio,
        )
        await websocket.send_json({"type": "state", "state": "speaking", "turn_id": "greeting"})
        await websocket.send_json({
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
            await websocket.send_json({
                "type": "tts.chunk",
                "turn_id": "greeting",
                "seq": 0,
                "total_chunks": 1,
                "text": greeting["text"],
                "audio_wav_b64": greeting["audio_wav_b64"],
                "tts_ms": greeting.get("tts_ms", 0.0),
            })
    await websocket.send_json({"type": "state", "state": "listening"})

    active_task: asyncio.Task[None] | None = None
    send_lock = asyncio.Lock()

    async def _safe_send(data: dict[str, Any]) -> None:
        async with send_lock:
            await websocket.send_json(data)

    async def _run_turn(msg: dict[str, Any]) -> None:
        turn_id = str(msg.get("turn_id") or uuid4().hex[:8])
        nonlocal journey_id, patient_id
        try:
            async with httpx.AsyncClient(
                transport=ASGITransport(app=websocket.app),
                base_url="http://voice-ws-internal",
                timeout=25.0,
            ) as internal_client:
                async for ev in _ORCHESTRATOR.stream_turn_events(
                    api_client=internal_client,
                    token=voice_token,
                    turn_id=turn_id,
                    utterance=msg.get("utterance"),
                    audio_wav_b64=msg.get("audio_wav_b64"),
                    patient_id=msg.get("patient_id") or patient_id,
                    journey_id=msg.get("journey_id") or journey_id,
                    session_id=session_id,
                    language_hint=msg.get("language_hint") or language_hint,
                    synthesize_audio=bool(msg.get("synthesize_audio", synthesize_audio)),
                ):
                    if ev.get("journey_id"):
                        journey_id = str(ev["journey_id"])
                    if ev.get("patient_id"):
                        patient_id = str(ev["patient_id"])
                    await _safe_send(ev)
        except asyncio.CancelledError:
            await _safe_send({"type": "interrupted", "turn_id": turn_id})
            raise
        except Exception as exc:
            await _safe_send({"type": "error", "turn_id": turn_id, "message": str(exc)})
        finally:
            await _safe_send({"type": "state", "state": "listening"})

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            mtype = msg.get("type")
            if mtype == "ping":
                await _safe_send({"type": "pong"})
            elif mtype == "hangup":
                if active_task and not active_task.done():
                    active_task.cancel()
                await websocket.close(code=1000)
                break
            elif mtype == "interrupt":
                if active_task and not active_task.done():
                    active_task.cancel()
                    try:
                        await active_task
                    except asyncio.CancelledError:
                        pass
                else:
                    await _safe_send({"type": "interrupted"})
                    await _safe_send({"type": "state", "state": "listening"})
            elif mtype in ("audio_utterance", "text_utterance"):
                if active_task and not active_task.done():
                    active_task.cancel()
                    try:
                        await active_task
                    except asyncio.CancelledError:
                        pass
                if msg.get("language_hint"):
                    language_hint = str(msg["language_hint"])
                active_task = asyncio.create_task(_run_turn(msg))
    except WebSocketDisconnect:
        pass
    finally:
        if active_task and not active_task.done():
            active_task.cancel()
        if not warm_task.done():
            warm_task.cancel()
