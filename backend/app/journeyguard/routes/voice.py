import asyncio
import base64
import json
from typing import Any, Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from httpx import ASGITransport
from pydantic import BaseModel

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, decode_token, issue_token, require_roles
from app.journeyguard.schemas.errors import Unauthenticated
from app.voice_agent.orchestrator import VoiceReceptionistOrchestrator

router = APIRouter(prefix="/api/jg/v1/voice", tags=["voice"])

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


@router.get("/calls")
async def list_live_calls(
    actor: Actor = Depends(require_roles("staff", "admin")),
) -> dict[str, Any]:
    """Recent AI receptionist calls for the staff Live Calls panel (newest first)."""
    from app.voice_agent.live_calls import live_calls

    return {"items": live_calls.list_calls()}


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
