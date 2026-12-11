"""When has the caller finished their turn?

The caller's browser (or the phone line) cuts their speech into segments at short silences and sends each one.
Before this module every segment was a complete turn: a caller who paused for a second to think ("I'd like that
slot and my name is...") got an answer to half a sentence, and when they carried on, the half-finished reply was
cancelled and only the second half was heard. A mobile number said in two breaths lost its first digits.

Now each call has a TurnTaker. It transcribes segments as they arrive and joins them into one turn, and decides
when the turn is over from both silence and what was said:

    LISTENING       the caller is speaking (the client reported speech starting) or may carry on
    PAUSE_DETECTED  a segment ended; Vaani waits, longer when the sentence is clearly unfinished
                    ("my number is...", "at...") or a mobile number is part-way through
    PROCESSING      the turn is final and one reply is being worked out
    SPEAKING        the reply is being sent

If the caller starts speaking again after the turn was finalized but before Vaani has said anything, her reply is
held back. When their next segment arrives the unfinished reply is dropped and the two parts are answered together
as one turn, unless the reply had already changed a record (a booking, a registration), in which case it is let
through and the new part becomes the next turn. Nothing the caller said is discarded, and one turn gets one reply.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.voice_agent.phone_numbers import PHONE_CUE_RE, digit_runs

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------------------------------------------
# Deciding whether what was said so far is a finished turn
# ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TurnPolicy:
    """Silences, in seconds, counted from the moment the caller stopped speaking. Starting values for Smallest
    Pulse (batch STT per segment) and the browsers' own voice detection; tune them per provider."""

    complete_silence_s: float = 1.6  # a finished sentence: pauses shorter than this never end a turn
    incomplete_silence_s: float = 3.5  # an unfinished one ("my name is...", "at...")
    phone_silence_s: float = 5.0  # part-way through saying a mobile number
    segment_wait_s: float = 20.0  # the caller started speaking again: wait this long for that segment
    default_end_silence_s: float = 0.7  # how much silence older clients wait before they send a segment

    @classmethod
    def from_settings(cls) -> TurnPolicy:
        from app.journeyguard.config import settings

        return cls(
            complete_silence_s=settings.VOICE_TURN_COMPLETE_SILENCE_S,
            incomplete_silence_s=settings.VOICE_TURN_INCOMPLETE_SILENCE_S,
            phone_silence_s=settings.VOICE_TURN_PHONE_SILENCE_S,
            segment_wait_s=settings.VOICE_TURN_SEGMENT_WAIT_S,
        )


@dataclass(frozen=True)
class TurnContext:
    """What the conversation expects next, from the receptionist's side."""

    collecting_phone: bool = False  # Vaani asked for a mobile number, or the caller started saying one
    phone_digits: int = 0  # digits of that number already heard in earlier turns


@dataclass(frozen=True)
class TurnDecision:
    complete: bool
    silence_s: float  # how long the caller must stay quiet before the turn is final
    reason: str


# Sentences that stop on one of these are not finished: "my name is", "tomorrow at", "and also".
_DANGLING = frozenset({
    # English
    "a", "an", "the", "and", "or", "but", "so", "because", "cause", "to", "at", "for", "with", "of", "in", "on",
    "from", "by", "about", "into", "my", "your", "our", "his", "her", "their", "is", "are", "was", "were", "am",
    "be", "been", "will", "would", "could", "can", "should", "shall", "i", "i'm", "im", "we", "we're", "it's",
    "that", "which", "who", "if", "then", "also", "than", "as", "number", "name", "called", "around", "near",
    "till", "until", "before", "after", "between", "want", "need", "like", "prefer", "preferred", "say",
    # Hinglish
    "aur", "ya", "lekin", "par", "toh", "ki", "ka", "ke", "ko", "mein", "se", "mera", "meri", "mere", "naam",
    "kyunki", "agar", "phir", "jo",
    # Hindi
    "और", "या", "लेकिन", "पर", "तो", "कि", "का", "की", "के", "को", "में", "से", "मेरा", "मेरी", "मेरे", "नाम",
    "नंबर", "नम्बर", "क्योंकि", "अगर", "फिर", "जो",
})
_HESITATIONS = frozenset({"uh", "um", "umm", "hmm", "hm", "er", "erm", "ah", "matlab", "woh", "वो", "मतलब", "अं"})
_WORD_RE = re.compile(r"[0-9]+|[a-z]+(?:'[a-z]+)?|[ऀ-ॣ०-ॿ]+")
_TRAILING_MARKS = ("...", "…", "-", "–", "—", ",")


