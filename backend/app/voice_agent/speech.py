import asyncio
import io
import re
import time
import wave
from typing import Any

import httpx

from app.journeyguard.config import settings

_ABBREV_PAT = re.compile(r"\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|No|St|vs|etc|[A-Z])\.", re.UNICODE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.?!।])\s+")


def split_spoken_sentences(text: str) -> list[str]:
    """
    Split text into natural spoken sentences for pipelined TTS streaming,
    preserving medical titles/initials (e.g. 'Dr. A. Patel') and merging tiny fragments.
    """
    clean = " ".join((text or "").strip().split())
    if not clean:
        return []

    sentinel = "<DOT>"
    protected = _ABBREV_PAT.sub(lambda m: m.group(1) + sentinel, clean)
    raw_parts = [p.replace(sentinel, ".").strip() for p in _SENTENCE_SPLIT_RE.split(protected) if p.strip()]
    if not raw_parts:
        return [clean]

    merged: list[str] = []
    for part in raw_parts:
        if merged and len(part) < 18:
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    if len(merged) >= 2 and len(merged[0]) < 18:
        merged[1] = f"{merged[0]} {merged[1]}"
        merged.pop(0)
    return merged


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
    """Persistent keep-alive client for Smallest AI Pulse STT and Lightning v3.1 TTS."""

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
        self._http: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if self._http is None or self._http.is_closed or self._client_loop is not loop:
            self._http = httpx.AsyncClient(
                timeout=self.timeout,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
            self._client_loop = loop
        return self._http

    async def warm_up(self) -> None:
        """Warm TLS keep-alive connection to Smallest AI before first live utterance."""
        if not self.is_configured:
            return
        try:
            client = self._get_client()
            await client.get(
                "https://waves-api.smallest.ai/api/v1/lightning-v3.1/get_voices",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        except Exception:
            pass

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
        if lang in ("multi", "indic", "hinglish"):
            lang = "hi"

        t0 = time.perf_counter()
        client = self._get_client()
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
        speed: float = 1.05,
    ) -> tuple[bytes, float]:
        if not self.api_key:
            raise RuntimeError("SMALLEST_API_KEY is not configured")

        t0 = time.perf_counter()
        client = self._get_client()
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
