"""Spoken phone numbers: what the speech-to-text heard, turned into digits, and a caller's mobile number collected
across pauses and turns.

Smallest Pulse writes digits the way they were spoken: "nine eight seven six five", "9876543210", or, for a caller
speaking Hindi, "नौ आठ" or "9876543210।". The receptionist used to look for numerals only, so a number said as
words never reached the registration API, and those words also slipped past redaction into the model's context.

Everything here is pure (no network, no database) so it can be tested on its own. Digits are never invented: a
word only becomes a digit when it is a digit word, and a number is only used once the caller has said all ten
digits (read back first when how it was heard leaves room for doubt).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------------------------------------
# Words for digits
# ---------------------------------------------------------------------------------------------------------------

# English, Hindi in Devanagari, Hinglish in Latin letters, and English digit words as the Hindi speech-to-text
# spells them ("नाइन" for nine).
_UNITS: dict[str, str] = {
    # English
    "zero": "0", "oh": "0", "o": "0", "nil": "0", "naught": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
    # Hinglish
    "shunya": "0", "shoonya": "0", "sunya": "0", "shunye": "0",
    "ek": "1", "do": "2", "teen": "3", "tin": "3", "char": "4", "chaar": "4",
    "paanch": "5", "panch": "5", "paach": "5", "pach": "5",
    "chhe": "6", "chhah": "6", "chhai": "6", "cheh": "6", "chah": "6", "che": "6", "chhey": "6",
    "saat": "7", "sat": "7", "aath": "8", "aat": "8", "ath": "8", "nau": "9", "nao": "9",
    # Hindi
    "शून्य": "0", "शुन्य": "0", "सुन्य": "0", "ज़ीरो": "0", "जीरो": "0", "ओ": "0",
    "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पाँच": "5", "पांच": "5", "पाच": "5",
    "छह": "6", "छः": "6", "छ:": "6", "छे": "6", "छै": "6", "छ": "6", "सात": "7", "आठ": "8", "नौ": "9",
    # English digit words in Devanagari
    "वन": "1", "टू": "2", "थ्री": "3", "थ्रि": "3", "फोर": "4", "फ़ोर": "4", "फाइव": "5", "फ़ाइव": "5", "फाईव": "5",
    "सिक्स": "6", "सेवन": "7", "एट": "8", "एइट": "8", "ऐट": "8", "नाइन": "9", "नाईन": "9",
}
# Everyday words that are also digit words. They count only next to an unambiguous digit ("do you have" is not a
# 2, but "nine do five" is), so a stray "do" or "teen" can never put a digit into a number on its own.
_AMBIGUOUS = frozenset({
    "o", "oh", "do", "sat", "teen", "tin", "char", "che", "chah", "ath", "aat", "pach", "nao", "ek",
    "ओ", "वन", "एक", "छ",
})
_TEENS: dict[str, str] = {
    "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15",
    "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19",
}
_TENS: dict[str, str] = {
    "twenty": "2", "thirty": "3", "forty": "4", "fourty": "4", "fifty": "5", "sixty": "6",
    "seventy": "7", "eighty": "8", "ninety": "9",
}
_REPEAT: dict[str, int] = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3}
_HUNDRED = frozenset({"hundred", "हंड्रेड"})
# Hesitations that may sit between digits without ending the number.
_FILLERS = frozenset({"uh", "um", "umm", "hmm", "hm", "er", "erm", "ah", "aa", "matlab", "अं", "उम्म", "मतलब"})

# Words right after a short run of digits that make it a time, a date, an amount or a count, not a phone number.
_NOT_A_PHONE_AFTER = frozenset({
    "am", "pm", "a", "p", "clock", "o'clock", "oclock", "baje", "बजे", "बजकर", "th", "st", "nd", "rd",
    "minute", "minutes", "min", "mins", "hour", "hours", "hrs", "day", "days", "week", "weeks", "month", "months",
    "year", "years", "rupees", "rs", "kg", "percent", "दिन", "साल", "मिनट", "घंटे", "रुपये",
    "digit", "digits", "अंक", "अंकों", "डिजिट",  # a count of digits ("the remaining 5 digits"), not digits of a number
})
# Words right before a short run of digits that make it a time, a place or a slot.
_NOT_A_PHONE_BEFORE = frozenset({
    "at", "around", "by", "till", "until", "before", "after", "between", "from", "on", "dated", "date",
    "room", "floor", "wing", "ward", "bed", "opd", "slot", "token", "age", "aged", "doc", "doctor",
})
# A run this long is a phone number whatever words surround it.
_ALWAYS_A_PHONE = 7

_TOKEN_RE = re.compile(r"[0-9]+|[a-z]+(?:'[a-z]+)?|[ऀ-ॣ०-ॿ]+:?")
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

PHONE_CUE_RE = re.compile(
    r"\b(mobile|phone|number|contact|cell|whatsapp|no\.)\b|नंबर|नम्बर|मोबाइल|फोन|फ़ोन",
    re.IGNORECASE,
)
# Vaani's reply asked the caller for their number.
ASKED_FOR_NUMBER_RE = re.compile(
    r"\b(mobile|phone|contact|registered|10[- ]digit|ten[- ]digit)\b[^.?!]{0,30}\bnumbers?\b"
    r"|\bnumbers?\b[^.?!]{0,30}\b(registered|mobile|phone)\b"
    r"|\b(remaining|last)\b[^.?!]{0,12}\bdigits?\b|\bdigits?\b[^.?!]{0,20}\bagain\b"
    r"|नंबर|नम्बर|अंक",
    re.IGNORECASE,
)
# The end of a word, in English and in Hindi. Python's `\b` cannot be used after a Hindi word: the vowel signs and
# nasal marks most words end with (the "ँ" of "हाँ", the "ी" of "सही", the "्" inside "बिल्कुल") are not word
# characters to `re`, so "हाँ\b" never matches. That is why every Hindi "yes" to a read-back number was ignored and
# the number thrown away. Devanagari punctuation (the danda "।") does end a word.
_WORD_END = r"(?![\w\u0900-\u0963\u0971-\u097f])"
_WORD_START = r"(?<![\w\u0900-\u0963\u0971-\u097f])"
# Hesitations the speech-to-text writes before an answer ("अः हाँ", "uh yes").
_LEAD = (
    r"^\W*(?:(?:uh+|um+|umm+|hmm+|hm|ah+|aa+|er|erm|oh|अः|अ|आ|अं|उम्म?|हम्म?|ओह)" + _WORD_END + r"\W*)*"
)
_YES_WORDS = (
    r"yes|yeah|yep|yup|ya|yah|haan+|haa|han|ha|ji|correct|right|sahi|bilkul|ok|okay|okk|confirm(?:ed)?|perfect|"
    r"exactly|sure|theek|thik|"
    r"हाँ|हां|हा|हाँजी|हांजी|जी|सही|बिल्कुल|बिलकुल|ठीक|यस|येस|ओके|ओक|करेक्ट|राइट|परफेक्ट|कन्फर्म"
)
_NO_WORDS = (
    r"no|nope|nah|nahi|nahin|nai|na|wrong|incorrect|not\s+(?:right|correct)|galat|"
    r"नहीं|नही|ना|गलत|ग़लत|नो|रॉन्ग"
)
_YES_RE = re.compile(_LEAD + r"(?:" + _YES_WORDS + r")" + _WORD_END, re.IGNORECASE)
# "जी नहीं" / "ji nahi" is a polite no.
_NO_RE = re.compile(_LEAD + r"(?:(?:जी|ji)\s+)?(?:" + _NO_WORDS + r")" + _WORD_END, re.IGNORECASE)
# "It is right", said anywhere in the answer: "मेरा ये number सही है", "haan ji, bilkul sahi hai".
_AFFIRMED_RE = re.compile(
    _WORD_START + r"(?:सही|ठीक)\s+(?:है|हैं|था)" + _WORD_END
    + r"|\b(?:sahi|theek|thik|correct|right)\s+(?:hai|he|h)\b"
    + r"|\b(?:that'?s|that\s+is|it'?s|it\s+is|is)\s+(?:right|correct)\b",
    re.IGNORECASE,
)
# A "no", or a correction, anywhere in the answer: a "yes" with one of these is not a clear yes.
_HEDGE_RE = re.compile(
    r"\b(?:no|not|nope|wrong|incorrect|galat|nahi|nahin|but|lekin|magar|except|change)\b"
    + r"|" + _WORD_START + r"(?:नहीं|नही|गलत|ग़लत|लेकिन|मगर|बदल)",
    re.IGNORECASE,
)
# A read-back is said again at most this many times for an answer that is not a clear yes or no.
_MAX_CONFIRM_REPEATS = 2


def confirmation_answer(text: str) -> str | None:
    """The caller's answer to "I heard 9 8 7 6 5, 4 3 2 1 0. Is that correct?": "yes", "no", "unclear" (a yes
    together with a no or a correction), or None when they said something else. English, Hindi and Hinglish."""
    said = text or ""
    starts_yes = bool(_YES_RE.search(said))
    starts_no = bool(_NO_RE.search(said))
    affirmed = bool(_AFFIRMED_RE.search(said))
    hedged = bool(_HEDGE_RE.search(said))
    if starts_no:
        return "unclear" if affirmed else "no"  # "नहीं नहीं, सही है" says both
    if starts_yes or affirmed:
        return "unclear" if hedged else "yes"
    if hedged and len(said.split()) <= 6:
        return "no"  # "ये मेरा नंबर नहीं है", "that's wrong"
    return None


@dataclass(frozen=True)
class DigitRun:
    """Digits said one after another, with where they sit in the text."""

    digits: str
    start: int
    end: int
    ambiguous_only: bool  # every digit came from a word that is also an everyday word
    needs_readback: bool  # built from words that can be heard more than one way ("ninety", "double", "hundred")
    tokens: int


@dataclass(frozen=True)
class _Token:
    text: str
    start: int
    end: int


def _tokens(text: str) -> list[_Token]:
    clean = (text or "").translate(_DEVANAGARI_DIGITS).lower().replace("।", " ").replace("॥", " ")
    out: list[_Token] = []
    for m in _TOKEN_RE.finditer(clean):
        word = m.group(0)
        if word.endswith(":") and word != "छ:":  # "छ:" is six written with a colon for the visarga
            word = word[:-1]
        out.append(_Token(word, m.start(), m.end()))
    return out


def _breaks_between(text: str, a: _Token, b: _Token) -> bool:
    """A colon or a decimal point between two digits makes them a time ("10:30", "4.30"), not part of one number."""
    gap = text[a.end:b.start]
    return ":" in gap or gap == "."


def _sentence_between(text: str, a: _Token, b: _Token) -> bool:
    """The digits carry on after a sentence end: said in parts, with a pause ("one two three four. Five six")."""
    return any(mark in text[a.end:b.start] for mark in ".?!।")


def digit_runs(text: str) -> list[DigitRun]:
    """Every run of spoken or written digits in what the caller said, left to right."""
    raw = text or ""
    toks = _tokens(raw)
    runs: list[DigitRun] = []
    i = 0
    while i < len(toks):
        digits = ""
        start = end = -1
        count = 0
        unambiguous = 0
        readback = False
        last: _Token | None = None
        j = i
        while j < len(toks):
            tok = toks[j]
            word = tok.text
            if last is not None and _breaks_between(raw, last, tok):
                break
            crossed = last is not None and _sentence_between(raw, last, tok)
            piece = ""
            used = 1
            if word.isdigit():
                piece, unambiguous = word, unambiguous + 1
            elif word in _UNITS:
                piece = _UNITS[word]
                if word not in _AMBIGUOUS:
                    unambiguous += 1
                else:
                    readback = True  # "do", "oh", "sat": a digit here, but a word that can be heard two ways
                # "nine hundred eighty nine" -> 989; "four hundred" -> 400
                if j + 1 < len(toks) and toks[j + 1].text in _HUNDRED:
                    rest, rest_used = _two_digits(toks, j + 2)
                    piece, used, readback = piece + (rest or "00"), 2 + rest_used, True
            elif word in _TEENS:
                piece, unambiguous, readback = _TEENS[word], unambiguous + 1, True
            elif word in _TENS:
                piece, used = _tens(toks, j)
                unambiguous += 1
                readback = True
            elif word in _REPEAT and j + 1 < len(toks) and toks[j + 1].text in _UNITS:
                piece, used = _UNITS[toks[j + 1].text] * _REPEAT[word], 2
                unambiguous += 1
                readback = True
            elif word in _FILLERS and digits:
                j += 1
                continue
            else:
                break
            if not digits:
                start = tok.start
            readback = readback or crossed
            digits += piece
            count += used
            last = toks[j + used - 1]
            end = last.end
            j += used
        if digits:
            runs.append(DigitRun(digits, start, end, unambiguous == 0, readback, count))
            i = j
        else:
            i += 1
    return runs


def _two_digits(toks: list[_Token], j: int) -> tuple[str, int]:
    """The two-digit tail after "hundred": "eighty nine" -> 89, "five" -> 05, "twelve" -> 12."""
    if j >= len(toks):
        return "", 0
    word = toks[j].text
    if word in _TEENS:
        return _TEENS[word], 1
    if word in _TENS:
        return _tens(toks, j)
    if word in _UNITS and word not in _AMBIGUOUS:
        return "0" + _UNITS[word], 1
    return "", 0


def _tens(toks: list[_Token], j: int) -> tuple[str, int]:
    """ "ninety eight" -> 98, "ninety" -> 90."""
    tens = _TENS[toks[j].text]
    if j + 1 < len(toks) and toks[j + 1].text in _UNITS and _UNITS[toks[j + 1].text] != "0":
        return tens + _UNITS[toks[j + 1].text], 2
    return tens + "0", 1


def _phone_like(text: str, run: DigitRun, toks: list[_Token], *, expecting: bool) -> bool:
    """Whether a run could be (part of) a phone number rather than a time, date, amount or count."""
    if run.ambiguous_only:
        return False
    if len(run.digits) >= _ALWAYS_A_PHONE:
        return True
    before = [t for t in toks if t.end <= run.start]
    after = [t for t in toks if t.start >= run.end]
    if after and after[0].text in _NOT_A_PHONE_AFTER:
        return False
    if before and before[-1].text in _NOT_A_PHONE_BEFORE:
        return False
    return expecting or bool(PHONE_CUE_RE.search(text[: run.start]))


def spoken_digits(text: str) -> str:
    """All the digits the caller said, in order, from words or numerals ("nine eight" -> "98")."""
    return "".join(r.digits for r in digit_runs(text) if not r.ambiguous_only)


def _ten_digits(digits: str) -> str | None:
    """A 10-digit mobile number, allowing the +91 / 0 prefixes callers say in front of it."""
    if len(digits) == 10:
        return digits
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return None


def extract_mobile(text: str) -> str | None:
    """A complete 10-digit number said in one go, or None. Whether it is a valid mobile is checked separately."""
    toks = _tokens(text)
    for run in reversed(digit_runs(text)):
        number = _ten_digits(run.digits)
        if number and _phone_like(text, run, toks, expecting=True):
            return number
    return None


def is_valid_indian_mobile(digits: str) -> bool:
    """10 digits starting 6-9, and not one digit repeated (0000000000 and 9999999999 are placeholders)."""
    return bool(re.fullmatch(r"[6-9][0-9]{9}", digits or "")) and len(set(digits)) >= 2


def invalid_reason(digits: str) -> str | None:
    if len(digits) != 10:
        return "length"
    if digits[0] not in "6789":
        return "prefix"
    if len(set(digits)) < 2:
        return "repeated"
    return None


def mask_digits(digits: str) -> str:
    """For logs: how many digits and the last two, never the number ("8 digits, ending 90")."""
    if not digits:
        return "0 digits"
    return f"{len(digits)} digits, ending {digits[-2:]}" if len(digits) >= 4 else f"{len(digits)} digits"


def read_back(digits: str) -> str:
    """Digits as Vaani says them back, in groups of five: "9 8 9 8 9, 8 9 8 9 8"."""
    groups = [" ".join(digits[i:i + 5]) for i in range(0, len(digits), 5)]
    return ", ".join(groups)


def redact_spoken_numbers(text: str, *, expecting: bool = False) -> str:
    """Hide numbers said as words or digits before text reaches the model, logs or stored transcripts.

    A run of five or more digits is hidden wherever it appears; while Vaani is collecting a number, shorter runs
    (a caller saying it in parts) are hidden too. Times and slots ("at 10:30", "4 pm") stay readable.
    """
    raw = text or ""
    toks = _tokens(raw)
    out = raw
    for run in reversed(digit_runs(raw)):
        if run.ambiguous_only:
            continue
        long_enough = len(run.digits) >= 5
        if long_enough or (expecting and _phone_like(raw, run, toks, expecting=True)):
            out = out[: run.start] + "[REDACTED_PHONE]" + out[run.end:]
    return out


# ---------------------------------------------------------------------------------------------------------------
# Collecting a number across pauses and turns
# ---------------------------------------------------------------------------------------------------------------


@dataclass
class PhoneCapture:
    """A mobile number being collected on this call. Held in memory only, never saved or logged in full."""

    collecting: bool = False  # Vaani asked for the number, or the caller started saying it
    buffer: str = ""  # digits heard so far of a number the caller is still saying
    chunks: int = 0  # how many utterances the buffer came from
    readback: bool = False  # heard in a way that needs confirming before it is used
    pending_confirm: str | None = None  # a complete number read back, waiting for the caller's "yes"
    confirm_repeats: int = 0  # times the read-back was said again because the answer was not a clear yes or no
    status: str = "none"  # none | partial | pending_confirm | captured | invalid
    heard: list[str] = field(default_factory=list)  # what the caller said, for the audit trail of this call

    def reset(self) -> None:
        self.collecting = False
        self.buffer = ""
        self.chunks = 0
        self.readback = False
        self.pending_confirm = None
        self.confirm_repeats = 0


@dataclass(frozen=True)
class PhoneOutcome:
    """What one utterance did to the number being collected."""

    # none | waiting | partial | complete | confirm | confirmed | rejected | unconfirmed | invalid | too_long
    # ("unconfirmed": the caller moved on without answering a read-back, so that number is not used)
    kind: str
    digits: str = ""
    reason: str | None = None

    @property
    def needs_reply(self) -> bool:
        """Vaani answers this herself (asking for the rest, reading it back, or explaining a problem)."""
        return self.kind in {"partial", "confirm", "rejected", "invalid", "too_long"}


def _mostly_digits(text: str, digits_tokens: int) -> bool:
    words = [t for t in _tokens(text) if t.text not in _FILLERS]
    return bool(words) and digits_tokens / len(words) >= 0.5


def capture_phone(
    cap: PhoneCapture, text: str, *, asked_for_number: bool = False, confirm: bool = False
) -> PhoneOutcome:
    """Feed one caller utterance; returns what happened to the number. Never invents or drops digits silently:
    a short number is kept and the caller is asked for the rest, a long one is asked for again.

    A complete number is read back for a "yes" first when it came in parts, through words that can be heard two
    ways, or when `confirm` is set (the caller said it across pauses, or it is about to create a patient record)."""
    text = text or ""
    if asked_for_number:
        cap.collecting = True
    toks = _tokens(text)
    expecting = cap.collecting or bool(cap.buffer) or cap.pending_confirm is not None
    runs = [r for r in digit_runs(text) if _phone_like(text, r, toks, expecting=expecting)]
    if runs:
        cap.heard = (cap.heard + [text])[-6:]

    # A number read back to the caller. "Yes" makes it theirs, exactly as read back: a yes is never searched for a
    # new number ("हाँ जी, एक दम सही" has no digits for us), and repeating the same number with the yes still
    # confirms it. "No" starts again. Another number is a new attempt, read back in its turn.
    if cap.pending_confirm is not None:
        pending = cap.pending_confirm
        answer = confirmation_answer(text)
        said = "".join(r.digits for r in runs)
        same_number = bool(runs) and pending in {said, *(_ten_digits(r.digits) for r in runs)}
        stray = bool(runs) and len(said) <= 2  # "yes, that's the one": not a number
        if answer == "yes" and (not runs or same_number or stray):
            cap.reset()
            cap.status = "captured"
            return PhoneOutcome("confirmed", pending)
        if not runs or (stray and answer is not None):
            if answer == "no":
                cap.reset()
                cap.collecting = True
                cap.status = "none"
                return PhoneOutcome("rejected")
            words = [t for t in toks if t.text not in _FILLERS]
            if (answer == "unclear" or len(words) <= 4) and cap.confirm_repeats < _MAX_CONFIRM_REPEATS:
                # Not a clear yes or no ("sorry?", "हाँ, लेकिन..."): the number stays pending and is read again.
                cap.confirm_repeats += 1
                return PhoneOutcome("confirm", pending, "repeat")
            cap.reset()  # they moved on without answering: an unconfirmed number is never used
            cap.status = "none"
            return PhoneOutcome("unconfirmed", pending)
        cap.reset()
        cap.collecting = True

    # The whole number in one utterance.
    for run in reversed(runs):
        number = _ten_digits(run.digits)
        if number:
            cap.buffer, cap.chunks = "", 0
            return _complete(cap, number, readback=run.needs_readback or confirm)

    digits = "".join(r.digits for r in runs)
    cue = bool(PHONE_CUE_RE.search(text))
    in_parts = cap.collecting or bool(cap.buffer) or cue
    digit_tokens = sum(r.tokens for r in runs)
    if digits and in_parts and (cue or _mostly_digits(text, digit_tokens) or len(digits) >= 3):
        candidate = cap.buffer + digits
        cap.chunks += 1
        cap.readback = cap.readback or any(r.needs_readback for r in runs)
        cap.collecting = True
        number = _ten_digits(candidate) if cap.chunks == 1 else (candidate if len(candidate) == 10 else None)
        if number:
            several = cap.chunks > 1
            readback = cap.readback or several or confirm
            cap.buffer, cap.chunks = "", 0
            return _complete(cap, number, readback=readback)
        if len(candidate) > 10:
            cap.buffer, cap.chunks, cap.readback = "", 0, False
            cap.status = "invalid"
            return PhoneOutcome("too_long", candidate)
        cap.buffer = candidate
        cap.status = "partial"
        return PhoneOutcome("partial", candidate)

    if cue and not digits:
        cap.collecting = True  # "my number is..." and nothing yet
        return PhoneOutcome("waiting", cap.buffer)
    if cap.buffer:
        words = [t for t in toks if t.text not in _FILLERS]
        if asked_for_number and len(words) <= 3:
            return PhoneOutcome("partial", cap.buffer)  # "sorry?" while we wait for the rest: keep what we have
        cap.reset()  # they moved on to something else: a half number is never used
        cap.status = "none"
    elif not asked_for_number:
        cap.collecting = False
    return PhoneOutcome("none")


def _complete(cap: PhoneCapture, number: str, *, readback: bool) -> PhoneOutcome:
    reason = invalid_reason(number)
    if reason:
        cap.reset()
        cap.collecting = True
        cap.status = "invalid"
        return PhoneOutcome("invalid", number, reason)
    if readback:
        cap.pending_confirm = number
        cap.buffer, cap.chunks, cap.readback = "", 0, False
        cap.status = "pending_confirm"
        return PhoneOutcome("confirm", number)
    cap.reset()
    cap.status = "captured"
    return PhoneOutcome("complete", number)


def phone_prompt(outcome: PhoneOutcome, language: str = "en") -> str | None:
    """What Vaani says when the number needs the caller's help: the rest of it, a read-back, or another try."""
    hi = language == "hi"
    digits = outcome.digits
    if outcome.kind == "partial":
        left = 10 - len(digits)
        if hi:
            return f"अभी तक मुझे {len(digits)} अंक मिले हैं: {read_back(digits)}। कृपया बाकी {left} अंक बताइए।"
        rest = "the last digit" if left == 1 else f"the remaining {left} digits"
        return f"I have {len(digits)} digits so far: {read_back(digits)}. Please tell me {rest}."
    if outcome.kind == "confirm":
        if outcome.reason == "repeat":
            if hi:
                return f"बस पक्का कर लूँ: क्या आपका नंबर {read_back(digits)} है? कृपया हाँ या नहीं बताइए।"
            return f"Just to be sure: is your number {read_back(digits)}? Please say yes or no."
        if hi:
            return f"मैंने आपका नंबर {read_back(digits)} सुना। क्या यह सही है?"
        return f"I heard {read_back(digits)}. Is that correct?"
    if outcome.kind == "rejected":
        if hi:
            return "माफ़ कीजिए। कृपया अपना 10 अंकों का मोबाइल नंबर फिर से, धीरे-धीरे, एक-एक अंक करके बताइए।"
        return "Sorry about that. Please say your 10-digit mobile number again, slowly, one digit at a time."
    if outcome.kind == "too_long":
        if hi:
            return "मुझे 10 से ज़्यादा अंक सुनाई दिए। कृपया अपना 10 अंकों का मोबाइल नंबर फिर से, धीरे-धीरे बताइए।"
        return "I heard more than 10 digits. Please say your 10-digit mobile number again, slowly."
    if outcome.kind == "invalid":
        if outcome.reason == "prefix":
            if hi:
                return (f"मैंने {read_back(digits)} सुना, लेकिन मोबाइल नंबर 6, 7, 8 या 9 से शुरू होते हैं। "
                        "कृपया अपना मोबाइल नंबर फिर से बताइए।")
            return (f"I heard {read_back(digits)}, but Indian mobile numbers start with 6, 7, 8 or 9. "
                    "Could you say your mobile number again?")
        if hi:
            return "यह मोबाइल नंबर जैसा नहीं लग रहा। कृपया अपना 10 अंकों का मोबाइल नंबर फिर से बताइए।"
        return "That doesn't sound like a mobile number. Could you say your 10-digit mobile number again?"
    return None
