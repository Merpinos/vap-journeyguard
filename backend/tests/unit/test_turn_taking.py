"""When the caller has finished their turn: pauses to think, numbers said in parts, late segments, barge-in.

The TurnTaker runs with a fake speech-to-text (segment id -> words) and a fake receptionist that records each turn
it is asked to answer. Most tests use short timings; the thinking-pause test uses the real defaults.
"""

import asyncio
import time

import pytest

from app.voice_agent.phone_numbers import PhoneCapture, capture_phone
from app.voice_agent.turn_taking import Heard, TurnContext, TurnPolicy, TurnTaker, assess_turn

FAST = TurnPolicy(
    complete_silence_s=0.15, incomplete_silence_s=0.4, phone_silence_s=0.6, segment_wait_s=1.0,
    default_end_silence_s=0.0,
)


class Call:
    """One call's TurnTaker, the frames it sent, and the turns it asked the receptionist to answer."""

    def __init__(self, policy: TurnPolicy = FAST, *, reply_after: float = 0.05, speak_for: float = 0.05,
                 can_replace=lambda turn_id: True, context: TurnContext | None = None, ack: bool = False) -> None:
        self.sent: list[dict] = []
        self.requests = []
        self.cancelled: list[str] = []
        self.words: dict[str, str] = {}
        self.reply_after = reply_after
        self.speak_for = speak_for
        self.ack = ack
        self.turns = TurnTaker(
            transcribe=self._transcribe, run_turn=self._run_turn, send=self._send, announce=self._announce,
            context=lambda: context or TurnContext(), can_replace=can_replace, policy=policy,
        )
        self.turns.start()

    async def _transcribe(self, audio: str, language: str | None) -> Heard:
        await asyncio.sleep(0.01)
        text = self.words[audio]
        return Heard(text, 7.0) if text else Heard("", 7.0, "noise_or_silence")

    async def _run_turn(self, req):
        self.requests.append(req)
        try:
            yield {"type": "state", "state": "thinking", "turn_id": req.turn_id}
            if self.ack:
                yield {"type": "tts.chunk", "turn_id": req.turn_id, "seq": -1, "acknowledgement": True}
            await asyncio.sleep(self.reply_after)  # the model and tools
            yield {"type": "reply.text", "turn_id": req.turn_id, "reply_text": f"reply to: {req.utterance}"}
            await asyncio.sleep(self.speak_for)  # speech being synthesised and sent
            yield {"type": "turn.complete", "turn_id": req.turn_id}
        except (asyncio.CancelledError, GeneratorExit):  # stopped while working, or closed while its reply was held
            self.cancelled.append(req.turn_id)
            raise

    async def _send(self, ev: dict) -> None:
        self.sent.append(ev)

    async def _announce(self, turn_id: str, heard: str, language: str | None) -> None:
        self.sent.append({"type": "stt.final", "turn_id": turn_id, "transcript": heard})

    def say(self, segment_id: str, words: str, *, end_silence: float = 0.0) -> None:
        self.words[segment_id] = words
        self.turns.segment(turn_id=segment_id, audio_b64=segment_id, end_silence_s=end_silence)

    def of(self, kind: str) -> list[dict]:
        return [e for e in self.sent if e["type"] == kind]

    async def until(self, check, timeout: float = 3.0) -> None:
        end = time.monotonic() + timeout
        while not check():
            if time.monotonic() > end:
                raise AssertionError(f"timed out; sent={self.sent}")
            await asyncio.sleep(0.01)

    async def done(self) -> None:
        await self.turns.stop()


# -- Deciding whether a turn is finished ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "complete"),
    [
        ("My preferred appointment time is...", False),  # Test 7
        ("I would like the 4 PM appointment tomorrow.", True),  # Test 8
        ("I would like the 4 PM slot.", True),
        ("My mobile number is", False),
        ("Can I come tomorrow at", False),
        ("Uh yes, I would like that slot and also my name is", False),
        ("I want to see a cardiologist and", False),
        ("What are the OPD timings?", True),
        ("Thank you", True),
        ("um", False),
        ("mera naam", False),
        ("मेरा नाम", False),
        ("मुझे कल डॉक्टर से मिलना है", True),
    ],
)
def test_finished_and_unfinished_sentences(said: str, complete: bool):
    decision = assess_turn(said)
    assert decision.complete is complete, decision
    policy = TurnPolicy()
    assert decision.silence_s == (policy.complete_silence_s if complete else policy.incomplete_silence_s)