def assess_turn(text: str, ctx: TurnContext | None = None, policy: TurnPolicy | None = None) -> TurnDecision:
    """Is this a finished turn, and how much silence should end it?"""
    ctx = ctx or TurnContext()
    policy = policy or TurnPolicy()
    body = (text or "").strip()
    if not body:
        return TurnDecision(True, policy.complete_silence_s, "empty")
    matches = list(_WORD_RE.finditer(body.lower().replace("।", " ")))
    if not matches:
        return TurnDecision(True, policy.complete_silence_s, "no_words")
    last = matches[-1].group(0)

    # Part-way through a mobile number: the next digits are probably coming.
    runs = [r for r in digit_runs(body) if not r.ambiguous_only]
    if runs and runs[-1].end >= matches[-1].end():
        heard = ctx.phone_digits + len(runs[-1].digits)
        if (ctx.collecting_phone or PHONE_CUE_RE.search(body)) and 0 < heard < 10:
            return TurnDecision(False, policy.phone_silence_s, f"phone_number_in_progress:{heard}")
    if body.endswith("?"):
        return TurnDecision(True, policy.complete_silence_s, "question")
    if body.endswith(_TRAILING_MARKS):
        return TurnDecision(False, policy.incomplete_silence_s, "trailing_pause_mark")
    if last in _HESITATIONS:
        return TurnDecision(False, policy.incomplete_silence_s, "hesitation")
    if last in _DANGLING:
        return TurnDecision(False, policy.incomplete_silence_s, f"unfinished:{last}")
    return TurnDecision(True, policy.complete_silence_s, "complete")


# ---------------------------------------------------------------------------------------------------------------
# One per call: segments in, one reply per finished turn out
# ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Heard:
    """A transcribed segment. `ignored` is set for noise or silence ("noise_or_silence")."""

    text: str
    stt_ms: float = 0.0
    ignored: str | None = None


@dataclass(frozen=True)
class TurnRequest:
    """A finished turn, ready for the receptionist."""

    turn_id: str
    utterance: str
    language_hint: str | None
    stt_ms: float
    segments: int
    replaces_unfinished: bool  # it includes a turn whose reply was dropped before the caller heard it
    parts: tuple[str, ...] = ()  # what each segment said, in order (utterance is these joined)


@dataclass
class _Segment:
    turn_id: str
    audio_b64: str | None
    text: str | None
    language_hint: str | None
    end_silence_s: float | None
    typed: bool
    received_at: float = field(default_factory=time.monotonic)


