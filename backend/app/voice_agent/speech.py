import io
import time
import wave
from typing import Any

import httpx

from app.journeyguard.config import settings


def _ensure_wav_bytes(audio_bytes: bytes, sample_rate: int = 24000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes with a RIFF WAV header if not already WAV."""
    if len(audio_bytes) >= 4 and audio_bytes[:4] == b"RIFF":
        return audio_bytes
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio_bytes)
    return buf.getvalue()


class SmallestSpeechClient:
    """Client for Smallest AI Pulse STT and Lightning v3.1 TTS."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        tts_url: str | None = None,
        stt_url: str | None = None,
        voice_id: str | None = None,
        stt_language: str | None = None,
        timeout: float = 25.0,
    ) -> None:
        self.api_key = settings.SMALLEST_API_KEY if api_key is None else api_key
        self.tts_url = tts_url or settings.SMALLEST_TTS_URL
        self.stt_url = stt_url or settings.SMALLEST_STT_URL
        self.voice_id = voice_id or settings.SMALLEST_VOICE_ID
        self.stt_language = stt_language or settings.SMALLEST_STT_LANGUAGE
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def transcribe_wav(
        self,
        audio_bytes: bytes,
        *,
        language: str | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise RuntimeError("SMALLEST_API_KEY is not configured")

        wav_payload = _ensure_wav_bytes(audio_bytes)
        lang = language or self.stt_language or "hi"
        # Note: Pulse in ap-south-1 rejects 'multi'/'indic'; 'hi' transcribes Hindi, English, and Hinglish code-switching.
        if lang in ("multi", "indic", "hinglish"):
            lang = "hi"

        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.stt_url}?model=pulse&language={lang}",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "audio/wav",
                },
                content=wav_payload,
            )
            resp.raise_for_status()
            data = resp.json()
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "text": str(data.get("transcription") or "").strip(),
            "duration_s": (data.get("metadata") or {}).get("duration"),
            "latency_ms": latency_ms,
        }

    async def synthesize_wav(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        sample_rate: int = 24000,
        speed: float = 1.0,
    ) -> tuple[bytes, float]:
        if not self.api_key:
            raise RuntimeError("SMALLEST_API_KEY is not configured")

        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                self.tts_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "text": text,
                    "voice_id": voice_id or self.voice_id,
                    "sample_rate": sample_rate,
                    "speed": speed,
                    "output_format": "wav",
                },
            )
            resp.raise_for_status()
            wav_bytes = _ensure_wav_bytes(resp.content, sample_rate=sample_rate)
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return wav_bytes, latency_ms