def test_a_number_said_part_way_waits_longest():
    d = assess_turn("My number is nine eight seven six five")
    assert (d.complete, d.silence_s, d.reason) == (False, 5.0, "phone_number_in_progress:5")
    # Vaani asked for the number and the caller is giving the rest of it.
    d = assess_turn("four three", TurnContext(collecting_phone=True, phone_digits=5))
    assert not d.complete and d.reason == "phone_number_in_progress:7"
    # All ten digits, or digits that are a time, end the turn normally.
    assert assess_turn("My number is nine eight seven six five four three two one zero").complete
    assert assess_turn("Can I come at 4 pm").complete


def test_short_pauses_never_end_a_turn():
    policy = TurnPolicy()
    assert policy.complete_silence_s > 1.5  # 0 to 1.5 s: always keep listening
    assert 3.0 <= policy.incomplete_silence_s <= 4.0  # unfinished: 3 to 4 s before the turn is evaluated as over


# -- Test 6 to 10 -------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_6_a_two_second_thinking_pause_mid_sentence_is_not_interrupted():
    call = Call(TurnPolicy())  # the real timings
    call.say("s1", "I'd like to see the cardiologist and my name is", end_silence=1.0)
    await asyncio.sleep(2.0)  # the caller thinks: 1 s of silence before the segment was sent, then 2 s more
    assert call.requests == [] and not call.of("reply.text")
    assert call.of("state")[-1] == {"type": "state", "state": "listening", "pause": True, "turn_id": "s1"}
    call.say("s2", "Rahul Verma.", end_silence=1.0)
    await call.until(lambda: call.of("turn.complete"))
    assert [r.utterance for r in call.requests] == ["I'd like to see the cardiologist and my name is Rahul Verma."]
    assert len(call.of("reply.text")) == 1
    await call.done()


@pytest.mark.asyncio
async def test_6b_a_pause_after_a_full_sentence_holds_the_reply_and_answers_both_parts():
    # Vaani starts working after a finished sentence, but the caller carries on before she speaks: her reply is
    # held, dropped, and both parts are answered together. The caller is never talked over.
    call = Call(reply_after=0.4)
    call.say("s1", "I want to book an appointment with the cardiologist.")
    await call.until(lambda: call.requests)
    call.turns.speech_started()
    await asyncio.sleep(0.5)  # longer than the reply takes: it is ready, and held
    assert not call.of("reply.text")
    call.say("s2", "Tomorrow morning if possible.")
    await call.until(lambda: call.of("turn.complete"))
    assert call.cancelled == ["s1"]
    last = call.requests[-1]
    assert last.utterance == "I want to book an appointment with the cardiologist. Tomorrow morning if possible."
    assert last.replaces_unfinished and last.turn_id == "s1" and last.segments == 2
    assert last.parts == ("I want to book an appointment with the cardiologist.", "Tomorrow morning if possible.")
    assert [e["reply_text"] for e in call.of("reply.text")] == [f"reply to: {last.utterance}"]
    await call.done()


@pytest.mark.asyncio
async def test_7_an_unfinished_sentence_keeps_listening():
    call = Call()
    call.say("s1", "My preferred appointment time is...")
    await asyncio.sleep(0.25)  # past a finished sentence's pause, inside an unfinished one's
    assert call.requests == []
    call.say("s2", "4 PM tomorrow.")
    await call.until(lambda: call.of("turn.complete"))
    assert [r.utterance for r in call.requests] == ["My preferred appointment time is... 4 PM tomorrow."]
    await call.done()


@pytest.mark.asyncio
async def test_8_a_finished_sentence_is_answered_after_a_short_pause():
    call = Call()
    started = time.monotonic()
    call.say("s1", "I would like the 4 PM appointment tomorrow.")
    await call.until(lambda: call.requests)
    waited = time.monotonic() - started
    assert FAST.complete_silence_s <= waited < FAST.incomplete_silence_s
    await call.until(lambda: call.of("turn.complete"))
    assert len(call.of("reply.text")) == 1
    await call.done()