Transcribe = Callable[[str, str | None], Awaitable[Heard]]
RunTurn = Callable[[TurnRequest], AsyncIterator[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]
Announce = Callable[[str, str, str | None], Awaitable[None]]  # (turn_id, everything heard so far, language)
CanReplace = Callable[[str], bool]  # may this unanswered turn be dropped and answered again with more?


class TurnTaker:
    """Joins a caller's segments into turns and runs one reply per turn (see the module docstring).

    A turn is known to the client by the id of its first segment: each new segment re-announces everything heard
    in the turn so far under that id (one transcript line, growing), and the reply carries the same id."""

    def __init__(
        self,
        *,
        transcribe: Transcribe,
        run_turn: RunTurn,
        send: Send,
        announce: Announce,
        context: Callable[[], TurnContext],
        can_replace: CanReplace,
        policy: TurnPolicy | None = None,
        label: str = "",
    ) -> None:
        self.transcribe = transcribe
        self.run_turn = run_turn
        self.send = send
        self.announce = announce
        self.context = context
        self.can_replace = can_replace
        self.policy = policy or TurnPolicy()
        self.label = label
        self._inbox: asyncio.Queue[tuple[str, _Segment | None]] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self._active: asyncio.Task[None] | None = None
        self._active_req: TurnRequest | None = None
        self._active_replied = False
        self._cancel_reasons: dict[asyncio.Task[None], str] = {}
        self._gate = asyncio.Event()  # cleared: the active turn's reply is held while the caller speaks
        self._gate.set()
        self._pending: list[str] = []
        self._pending_turn_id = ""
        self._pending_lang: str | None = None
        self._pending_stt_ms = 0.0
        self._pending_segments = 0
        self._pending_replaces = False
        self._deadline: float | None = None
        self._caller_speaking = False
        self._speaking_deadline = 0.0
        self._seen: deque[str] = deque(maxlen=64)
        self.turns_run = 0

    # -- called from the socket loop; never blocks ------------------------------------------------------------

    def start(self) -> None:
        if self._worker is None:
            self._worker = asyncio.create_task(self._run())

    def speech_started(self) -> None:
        self._inbox.put_nowait(("speech.start", None))

    def speech_dropped(self) -> None:
        """The client heard a sound but kept no segment (too short): stop waiting for one."""
        self._inbox.put_nowait(("speech.end", None))

    def segment(
        self,
        *,
        turn_id: str,
        audio_b64: str | None = None,
        text: str | None = None,
        language_hint: str | None = None,
        end_silence_s: float | None = None,
        typed: bool = False,
    ) -> None:
        self._inbox.put_nowait(("segment", _Segment(turn_id, audio_b64, text, language_hint, end_silence_s, typed)))

    @property
    def busy(self) -> bool:
        """A turn is being assembled or answered."""
        return bool(self._pending) or (self._active is not None and not self._active.done())

    async def interrupt(self) -> None:
        """The caller talked over Vaani (barge-in). Over her reply, it stops at once. Over only the short
        acknowledgement ("one moment"), the reply is held: the caller is still finishing their turn, and what
        they add is answered together with it."""
        self._inbox.put_nowait(("interrupt", None))

    async def stop(self) -> None:
        """The call is over or the front desk took it: stop everything."""
        self._pending.clear()
        if self._worker is not None and not self._worker.done():
            self._worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker
        await self._cancel_active("stopped")

    # -- the worker ------------------------------------------------------------------------------------------

    async def _run(self) -> None:
        while True:
            timeout = self._timeout()
            try:
                if timeout is None:
                    kind, seg = await self._inbox.get()
                else:
                    kind, seg = await asyncio.wait_for(self._inbox.get(), timeout)
            except TimeoutError:
                if self._caller_speaking and time.monotonic() >= self._speaking_deadline:
                    self._log("segment_never_came", waited_s=self.policy.segment_wait_s)
                    self._caller_speaking = False
                    if not self._pending:
                        self._release("no_segment")
                if not self._caller_speaking:
                    await self._finalize("silence")
                continue
            try:
                if kind == "speech.start":
                    self._on_speech_start()
                elif kind == "speech.end":
                    self._caller_speaking = False
                    if not self._pending:
                        self._release("speech_too_short")
                elif kind == "interrupt":
                    await self._on_interrupt()
                elif kind == "segment" and seg is not None:
                    await self._on_segment(seg)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("turn assembly failed%s", self._tag(), exc_info=True)

    def _timeout(self) -> float | None:
        now = time.monotonic()
        waits: list[float] = []
        if self._caller_speaking:
            waits.append(self._speaking_deadline - now)
        elif self._pending and self._deadline is not None:
            waits.append(self._deadline - now)
        return max(0.0, min(waits)) if waits else None

    def _unanswered(self) -> bool:
        return self._active is not None and not self._active.done() and not self._active_replied

    def _release(self, why: str) -> None:
        if not self._gate.is_set():
            self._gate.set()
            self._log("reply_released", why=why)

    def _on_speech_start(self) -> None:
        self._caller_speaking = True
        self._speaking_deadline = time.monotonic() + self.policy.segment_wait_s
        req = self._active_req
        if self._unanswered() and req is not None and self.can_replace(req.turn_id):
            self._gate.clear()  # hold Vaani's reply: the caller may be finishing what they were saying
            self._log("reply_held", state="LISTENING", turn_id=req.turn_id)
        else:
            self._log("caller_speaking", state="LISTENING")

    async def _on_interrupt(self) -> None:
        if self._unanswered():
            self._on_speech_start()  # over the acknowledgement only: hold, do not drop, the reply
            return
        await self._cancel_active("barge_in")
        self._caller_speaking = True  # their words are on the way: do not end a turn they are adding to
        self._speaking_deadline = time.monotonic() + self.policy.segment_wait_s

    async def _on_segment(self, seg: _Segment) -> None:
        self._caller_speaking = False
        if seg.turn_id in self._seen:
            self._log("duplicate_segment_ignored", turn_id=seg.turn_id)
            return
        self._seen.append(seg.turn_id)

        if seg.text is not None:
            heard = Heard(seg.text.strip())
        else:
            try:
                heard = await self.transcribe(seg.audio_b64 or "", seg.language_hint)
            except Exception as exc:
                logger.warning("speech-to-text failed%s", self._tag(), exc_info=True)
                await self.send({"type": "error", "turn_id": seg.turn_id, "message": str(exc)})
                heard = Heard("", ignored="stt_failed")
        if heard.ignored or not heard.text:
            self._log("segment_ignored", turn_id=seg.turn_id, reason=heard.ignored or "empty", stt_ms=heard.stt_ms)
            if not self._pending:
                self._release("noise")
                if heard.ignored != "stt_failed":
                    await self.send({"type": "turn.ignored", "turn_id": seg.turn_id, "reason": heard.ignored or "empty"})
                if not self._unanswered():
                    await self.send({"type": "state", "state": "listening"})
            return

        # More speech after the turn was finalized, before Vaani said anything: answer both parts together.
        req = self._active_req
        if self._unanswered() and req is not None:
            if self.can_replace(req.turn_id):
                await self._cancel_active("merged")
                self._pending = [*(req.parts or (req.utterance,)), *self._pending]
                self._pending_turn_id = req.turn_id
                self._pending_lang = self._pending_lang or req.language_hint
                self._pending_stt_ms += req.stt_ms
                self._pending_segments += req.segments
                self._pending_replaces = True
                self._log("late_segment_merged", turn_id=seg.turn_id, into=req.turn_id)
            else:
                self._release("record_changed")  # it already changed a record: its reply plays, this is next
                self._log("late_segment_queued", turn_id=seg.turn_id, after=req.turn_id)

        if not self._pending:
            self._pending_turn_id = seg.turn_id
        self._pending.append(heard.text)
        self._pending_lang = seg.language_hint or self._pending_lang
        self._pending_stt_ms += heard.stt_ms
        self._pending_segments += 1
        so_far = " ".join(self._pending)
        await self.announce(self._pending_turn_id, so_far, self._pending_lang)
        if seg.typed:
            await self._finalize("typed")
            return

        decision = assess_turn(so_far, self.context(), self.policy)
        end_silence = seg.end_silence_s if seg.end_silence_s is not None else self.policy.default_end_silence_s
        speech_ended = seg.received_at - end_silence
        self._deadline = speech_ended + decision.silence_s
        self._log(
            "segment",
            state="PAUSE_DETECTED",
            turn_id=self._pending_turn_id,
            segment=seg.turn_id,
            segments=self._pending_segments,
            chars=len(so_far),
            stt_ms=heard.stt_ms,
            complete=decision.complete,
            reason=decision.reason,
            wait_s=round(max(0.0, self._deadline - time.monotonic()), 2),
        )
        if not decision.complete:
            await self.send({"type": "state", "state": "listening", "pause": True, "turn_id": self._pending_turn_id})

    async def _finalize(self, why: str) -> None:
        if not self._pending:
            return
        req = TurnRequest(
            turn_id=self._pending_turn_id,
            utterance=" ".join(p for p in self._pending if p),
            language_hint=self._pending_lang,
            stt_ms=round(self._pending_stt_ms, 2),
            segments=self._pending_segments,
            replaces_unfinished=self._pending_replaces,
            parts=tuple(p for p in self._pending if p),
        )
        self._pending = []
        self._pending_stt_ms = 0.0
        self._pending_segments = 0
        self._pending_replaces = False
        self._deadline = None

        self._gate.set()
        if self._active is not None and not self._active.done():
            if self._active_replied:
                await self._cancel_active("superseded")  # Vaani was speaking; the caller has moved on
            else:
                await self._active_done()  # it changed a record: its reply goes out before the next turn starts
        self._active_replied = False
        self._active_req = req
        self.turns_run += 1
        self._log(
            "finalized",
            state="PROCESSING",
            turn_id=req.turn_id,
            why=why,
            segments=req.segments,
            chars=len(req.utterance),
            replaces_unfinished=req.replaces_unfinished,
        )
        self._active = asyncio.create_task(self._drive(req))

    async def _drive(self, req: TurnRequest) -> None:
        task = asyncio.current_task()
        events = self.run_turn(req)
        stopped_for = ""
        try:
            async for ev in events:
                if not self._gate.is_set():
                    await self._gate.wait()
                if ev.get("type") == "reply.text":
                    self._active_replied = True
                    self._log("replying", state="SPEAKING", turn_id=req.turn_id)
                await self.send(ev)
        except asyncio.CancelledError:
            stopped_for = self._cancel_reasons.pop(task, "") if task is not None else ""
            if stopped_for == "barge_in":
                await self.send({"type": "interrupted", "turn_id": req.turn_id})
            raise
        except Exception as exc:
            logger.warning("voice turn failed%s", self._tag(), exc_info=True)
            await self.send({"type": "error", "turn_id": req.turn_id, "message": str(exc)})
        finally:
            if task is not None:
                self._cancel_reasons.pop(task, None)
            # A dropped turn stops where it was (often a held reply): close it now, so its own clean-up runs (the
            # receptionist stops working on it, its connections close) rather than whenever it is collected.
            aclose = getattr(events, "aclose", None)
            if aclose is not None:
                with contextlib.suppress(Exception):
                    await aclose()
            if stopped_for != "merged" and not self._pending:  # merged: the caller is mid-turn, still talking
                await self.send({"type": "state", "state": "listening"})

    async def _cancel_active(self, reason: str) -> bool:
        task = self._active
        if task is None or task.done():
            if reason == "barge_in":
                await self.send({"type": "interrupted"})
                await self.send({"type": "state", "state": "listening"})
            return False
        self._cancel_reasons[task] = reason
        self._gate.set()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._log("reply_cancelled", reason=reason)
        return True

    async def _active_done(self) -> None:
        task = self._active
        if task is not None and not task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _tag(self) -> str:
        return f" [{self.label}]" if self.label else ""

    def _log(self, event: str, **fields_: Any) -> None:
        detail = " ".join(f"{k}={v}" for k, v in fields_.items())
        logger.info("turn.%s%s %s", event, self._tag(), detail)
