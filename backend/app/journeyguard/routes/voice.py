import base64
from typing import Any, Literal

import httpx
from httpx import ASGITransport
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, issue_token, require_roles
from app.voice_agent.orchestrator import VoiceReceptionistOrchestrator

router = APIRouter(prefix="/api/jg/v1/voice", tags=["voice"])

_ORCHESTRATOR = VoiceReceptionistOrchestrator()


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


@router.post("/turn")
async def voice_turn(
    body: VoiceTurnIn,
    request: Request,
    actor: Actor = Depends(require_roles("voice_agent", "staff", "admin", "judge", "patient")),
) -> dict[str, Any]:
    # Execute internal JourneyGuard tool calls via in-process ASGI transport using an identity-verified voice_agent JWT
    voice_token = issue_token(
        sub=f"voice-orch-{actor.sub}",
        role="voice_agent",
        patient_id=body.patient_id or actor.patient_id or "PAT-1001",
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
            patient_id=body.patient_id,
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