@pytest.mark.asyncio
async def test_9_a_number_with_a_pause_in_it_is_one_number():
    call = Call()
    call.say("s1", "My number is nine eight seven six five.")
    await asyncio.sleep(0.45)  # past an unfinished sentence's pause, inside a part-said number's
    assert call.requests == []
    call.say("s2", "Four three two one zero.")
    await call.until(lambda: call.of("turn.complete"))
    (turn,) = call.requests
    assert turn.utterance == "My number is nine eight seven six five. Four three two one zero."
    out = capture_phone(PhoneCapture(), turn.utterance)
    assert (out.kind, out.digits) == ("confirm", "9876543210")  # said in two parts: read back first
    await call.done()


@pytest.mark.asyncio
async def test_10_many_segments_get_one_reply_and_one_transcript_line():
    call = Call()
    call.say("s1", "I want to")
    call.say("s2", "book an appointment with")
    call.say("s2", "book an appointment with")  # sent twice: counted once
    call.say("s3", "Dr. Arjun Patel tomorrow at 11 am.")
    await call.until(lambda: call.of("turn.complete"))
    await asyncio.sleep(0.3)
    assert len(call.requests) == 1 and len(call.of("reply.text")) == 1
    assert call.requests[0].utterance == "I want to book an appointment with Dr. Arjun Patel tomorrow at 11 am."
    lines = call.of("stt.final")
    assert {e["turn_id"] for e in lines} == {"s1"}  # one growing line on screen
    assert lines[-1]["transcript"] == call.requests[0].utterance
    await call.done()


# -- Barge-in, records already changed, noise ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_barge_in_over_the_reply_stops_it():
    call = Call(reply_after=0.01, speak_for=1.0)
    call.say("s1", "What are the OPD timings?")
    await call.until(lambda: call.of("reply.text"))
    await call.turns.interrupt()
    await call.until(lambda: call.of("interrupted"))
    assert call.of("interrupted")[0]["turn_id"] == "s1" and not call.of("turn.complete")
    await call.done()


@pytest.mark.asyncio
async def test_barge_in_over_the_acknowledgement_holds_the_reply_for_what_comes_next():
    call = Call(reply_after=0.3, ack=True)
    call.say("s1", "I need an appointment.")
    await call.until(lambda: call.of("tts.chunk"))
    await call.turns.interrupt()  # talked over "one moment"
    call.say("s2", "With the dermatologist.")
    await call.until(lambda: call.of("turn.complete"))
    assert not call.of("interrupted")
    assert [e["reply_text"] for e in call.of("reply.text")] == ["reply to: I need an appointment. With the dermatologist."]
    await call.done()


@pytest.mark.asyncio
async def test_a_reply_that_changed_a_record_is_never_dropped():
    call = Call(reply_after=0.3, can_replace=lambda turn_id: False)  # e.g. the booking tool already ran
    call.say("s1", "Book the 11 am slot.")
    await call.until(lambda: call.requests)
    call.turns.speech_started()
    call.say("s2", "And what should I bring?")
    await call.until(lambda: len(call.of("turn.complete")) == 2)
    assert call.cancelled == []
    assert [e["turn_id"] for e in call.of("reply.text")] == ["s1", "s2"]
    await call.done()


@pytest.mark.asyncio
async def test_a_held_reply_goes_out_when_no_speech_follows():
    call = Call(reply_after=0.1)
    call.say("s1", "What are the visiting hours?")
    await call.until(lambda: call.requests)
    call.turns.speech_started()
    call.turns.speech_dropped()  # a cough: too short to send
    await call.until(lambda: call.of("turn.complete"))
    assert len(call.of("reply.text")) == 1
    await call.done()


@pytest.mark.asyncio
async def test_noise_does_not_start_a_turn_or_drop_one():
    call = Call()
    call.say("n1", "")
    await asyncio.sleep(0.3)
    assert call.requests == [] and call.of("turn.ignored")[0]["reason"] == "noise_or_silence"
    call.say("s1", "My mobile number is")
    call.say("n2", "")
    call.say("s2", "nine eight seven six five four three two one zero.")
    await call.until(lambda: call.of("turn.complete"))
    assert [r.utterance for r in call.requests] == ["My mobile number is nine eight seven six five four three two one zero."]
    await call.done()


@pytest.mark.asyncio
async def test_hanging_up_stops_the_turn():
    call = Call(reply_after=1.0)
    call.say("s1", "Hello?")
    await call.until(lambda: call.requests)
    await call.turns.stop()
    assert call.cancelled == ["s1"] and not call.of("reply.text")
