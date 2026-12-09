"""Phone-line audio for the AI receptionist (Twilio Media Streams).

Twilio sends the caller's audio as 8 kHz G.711 mu-law in 20 ms frames and plays back mu-law we send. This module
converts between that and the 16-bit PCM WAV the speech services use, finds where the caller stops speaking
(energy-based end-of-utterance detection with an adaptive noise floor), and checks Twilio's request signatures.
Python 3.13 removed `audioop`, so the codec is implemented here with lookup tables.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import time
import wave
from array import array
from math import sqrt

PHONE_RATE = 8000
FRAME_SAMPLES = 160  # 20 ms at 8 kHz

# ---------------------------------------------------------------------------------------------------------------
# G.711 mu-law
# ---------------------------------------------------------------------------------------------------------------
_BIAS = 0x84
_CLIP = 32635


def _ulaw_decode_byte(b: int) -> int:
    b = ~b & 0xFF
    sign, exponent, mantissa = b & 0x80, (b >> 4) & 0x07, b & 0x0F
    sample = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return -sample if sign else sample


def _ulaw_encode_sample(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    if sign:
        sample = -sample
    sample = min(sample, _CLIP) + _BIAS
    exponent, mask = 7, 0x4000
    while exponent > 0 and not sample & mask:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


_DECODE = array("h", (_ulaw_decode_byte(b) for b in range(256)))
_ENCODE: bytes | None = None  # 64 KiB table, built on first use


def _encode_table() -> bytes:
    global _ENCODE
    if _ENCODE is None:
        _ENCODE = bytes(_ulaw_encode_sample(s - 32768) for s in range(65536))
    return _ENCODE


def ulaw_to_pcm16(data: bytes) -> bytes:
    return array("h", (_DECODE[b] for b in data)).tobytes()


def pcm16_to_ulaw(pcm: bytes) -> bytes:
    table = _encode_table()
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    return bytes(table[s + 32768] for s in samples)


# ---------------------------------------------------------------------------------------------------------------
# PCM / WAV helpers
# ---------------------------------------------------------------------------------------------------------------
def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear-interpolation resampling of mono 16-bit PCM (adequate for telephone-band speech)."""
    if src_rate == dst_rate or not pcm:
        return pcm
    src = array("h")
    src.frombytes(pcm[: len(pcm) // 2 * 2])
    n_out = max(1, int(len(src) * dst_rate / src_rate))
    step = src_rate / dst_rate
    last = len(src) - 1
    out = array("h", bytes(2 * n_out))
    for i in range(n_out):
        pos = i * step
        j = int(pos)
        if j >= last:
            out[i] = src[last]
        else:
            frac = pos - j
            out[i] = int(src[j] + (src[j + 1] - src[j]) * frac)
    return out.tobytes()


def wav_to_pcm16(wav_bytes: bytes) -> tuple[bytes, int]:
    """Mono 16-bit PCM and sample rate from a WAV file (stereo is mixed down)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        rate, channels, width = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())
    if width != 2:
        raise ValueError(f"unsupported sample width {width}")
    if channels == 2:
        st = array("h")
        st.frombytes(frames)
        frames = array("h", ((st[i] + st[i + 1]) // 2 for i in range(0, len(st) - 1, 2))).tobytes()
    return frames, rate


def pcm16_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def wav_to_phone_payload(wav_bytes: bytes) -> str:
    """Base64 mu-law at 8 kHz, ready for a Twilio "media" message."""
    pcm, rate = wav_to_pcm16(wav_bytes)
    return base64.b64encode(pcm16_to_ulaw(resample_pcm16(pcm, rate, PHONE_RATE))).decode("ascii")


def phone_audio_to_wav(ulaw: bytes, rate: int = 16000) -> bytes:
    """A caller utterance (8 kHz mu-law) as a WAV for speech-to-text."""
    return pcm16_to_wav(resample_pcm16(ulaw_to_pcm16(ulaw), PHONE_RATE, rate), rate)


def _rms(pcm: bytes) -> float:
    s = array("h")
    s.frombytes(pcm[: len(pcm) // 2 * 2])
    return sqrt(sum(x * x for x in s) / len(s)) if s else 0.0


# ---------------------------------------------------------------------------------------------------------------
# End-of-utterance detection
# ---------------------------------------------------------------------------------------------------------------
class UtteranceDetector:
    """Collects 20 ms mu-law frames and returns a caller utterance once they stop speaking.

    Speech starts after `start_frames` loud frames in a row and ends after `end_silence_ms` of quiet. The
    threshold follows the line's noise floor, so a noisy line does not count as speech.
    """

    def __init__(
        self,
        *,
        start_frames: int = 3,
        end_silence_ms: int = 700,
        min_speech_ms: int = 300,
        max_utterance_ms: int = 15000,
        min_threshold: float = 500.0,
    ) -> None:
        self.start_frames = start_frames
        self.end_silence_frames = end_silence_ms // 20
        self.min_speech_frames = min_speech_ms // 20
        self.max_frames = max_utterance_ms // 20
        self.min_threshold = min_threshold
        self.noise_floor = 200.0
        self.speaking = False
        self._loud_run = 0
        self._quiet_run = 0
        self._pre: list[bytes] = []
        self._frames: list[bytes] = []

    @property
    def threshold(self) -> float:
        return max(self.min_threshold, self.noise_floor * 3.0)

    def feed(self, ulaw_frame: bytes) -> bytes | None:
        """Add one frame. Returns the whole utterance (mu-law) when the caller has finished speaking."""
        level = _rms(ulaw_to_pcm16(ulaw_frame))
        loud = level > self.threshold
        if not self.speaking:
            if not loud:
                self.noise_floor = 0.95 * self.noise_floor + 0.05 * level
            self._pre = (self._pre + [ulaw_frame])[-self.start_frames - 5 :]
            self._loud_run = self._loud_run + 1 if loud else 0
            if self._loud_run >= self.start_frames:
                self.speaking = True
                self._frames = list(self._pre)
                self._quiet_run = 0
            return None
        self._frames.append(ulaw_frame)
        self._quiet_run = 0 if loud else self._quiet_run + 1
        if self._quiet_run >= self.end_silence_frames or len(self._frames) >= self.max_frames:
            frames, self._frames = self._frames, []
            self.speaking, self._loud_run, self._pre = False, 0, []
            speech_frames = len(frames) - self._quiet_run
            self._quiet_run = 0
            if speech_frames >= self.min_speech_frames:
                return b"".join(frames)
        return None


# ---------------------------------------------------------------------------------------------------------------
# Request authentication
# ---------------------------------------------------------------------------------------------------------------
def twilio_signature(url: str, params: dict[str, str], auth_token: str) -> str:
    """Twilio's X-Twilio-Signature: base64 HMAC-SHA1 of the full URL followed by the sorted POST parameters."""
    data = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def stream_token(call_sid: str, secret: str, ttl_s: int = 120, *, now: float | None = None) -> str:
    """Short-lived token tying a media stream to the call webhook Twilio signed."""
    exp = int((now or time.time()) + ttl_s)
    sig = hmac.new(secret.encode(), f"{call_sid}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{exp}.{sig}"


def stream_token_valid(token: str, call_sid: str, secret: str, *, now: float | None = None) -> bool:
    try:
        exp_s, sig = token.split(".", 1)
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < (now or time.time()):
        return False
    good = hmac.new(secret.encode(), f"{call_sid}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(good, sig)
