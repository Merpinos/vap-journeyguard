"""Call-back numbers: one form (E.164, e.g. +919812345678) for whatever a caller typed or the phone line reported."""

from __future__ import annotations

import re

_ALLOWED = re.compile(r"^[\d\s().+-]{6,24}$")


def normalize_phone(raw: object) -> str | None:
    """+919812345678 for an Indian mobile in any usual form, +<digits> for another country, None otherwise."""
    text = str(raw or "").strip()
    if not text or not _ALLOWED.match(text) or text.count("+") > 1 or "+" in text[1:]:
        return None
    digits = re.sub(r"\D", "", text)
    if text.startswith("+"):
        if digits.startswith("91"):  # +91 is only ever India (country codes never share a prefix): a mobile
            return "+" + digits if len(digits) == 12 and digits[2] in "6789" else None
        return "+" + digits if 8 <= len(digits) <= 15 and digits[0] != "0" else None
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    if len(digits) == 11 and digits[0] == "0" and digits[1] in "6789":
        return "+91" + digits[1:]
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return "+" + digits
    return None


def pretty_phone(e164: str) -> str:
    """+91 98123 45678: easy to read out or check on a lock screen."""
    if e164.startswith("+91") and len(e164) == 13:
        return f"+91 {e164[3:8]} {e164[8:]}"
    return e164
