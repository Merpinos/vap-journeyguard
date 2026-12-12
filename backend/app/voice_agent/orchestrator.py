import asyncio
import base64
import copy
import difflib
import logging
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import httpx

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import issue_token
from app.journeyguard.deps.services import get_queue
from app.voice_agent.live_calls import LiveCallBoard, live_calls
from app.journeyguard.security.redaction import redact_text
from app.voice_agent.knowledge_base import HospitalKnowledgeBase
from app.voice_agent.phone_numbers import (
    ASKED_FOR_NUMBER_RE,
    PhoneCapture,
    PhoneOutcome,
    capture_phone,
    extract_mobile,
    is_valid_indian_mobile,
    mask_digits,
    phone_prompt,
    redact_spoken_numbers,
    spoken_digits,
)
from app.voice_agent.turn_taking import Heard, TurnContext
from app.voice_agent.safety import ClinicalSafetyCircuitBreaker
from app.voice_agent.speech import SmallestSpeechClient, split_spoken_sentences
from app.voice_agent.tools import VoiceAgentBridge, VoiceTemplateRenderer
from app.journeyguard.services.timefmt import to_ist

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_HINGLISH_MARKERS = frozenset({
    "namaste", "kya", "hai", "hain", "mera", "meri", "mujhe", "karna", "karwa",
    "chahiye", "bukhar", "dard", "dawa", "dawai", "kab", "kal", "aaj", "subah",
    "shaam", "baje", "haan", "nahi", "kuch", "batao", "batayein", "dikha", "kar",
})
_FALSE_CONFIRM_RE = re.compile(
    r"\b(is\s+confirmed|has\s+been\s+booked|appointment\s+confirmed|successfully\s+booked)\b|"
    r"पक्का\s+हो\s+गया|बुक\s+हो\s+गया",
    re.IGNORECASE,
)

OPENAI_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "register_new_patient",
            "description": "Register a brand new hospital patient and open a synthetic patient journey.",
            "parameters": {
                "type": "object",
                "properties": {
                    "full_name": {"type": "string", "description": "Patient full name"},
                    "phone": {"type": "string", "description": "Caller's 10-digit mobile number"},
                    "language": {"type": "string", "enum": ["en", "hi", "hinglish"]},
                },
                "required": ["full_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_caller",
            "description": (
                "Verify a returning caller's identity using the phone number registered with the hospital "
                "plus their full name. Must succeed before any appointment, report, or journey tool can be used."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "phone": {"type": "string", "description": "Registered 10-digit phone number spoken by the caller"},
                    "full_name": {"type": "string", "description": "Caller's full name as spoken"},
                },
                "required": ["phone", "full_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_patient_context",
            "description": (
                "Load the verified caller's own active care journey, confirmed appointment, and next actions. "
                "Only works after the caller is verified or newly registered."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_intake",
            "description": (
                "Record the verified caller's pre-visit intake answers exactly as they said them (pass only fields "
                "they actually answered; earlier answers are kept). Never interpret or comment on them."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "visit_reason": {"type": "string", "description": "What the visit is for, in the caller's words"},
                    "existing_conditions": {"type": "string", "description": "Known conditions, e.g. diabetes; 'none' if they said none"},
                    "allergies": {"type": "string", "description": "Allergies; 'none' if they said none"},
                    "current_medications": {"type": "string", "description": "Regular medicines; 'none' if they said none"},
                    "insurance": {"type": "string", "description": "Insurer / TPA name, or 'self-pay'"},
                    "assistance_needs": {"type": "string", "description": "e.g. wheelchair, interpreter"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_available_slots",
            "description": (
                "List upcoming OPEN appointment slots. Each slot has a ready-to-speak `when` label "
                "(e.g. 'tomorrow, Thu 10 Dec, 2:30 PM IST') — read that label instead of working out dates yourself."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {"type": "string"},
                    "department": {"type": "string"},
                    "preferred_time": {"type": "string", "description": "Day and time wanted, e.g. 'tomorrow afternoon'"},
                    "only_open": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_appointment",
            "description": (
                "Book an appointment through JourneyGuard. You may pass exact doctor_id & slot_id "
                "from list_available_slots OR pass doctor_name, department, and preferred_time "
                "(e.g. '11:00 AM', 'morning'). Only treat as confirmed if returned verified=true."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "journey_id": {"type": "string"},
                    "doctor_id": {"type": "string"},
                    "doctor_name": {"type": "string"},
                    "department": {"type": "string"},
                    "slot_id": {"type": "string"},
                    "preferred_time": {"type": "string"},
                    "kind": {"type": "string", "enum": ["INITIAL", "FOLLOW_UP"]},
                    "report_id": {"type": "string"},
                },
                "required": ["journey_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reschedule_appointment",
            "description": (
                "Move the verified caller's existing appointment to a new open slot (cancels the old one only after the new "
                "slot is found). Always changes their current confirmed appointment; pass preferred_time with day and time."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "new_doctor_id": {"type": "string"},
                    "doctor_name": {"type": "string"},
                    "department": {"type": "string"},
                    "new_slot_id": {"type": "string"},
                    "preferred_time": {"type": "string"},
                },
                "required": ["preferred_time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_report_status",
            "description": "Check, live with the lab, the status of the verified caller's own lab reports.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_queue_status",
            "description": (
                "OPD queue status for the verified caller's confirmed appointment: patients booked ahead of them "
                "with the same doctor that day and their expected turn."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_follow_up",
            "description": (
                "Ask for a follow-up consultation about the caller's lab report with their own doctor. If the report is "
                "not ready, JourneyGuard waits for it and offers the follow-up when it is; if it is ready, book the "
                "follow-up slot next with book_appointment."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_hospital_knowledge",
            "description": "Search approved hospital documents for doctors, timings, preparation instructions, insurance, and policy.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_to_human_staff",
            "description": "Trigger urgent clinical safety escalation and suspend routine workflow.",
            "parameters": {
                "type": "object",
                "properties": {
                    "journey_id": {"type": "string"},
                    "concern_summary": {"type": "string"},
                    "urgency": {"type": "string", "enum": ["URGENT", "EMERGENT", "UNCERTAIN"]},
                },
                "required": ["journey_id", "concern_summary"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "transfer_to_staff",
            "description": (
                "Non-emergency handoff to a human at the front desk: the caller asked for a person, is upset or "
                "confused, or you cannot help after trying. Staff get your summary so the caller need not repeat it. "
                "Not for urgent symptoms (those use escalate_to_human_staff)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "enum": ["CALLER_REQUEST", "CALLER_UPSET", "CALLER_CONFUSED", "AGENT_CANNOT_HELP", "VERIFICATION_FAILED"],
                    },
                    "summary": {"type": "string", "description": "One or two sentences: who is calling and what they need"},
                },
                "required": ["reason", "summary"],
            },
        },
    },
]


def queue_status(slots: list[dict[str, Any]], slot_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Queue position from the doctor's bookings that day (patients booked between now and the caller's slot)."""
    mine = next((s for s in slots if s.get("slot_id") == slot_id), None)
    if mine is None:
        return {"error": True, "code": "APPOINTMENT_NOT_FOUND", "message": "Could not find the caller's slot."}
    now_ist = (now or datetime.now(_IST)).astimezone(_IST)
    day, my_time = str(mine.get("date_ist")), str(mine.get("time_24h"))
    is_today = day == now_ist.strftime("%Y-%m-%d")
    floor = now_ist.strftime("%H:%M") if is_today else "00:00"
    ahead = [
        s for s in slots
        if s.get("date_ist") == day and s.get("status") != "OPEN" and s.get("slot_id") != slot_id
        and floor <= str(s.get("time_24h")) < my_time
    ]
    return {
        "doctor_name": mine.get("doctor_name"),
        "department": mine.get("department"),
        "appointment": f"{spoken_day_label(day, today=now_ist.date())}, {mine.get('time_12h')} IST",
        "is_today": is_today,
        "patients_ahead": len(ahead),
        "say": (
            "There is no one booked ahead of you" if not ahead
            else f"There {'is 1 patient' if len(ahead) == 1 else f'are {len(ahead)} patients'} booked ahead of you"
        ),
        "note": (
            "Estimated from today's bookings; ask them to check in at the OPD desk 15 minutes early for a token."
            if is_today else "The OPD queue opens on the appointment day; these are the bookings before theirs that day."
        ),
    }


def preference_text(st: "ConversationState", args: dict[str, Any]) -> str:
    """The day/time the caller asked for: tool argument, this turn, or what they said earlier in the call."""
    said_now = st.last_utterance or ""
    earlier = "" if has_time_preference(said_now) else (st.time_preference or "")
    return " ".join(p for p in [str(args.get("preferred_time") or ""), said_now, earlier] if p)


def is_valid_mobile(digits: str) -> bool:
    """Indian mobile: 10 digits starting 6-9, not one digit repeated (0000000000, 9999999999). A real number may
    use only two digits (9898989898): that used to be refused, and the caller was told it was "not captured"."""
    return is_valid_indian_mobile(digits)


# Hindi letters as the consonant a Latin spelling uses, to compare one name written in both scripts: the caller
# says "राहुल" (or the speech-to-text writes "Rahul") and the model passes the other. Vowels are left out: each
# script spells them several ways. "राहुल" and "Rahul" both give "rhl".
_DEVANAGARI_CONSONANT = {
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "c", "छ": "c", "ज": "j", "झ": "j", "ञ": "n",
    "ट": "t", "ठ": "t", "ड": "d", "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n",
    "प": "p", "फ": "f", "ब": "b", "भ": "b", "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "s", "ष": "s", "स": "s", "ह": "h", "ं": "n",
    "क़": "k", "ख़": "k", "ग़": "g", "ज़": "j", "ड़": "r", "ढ़": "r", "फ़": "f", "य़": "y",
}
_LATIN_SOUNDS = (("ch", "c"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("th", "t"), ("dh", "d"),
                 ("ph", "f"), ("bh", "b"), ("w", "v"), ("z", "j"), ("q", "k"), ("x", "ks"))
_NAME_WORD_RE = re.compile(r"[a-z]+|[\u0900-\u0963\u0971-\u097f]+")


def _name_words(text: str) -> list[str]:
    """The words of a name or of what the caller said, in Latin letters or Hindi script (digits and marks dropped)."""
    return _NAME_WORD_RE.findall((text or "").lower())


def _is_devanagari(word: str) -> bool:
    return bool(word) and "\u0900" <= word[0] <= "\u097f"


def _name_skeleton(word: str) -> str:
    """The consonants of a name word, the same for "Rahul" and "राहुल" (see _DEVANAGARI_CONSONANT)."""
    if _is_devanagari(word):
        out = "".join(_DEVANAGARI_CONSONANT.get(ch, "") for ch in word)
    else:
        w = re.sub(r"c(?!h)", "k", word)
        for spelt, sound in _LATIN_SOUNDS:
            w = w.replace(spelt, sound)
        out = re.sub(r"[aeiou]", "", w)
    return re.sub(r"(.)\1+", r"\1", out)


def _same_name_word(a: str, b: str) -> bool:
    """Two words of a name are the same: spelt alike, or one in each script with the same consonants."""
    if a == b:
        return True
    if _is_devanagari(a) == _is_devanagari(b):
        return False
    sk = _name_skeleton(a)
    return len(sk) >= 2 and sk == _name_skeleton(b)


def caller_said_name(st: "ConversationState", full_name: str) -> bool:
    """A name is only usable if the caller actually said it in this call (the model must not invent one). It may
    be written in Hindi script or Latin letters on either side: Hindi callers' names used to be refused."""
    words = [w for w in _name_words(full_name) if len(w) >= 2]
    if not words:
        return False
    said = set(_name_words(" ".join(str(m.get("content") or "") for m in st.messages if m.get("role") == "user")))
    return any(any(_same_name_word(w, s) for s in said) for w in words)


_UNVERIFIED_TOOLS = frozenset({
    "verify_caller", "register_new_patient", "search_hospital_knowledge", "list_available_slots", "escalate_to_human_staff",
    "transfer_to_staff",
})


def tools_for_caller(verified: bool) -> list[dict[str, Any]]:
    """Offer only the tools that make sense for who the caller is: fewer choices, fewer wrong calls."""
    if verified:
        return [t for t in OPENAI_TOOLS_SCHEMA if t["function"]["name"] not in ("verify_caller", "register_new_patient")]
    return [t for t in OPENAI_TOOLS_SCHEMA if t["function"]["name"] in _UNVERIFIED_TOOLS]


async def _empty_hits() -> list[dict[str, Any]]:
    return []


_RESCHEDULE_RE = re.compile(
    r"\b(move|reschedul\w*|shift|postpone|prepone|change (my|the) (appointment|slot|time|booking)|"
    r"can'?t make|cannot make|won'?t make|rebook|cancel and (re)?book|instead)\b",
    re.IGNORECASE,
)
_BOOK_RE = re.compile(r"\b(book|appointment chahiye|slot chahiye|schedule (me|an?))\b", re.IGNORECASE)
_FIRST_AVAILABLE_RE = re.compile(
    r"\b(first available|earliest|any (slot|time|doctor)|whichever|pehla (slot|available)|jo bhi)\b", re.IGNORECASE
)
_WANT_VISIT_RE = re.compile(
    r"\b(i need|i want|i('|’)?d like|i would like|looking for|want to see|need to see|have to see|dikhana|milna)\b",
    re.IGNORECASE,
)
# A verified caller volunteering intake facts ("I'm allergic to penicillin", "I take thyroid tablets").
_INTAKE_RE = re.compile(
    r"\b(allerg\w*|medicin\w*|medication\w*|tablets?|insulin|inhaler|insurance|insurer|tpa|self[- ]?pay|"
    r"diabet\w*|blood pressure|hypertension|thyroid|asthma|check-?up|wheelchair|interpreter|"
    r"i take|i('|’)?m on|please note)\b",
    re.IGNORECASE,
)
_QUESTION_START_RE = re.compile(
    r"^\s*(do|does|can|could|is|are|what|how|which|will|would|should|where|when|why)\b|\?\s*$", re.IGNORECASE
)
_REPORT_QUESTION_RE = re.compile(
    r"\b(reports?|results?)\b.*\b(ready|status|available|back|out|come|came)\b|"
    r"\b(ready|status)\b.*\b(reports?|results?)\b|\breport (aayi|aa gayi|ready hai)\b",
    re.IGNORECASE,
)
# "Okay, book it" / "yes please" right after the receptionist offered a specific slot.
_ACCEPT_RE = re.compile(
    r"\b(book it|book that|book this|book (that|this|the) (one|slot)|yes|yeah|yep|okay|ok|sure|go ahead|please do|"
    r"confirm( it)?|that works|haan|ji haan|theek hai|kar do)\b",
    re.IGNORECASE,
)
_OFFERED_BOOKING_RE = re.compile(
    r"\b(shall|should|can|may) i book\b|\bwould you like (me )?to book\b|\bdo you want (me )?to book\b|"
    r"\bbook (this|that|it) for you\b|\bwant me to book\b",
    re.IGNORECASE,
)
_FOLLOW_UP_RE = re.compile(r"\bfollow[- ]?up\b|\breview (visit|consultation|appointment)\b", re.IGNORECASE)
_REPORT_STATES = ("VISIT_COMPLETED", "REPORT_PENDING", "REPORT_READY")
_TIME_PREF_RE = re.compile(r"\b(morning|afternoon|evening|subah|dopahar|shaam)\b", re.IGNORECASE)


def has_time_preference(text: str) -> bool:
    return bool(requested_date_ist(text) or _TIME_PREF_RE.search(text or ""))


_IST = timezone(timedelta(hours=5, minutes=30))
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_INTERNAL_ID_RE = re.compile(
    r"\s*\((?:slot\s+|id\s+)?(?:PAT|SLOT|DOC)-[A-Z0-9-]+\)"  # a bracketed id on its own: drop the brackets too
    r"|,?\s*\b(?:slot\s+|under\s+|id\s+)?(?:PAT|SLOT|DOC)-[A-Z0-9-]+\b",
    re.IGNORECASE,
)
_PLACEHOLDER_RE = re.compile(r"\[REDACTED_[A-Z_]+\]")


def requested_date_ist(text: str, *, today: date | None = None) -> str | None:
    """The calendar day a caller asked for ('today', 'tomorrow', 'kal', 'Friday'...), as YYYY-MM-DD in IST."""
    low = f" {(text or '').lower()} "
    base = today or datetime.now(_IST).date()
    if "day after tomorrow" in low or " parson" in low:
        return (base + timedelta(days=2)).isoformat()
    if "tomorrow" in low or " kal " in low or " kal," in low:
        return (base + timedelta(days=1)).isoformat()
    if "today" in low or " aaj " in low:
        return base.isoformat()
    for idx, name in enumerate(_WEEKDAYS):
        if name in low:
            ahead = (idx - base.weekday()) % 7 or 7
            return (base + timedelta(days=ahead)).isoformat()
    return None


def slot_matches_preference(slot: dict[str, Any], text: str, *, today: date | None = None) -> bool:
    """Whether a slot honours the day and part-of-day the caller asked for (no preference = any slot)."""
    low = (text or "").lower()
    wanted = requested_date_ist(low, today=today)
    if wanted and slot.get("date_ist") != wanted:
        return False
    hhmm = str(slot.get("time_24h") or "")
    if not hhmm:
        return True
    if "morning" in low or "subah" in low:
        return hhmm < "12:00"
    if "afternoon" in low or "dopahar" in low:
        return "12:00" <= hhmm < "17:00"
    if "evening" in low or "shaam" in low:
        return hhmm >= "16:00"
    return True


_DEPARTMENTS = (
    "cardiology", "general medicine", "orthopedics", "pediatrics", "dermatology",
    "ent", "neurology", "gynecology", "ophthalmology", "gastroenterology",
)
# Keyword -> department. Matched at word starts only, so "ent" never hits "gastroenterology"
# and short words like "ear"/"eye" must be whole words ("early" is not ENT).
_DEPT_KEYWORDS = (
    (r"cardio", "cardiology"), (r"heart", "cardiology"),
    (r"general\b", "general medicine"), (r"physician", "general medicine"), (r"fever", "general medicine"),
    (r"ortho", "orthopedics"), (r"bone", "orthopedics"), (r"joint", "orthopedics"),
    (r"p(a)?ediatric", "pediatrics"), (r"child", "pediatrics"), (r"kids?\b", "pediatrics"),
    (r"derma", "dermatology"), (r"skin\b", "dermatology"),
    (r"ent\b", "ent"), (r"ears?\b", "ent"), (r"throat", "ent"), (r"nose\b", "ent"),
    (r"neuro", "neurology"), (r"brain", "neurology"),
    (r"gyn(a)?ec", "gynecology"), (r"women", "gynecology"),
    (r"eyes?\b", "ophthalmology"), (r"ophthalm", "ophthalmology"), (r"vision", "ophthalmology"),
    (r"gastro", "gastroenterology"), (r"stomach", "gastroenterology"),
)


def department_label(dept: str) -> str:
    """Display form of a canonical department: 'ENT', 'General Medicine'."""
    return "ENT" if dept == "ent" else dept.title()


def normalize_department(text: str) -> str:
    """Map free text ('heart doctor', 'ENT', 'Cardiology dept') to a canonical department name, or ''."""
    low = (text or "").strip().lower()
    if not low:
        return ""
    if low in _DEPARTMENTS:
        return low
    for pattern, dept in _DEPT_KEYWORDS:
        if re.search(r"\b" + pattern, low):
            return dept
    return ""


def spoken_day_label(day_iso: str, *, today: date | None = None) -> str:
    base = today or datetime.now(_IST).date()
    try:
        day = date.fromisoformat(day_iso)
    except (TypeError, ValueError):
        return day_iso or ""
    pretty = f"{day:%a} {day.day} {day:%b}"
    if day == base:
        return f"today, {pretty}"
    if day == base + timedelta(days=1):
        return f"tomorrow, {pretty}"
    return pretty


def _spoken_when(starts_at: Any, *, today: date | None = None) -> str:
    dt = to_ist(starts_at)
    if dt is None:
        return ""
    return f"{spoken_day_label(dt.date().isoformat(), today=today)}, {dt.strftime('%I:%M %p').lstrip('0')}"


_SCHEDULE_UNAVAILABLE: dict[str, Any] = {
    "error": True,
    "code": "SCHEDULE_UNAVAILABLE",
    "booked": False,
    "verified": False,
    "next_step": (
        "The hospital schedule could not be read just now, so nothing was booked or changed. Say so, and offer to "
        "try again in a moment or to have the front desk call them back (escalate_to_human_staff)."
    ),
}


def slot_refusal(res: Any, *, today: date | None = None) -> dict[str, Any] | None:
    """The tool result for a booking that could not have its slot, or None if `res` is not such a refusal.

    Covers both races a caller can lose: another caller's booking for the slot is still in flight
    (JourneyGuard answers 409 SLOT_TAKEN) or the hospital confirmed someone else first (status REJECTED).
    The caller hears that nothing is booked and the nearest free times; nothing is booked for them until they
    choose one.
    """
    if not isinstance(res, dict) or res.get("verified"):
        return None
    code: str | None = None
    alternatives: Any = None
    if res.get("status") == "REJECTED":
        code = str(res.get("reason") or "SLOT_UNAVAILABLE")
        alternatives = res.get("alternatives")
    elif res.get("error") and res.get("status_code") == 409:
        err = (res.get("detail") or {}).get("error") if isinstance(res.get("detail"), dict) else None
        if isinstance(err, dict) and err.get("code") == "SLOT_TAKEN":
            code = "SLOT_TAKEN"
            alternatives = (err.get("details") or {}).get("alternatives")
    if code is None:
        return None
    options = [
        {
            "slot_id": a.get("slot_id"),
            "doctor_id": a.get("doctor_id"),
            "doctor_name": a.get("doctor_name"),
            "department": a.get("department"),
            "when": _spoken_when(a.get("starts_at"), today=today),
        }
        for a in (alternatives if isinstance(alternatives, list) else [])
        if isinstance(a, dict) and a.get("slot_id")
    ]
    why = "That time was booked by another caller a moment ago" if code == "SLOT_TAKEN" else "That time cannot be booked"
    offer = (
        "offer these free times: " + "; ".join(f"{o['doctor_name']}, {o['when']}" for o in options)
        if options
        else "offer to find another day or time"
    )
    return {
        "booked": False,
        "verified": False,
        "code": code,
        "alternatives": options,
        "next_step": (
            f"{why}, so nothing is booked for this caller. Say that in one short sentence, then {offer}. "
            "Book only the time the caller picks, passing its slot_id. Never say it is booked."
        ),
    }


def summarize_open_slots(slots: list[dict[str, Any]], pref: str, *, limit: int = 8) -> dict[str, Any]:
    """Upcoming OPEN slots, filtered to the caller's day/time preference, each with a spoken `when` label."""
    now_ist = datetime.now(_IST).strftime("%Y-%m-%d %H:%M")
    upcoming = sorted(
        (s for s in slots if s.get("status") == "OPEN" and f"{s.get('date_ist', '9999')} {s.get('time_24h', '')}" >= now_ist),
        key=lambda s: f"{s.get('date_ist')} {s.get('time_24h')}",
    )
    matching = [s for s in upcoming if slot_matches_preference(s, pref)]
    chosen = matching or upcoming
    return {
        "matches_request": bool(matching),
        "note": (
            "" if matching else "No open slot matches the requested day/time. These are the nearest alternatives; say so clearly."
        ),
        "slots": [
            {
                "slot_id": s["slot_id"],
                "doctor_id": s.get("doctor_id"),
                "doctor_name": s.get("doctor_name"),
                "department": s.get("department"),
                "when": f"{spoken_day_label(str(s.get('date_ist')))}, {s.get('time_12h')} IST",
                "date_ist": s.get("date_ist"),
                "time_24h": s.get("time_24h"),
                "status": "OPEN",
            }
            for s in chosen[:limit]
        ],
    }


# Tool-result fields the model must not see: UTC timestamps (it read them out as "06:00 UTC"), the raw template
# facts, and internal ids it has no use for (and could pass back as arguments).
_MODEL_HIDDEN_KEYS = frozenset({
    "voice", "starts_at", "opened_at", "updated_at", "closed_at", "ack_deadline_at", "next_retry_at", "ready_at",
    "journey_id", "request_id", "cancelled_request_id", "task_id", "handoff_id", "escalation_id", "checkpoint_id",
    "version", "delivered_template_id", "template_id",
})


def model_view(value: Any) -> Any:
    """What the model is shown of a tool result: IST times only, no internal ids."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if k == "starts_at" and v:
                dt = to_ist(v)
                if dt is not None:
                    out["when_ist"] = dt.strftime("%a %d %b %Y, %I:%M %p IST")
                continue
            if k in _MODEL_HIDDEN_KEYS:
                continue
            out[k] = model_view(v)
        return out
    if isinstance(value, list):
        return [model_view(v) for v in value]
    return value


_SPOKEN_TIME_RE = re.compile(
    r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?\s?m\.?|p\.?\s?m\.?)(?![a-z])|\b(\d{1,2}):(\d{2})\b", re.IGNORECASE
)
_APPOINTMENT_REF_RE = re.compile(r"\bAPT-[A-Z0-9]{4,}\b")
_UTC_ASIDE_RE = re.compile(r"\s*\(?\b\d{1,2}[:.]\d{2}\s*(?:hrs\s*)?UTC\b\)?|\s*\(?\bUTC\b\)?", re.IGNORECASE)


def spoken_times(text: str) -> list[set[int]]:
    """Clock times in a reply, as minutes after midnight. A bare "2:30" may be morning or afternoon."""
    out: list[set[int]] = []
    for m in _SPOKEN_TIME_RE.finditer(text or ""):
        if m.group(3):
            h, mi = int(m.group(1)), int(m.group(2) or 0)
            if h > 12 or mi > 59:
                continue
            h = h % 12 + (12 if m.group(3).lower().startswith("p") else 0)
            out.append({h * 60 + mi})
        else:
            h, mi = int(m.group(4)), int(m.group(5))
            if h > 23 or mi > 59:
                continue
            out.append({h * 60 + mi, (h + 12) * 60 + mi} if h < 12 else {h * 60 + mi})
    return out


def fact_problems(reply: str, sources: str) -> list[str]:
    """Facts in a confirmation reply that the hospital system did not give: an appointment reference or a clock
    time that appears in no tool result, knowledge source or caller utterance of this call, or a UTC time."""
    problems: list[str] = []
    known_refs = set(_APPOINTMENT_REF_RE.findall(sources))
    for ref in _APPOINTMENT_REF_RE.findall(reply):
        if ref not in known_refs:
            problems.append(f"unknown reference {ref}")
    known_times: set[int] = set().union(*spoken_times(sources)) if sources else set()
    for options in spoken_times(reply):
        if not options & known_times:
            problems.append(f"time not from the hospital system ({sorted(options)[0] // 60:02d}:{sorted(options)[0] % 60:02d})")
    if re.search(r"\bUTC\b", reply):
        problems.append("UTC time")
    return problems


def strip_utc_asides(text: str) -> str:
    """Callers hear IST only: drop "(06:00 UTC)" style asides the model sometimes adds."""
    return _UTC_ASIDE_RE.sub("", text) if re.search(r"\bUTC\b", text or "") else text


def scrub_internal_ids(text: str) -> str:
    """Patient and slot ids are internal: never read them out to a caller."""
    text = _PLACEHOLDER_RE.sub("the number you gave", text or "")
    return re.sub(r"\s{2,}", " ", _INTERNAL_ID_RE.sub("", text)).strip()


def detect_spoken_language(text: str, hint: str | None = None) -> str:
    if _DEVANAGARI_RE.search(text or ""):
        return "hi"
    tokens = set(re.findall(r"[a-z]+", (text or "").lower()))
    if len(tokens & _HINGLISH_MARKERS) >= 2:
        return "hinglish"
    if hint in ("en", "hi", "hinglish"):
        return hint
    return "en"


# Tools that read or change a specific patient's journey. They run only for a verified caller,
# and always against that caller's own journey (LLM-supplied patient/journey ids are ignored).
logger = logging.getLogger(__name__)

IDENTITY_REQUIRED_TOOLS = frozenset({
    "check_queue_status",
    "get_patient_context",
    "record_intake",
    "book_appointment",
    "reschedule_appointment",
    "check_report_status",
    "request_follow_up",
})
# Tools that change a record. Read-only tools (verify, lookups, search) never back a claim like "I've noted it".
_WRITE_TOOLS = frozenset({
    "register_new_patient", "book_appointment", "reschedule_appointment", "record_intake",
    "request_follow_up", "transfer_to_staff", "escalate_to_human_staff",
})
MAX_VERIFY_ATTEMPTS = 3
MAX_LLM_ROUNDS = 5
KB_PROMPT_MIN_SCORE = 0.35
_DIGITS_RE = re.compile(r"\D+")
# Replies that promise an action instead of doing it ("One moment, let me check the slots").
_DEFERRAL_RE = re.compile(
    r"\b(one moment|just a moment|a moment please|please (wait|hold)|"
    r"(let me|i('|’)ll|i will|and will|i('|’)m going to|i am going to)\s+(first\s+|now\s+|start by\s+)?"
    r"(help you\s+|go ahead and\s+)?"
    r"(check|look|find|book|pull|fetch|list|register|switch|move|confirm|search|see|verify|"
    r"checking|looking|finding|booking|pulling|fetching|listing|registering|switching|moving|confirming|searching|verifying))\b|"
    r"\bek (minute|second|pal)\b|रुकिए|एक मिनट",
    re.IGNORECASE,
)
# Replies that claim a record change; only allowed when a tool actually ran this turn.
_ACTION_CLAIM_RE = re.compile(
    r"\b(i('|’)ve|i have|we('|’)ve|we have)\s+(now\s+)?(also\s+)?(registered|booked|moved|rescheduled|cancelled|canceled|created|"
    r"recorded|noted|logged|saved|added|set up|requested|transferred|connected)\b|"
    r"\bi('|’)ll (monitor|book (it|the follow-?up) automatically|note (that|this|your))\b|"
    r"(^|[.!]\s+)booked[.!,]|\byou('|’)re (now |all )?booked\b|\bbooking (is )?(done|complete)\b|"
    r"\byou('|’)re (now )?registered\b|\byou are (now )?registered\b",
    re.IGNORECASE,
)
_NEW_CALLER_RE = re.compile(
    r"\b(new (here|patient|caller)|(i'?m|i am|im) new|first time|never (been|visited)|register me|want to register|"
    r"naya (patient|hoon|hun))\b"
    r"|पहली बार|नया",
    re.IGNORECASE,
)


def extract_spoken_phone(text: str) -> str | None:
    """A 10-digit number said in one go, as numerals or words ("nine eight seven six five..."), in English,
    Hindi or Hinglish. Speech-to-text writes spoken digits as words, which the old numerals-only pattern missed."""
    return extract_mobile(text)


def private_text(st: "ConversationState | None", text: str) -> str:
    """What the caller said, safe for the model, logs and stored transcripts: phone numbers hidden whether they
    were heard as numerals or words, and short parts of a number hidden while one is being collected."""
    cap = st.phone if st is not None else PhoneCapture()
    expecting = cap.collecting or bool(cap.buffer) or cap.pending_confirm is not None
    return redact_text(redact_spoken_numbers(text or "", expecting=expecting))


def take_typed_number(st: "ConversationState", phone: str) -> None:
    """A number the caller typed on the web call page: where the front desk calls them back and, for an Indian
    mobile, the number they identify themselves with (like caller ID on a phone call), so Vaani asks only for their
    name. A number the caller has already said on this call stays the one used to identify them."""
    st.callback_phone = phone
    digits = phone[3:] if phone.startswith("+91") else ""
    if not st.spoken_phone and is_valid_mobile(digits):
        st.spoken_phone = digits
        st.phone_verified = True  # the caller typed it themselves


def known_number_source(st: "ConversationState") -> str | None:
    """Where the number we identify the caller with came from: "typed" on the web call page, "caller_id" on the
    phone line, "spoken" on this call, or None when we do not have one yet."""
    if not st.spoken_phone:
        return None
    if st.callback_phone == "+91" + st.spoken_phone:
        return {"web": "typed", "phone": "caller_id"}.get(st.channel, "spoken")
    return "spoken"


# The caller says who they are: "my name is Ujjwal", "this is Ujjwal speaking", "mera naam Ujjwal hai".
_NAME_INTRO_RE = re.compile(
    r"\bmy name('?s| is)\b|\bthis is [a-z]+ (here|speaking|calling)\b|\b(mera|mere) naam\b|मेरा नाम",
    re.IGNORECASE,
)
# Vaani's last reply asked for the caller's name.
_ASKED_NAME_RE = re.compile(
    r"\byour (full |first )?name\b|\bname,? please\b|\baapka (poora |pura )?naam\b|आपका (पूरा )?नाम", re.IGNORECASE
)
# Short replies that are not a name.
_NOT_A_NAME_RE = re.compile(
    r"^\s*(yes|yeah|yep|yup|no|nope|ok(ay)?|sure|hello|hi|hey|haan|han|ha|ji|nahi|nahin|na|wait|sorry|what|why|"
    r"hmm+|thanks?|thank you|bye|please)\b|^\s*(हाँ|हां|नहीं|जी)",
    re.IGNORECASE,
)


def identify_on_this_turn(st: "ConversationState", transcript: str, last_reply: str) -> str | None:
    """The caller's number is already known (typed on the call page, or caller ID) and they have just said their name:
    the tool that identifies them on this turn (registration if they said they are new), so Vaani never asks for
    the number. None when that does not apply."""
    if st.identity_verified or known_number_source(st) not in ("typed", "caller_id"):
        return None
    if not gives_name(transcript, last_reply):
        return None
    if any(_NEW_CALLER_RE.search(str(m.get("content") or "")) for m in st.messages if m.get("role") == "user"):
        return "register_new_patient"
    return "verify_caller" if st.verify_attempts < MAX_VERIFY_ATTEMPTS else None


def gives_name(transcript: str, last_reply: str) -> bool:
    """The caller tells us their name: an introduction, or a short answer right after Vaani asked for it."""
    text = (transcript or "").strip()
    if not text or extract_spoken_phone(text) or len(spoken_digits(text)) >= 2:
        return False  # digits ("nine zero") are part of a number, never a name
    if _NAME_INTRO_RE.search(text):
        return True
    return (
        bool(_ASKED_NAME_RE.search(last_reply or ""))
        and 1 <= len(text.split()) <= 4
        and not _NOT_A_NAME_RE.search(text)
        and not _QUESTION_START_RE.search(text)
    )


# The caller explicitly wants a person. Forces the non-urgent handoff tool on that turn.
_HUMAN_REQUEST_RE = re.compile(
    r"\b(speak|talk|connect|transfer|put me through|pass me)\b[^.?!]{0,30}\b(human|person|real person|someone|somebody|"
    r"receptionist|operator|staff|front desk|agent|representative|manager)\b|"
    r"\b(real|actual|live) (human|person)\b|\bhuman,? please\b|\bnot (a|another|this) (bot|robot|machine)\b|"
    r"\b(kisi|kisi se|insaan|aadmi|staff|receptionist)\b[^.?!]{0,20}\bbaat\b|इंसान से बात|किसी से बात|स्टाफ से बात",
    re.IGNORECASE,
)
# Frustration or confusion. One signal: offer a person; two in a call: hand off.
_DISTRESS_RE = re.compile(
    r"\b(this is (useless|ridiculous|frustrating|not working)|you('|’)?re (useless|not (listening|understanding|helping))|"
    r"you (don('|’)?t|do not) understand|i('|’)?m (so )?(confused|frustrated|fed up)|i (don('|’)?t|do not) understand|"
    r"(stupid|useless|dumb) (bot|machine|system)|waste of (my )?time|i give up|samajh nahi|kuch samajh)\b|"
    r"समझ नहीं",
    re.IGNORECASE,
)
_INTAKE_NONE_VALUES = frozenset({"none", "no", "nil", "nothing", "no allergies", "no known allergies", "none known", "not applicable", "n/a"})
_NEGATION_WORDS = frozenset({"no", "none", "nothing", "nope", "not", "nahi", "nahin", "never", "na"})
_INTAKE_STOPWORDS = frozenset({
    "the", "and", "for", "with", "have", "has", "take", "takes", "taking", "daily", "every", "day", "my", "a", "an", "of",
    "to", "is", "am", "i", "on", "in", "some", "mild", "about", "visit", "check", "know", "known",
})
INTAKE_LABELS = {
    "visit_reason": "what the visit is for",
    "existing_conditions": "any long-term conditions",
    "allergies": "any allergies",
    "current_medications": "any regular medicines",
    "insurance": "insurance or self-pay",
}


def caller_said_value(said_text: str, value: str) -> bool:
    """True if an intake answer is grounded in what the caller said (the model must not invent answers)."""
    said = set(re.findall(r"[a-zऀ-ॿ]+", (said_text or "").lower()))
    norm = " ".join(re.findall(r"[a-zऀ-ॿ]+", (value or "").lower()))
    if not norm:
        return False
    if norm in _INTAKE_NONE_VALUES or norm.startswith("no "):
        return bool(said & _NEGATION_WORDS)
    if norm in ("self pay", "self", "cash", "self paying"):
        return bool(said & {"self", "cash", "pay", "paying", "myself", "khud"})
    tokens = [t for t in norm.split() if len(t) >= 3 and t not in _INTAKE_STOPWORDS]
    return any(t in said or any(w.startswith(t[:5]) for w in said if len(t) >= 5) for t in tokens)


def describe_pending(pending: dict[str, Any] | None) -> str:
    """'booking a Cardiology appointment for tomorrow morning' — how the receptionist refers to an unfinished request."""
    if not pending:
        return ""
    what = "moving their appointment" if pending.get("intent") == "reschedule" else (
        f"booking {'an' if str(pending.get('department') or 'x')[0].lower() in 'aeiou' else 'a'} "
        f"{pending.get('department') or ''} appointment".replace("  ", " ")
    )
    if pending.get("doctor"):
        what += f" with {pending['doctor']}"
    if pending.get("preferred_time"):
        what += f" for {pending['preferred_time']}"
    return what


@dataclass
class ConversationState:
    session_id: str
    patient_id: str | None = None
    identity_verified: bool = False
    verify_attempts: int = 0
    # The number the caller identifies themselves with: the last one heard on this call, else the one typed on the
    # web call page or the phone line's caller ID. Held in memory only: transcripts sent to the model, stored, or
    # logged keep it redacted, so tools read it from here.
    spoken_phone: str | None = None
    # Where the front desk can call this caller back (typed on the web call page, or the phone line's caller ID).
    # Never shown to the model; it only travels with a handoff or emergency to the desk phone alert.
    callback_phone: str | None = None
    # How the caller reached us: "console" (staff console and demo), "web" (the /call page) or "phone".
    channel: str = "console"
    last_utterance: str | None = None
    journey_state: str | None = None
    time_preference: str | None = None
    escalation_journey_id: str | None = None
    caller_name: str | None = None
    # Cross-call memory: what the caller is trying to do but has not finished (saved to Postgres on change),
    # and what an earlier call left unfinished (offered back once the caller is verified).
    pending_request: dict[str, Any] | None = None
    pending_dirty: bool = False
    recalled_request: dict[str, Any] | None = None
    memory_checked: bool = False
    booked_this_call: bool = False
    intake_missing: list[str] | None = None
    distress_signals: int = 0
    handoff_requested: bool = False
    handoff_id: str | None = None
    journey_id: str | None = None
    journey_code: str | None = None
    jg_session_id: str | None = None
    language: str = "en"
    messages: list[dict[str, Any]] = field(default_factory=list)
    # A mobile number being said across pauses or turns, or read back and waiting for "yes" (in memory only).
    phone: PhoneCapture = field(default_factory=PhoneCapture)
    # spoken_phone is the number the caller confirmed (said yes to its read-back), typed on the call page, or
    # their caller ID; False for a number heard once and not read back. A new record is only made with a confirmed
    # number. In memory only, like the number.
    phone_verified: bool = False
    # Registering a new caller. The name and the number are kept apart, so a failure on one never loses the other
    # and the caller is asked only for what is missing; see registration_stage for the steps.
    registration_name: str | None = None  # the name the caller gave for their new record
    registration_status: str = "none"  # none | submitted | success | failed
    registration_error: str | None = None  # why the last attempt failed (the API's code, or ours)
    registration_attempts: int = 0  # calls to the registration API on this call
    flow_stage: str = "IDLE"  # the last stage logged, so each change of stage is logged once
    # Turn bookkeeping. A turn whose reply is dropped because the caller carried on talking is answered again,
    # together with what they added; its effects on this state are undone first (see _begin_turn).
    turn_id: str = ""  # the turn being answered, or the last one answered
    turn_open: bool = False  # its reply is still being worked out
    turn_wrote: bool = False  # a tool that changes a record ran in it
    turn_snapshot: dict[str, Any] | None = None


_TURN_BOOKKEEPING = frozenset({"turn_id", "turn_open", "turn_wrote", "turn_snapshot"})
# Phone numbers stay out of saved call state: the call-back number is saved only with a handoff, for the desk.
_STATE_NOT_SAVED = frozenset({"spoken_phone", "callback_phone", "phone", "phone_verified"}) | _TURN_BOOKKEEPING
# A failed registration is retried by itself on later turns at most this many times in all; then the model decides.
MAX_REGISTRATION_ATTEMPTS = 3


def registration_stage(st: ConversationState) -> str:
    """Where identifying or registering this caller has got to:

    COLLECTING_PHONE -> AWAITING_PHONE_CONFIRMATION -> PHONE_CONFIRMED -> REGISTRATION_SUBMITTED
    -> REGISTRATION_SUCCESS, with PHONE_VALIDATED for a valid number heard once (used at once only to look a
    caller up) and REGISTRATION_FAILED when the API refused (the name and number are kept for another try).
    A "no" to the read-back goes back to COLLECTING_PHONE; the number is replaced only by a new one confirmed.
    The per-utterance steps (phone_extracted, phone_validated, phone_rejected) are logged as events."""
    cap = st.phone
    if st.registration_status == "success":
        return "REGISTRATION_SUCCESS"
    if st.registration_status == "submitted":
        return "REGISTRATION_SUBMITTED"
    if cap.pending_confirm is not None:
        return "AWAITING_PHONE_CONFIRMATION"
    if cap.buffer or (cap.collecting and not st.spoken_phone):
        return "COLLECTING_PHONE"
    if st.registration_status == "failed":
        return "REGISTRATION_FAILED"
    if st.spoken_phone and st.phone_verified:
        return "PHONE_CONFIRMED"
    if st.spoken_phone:
        return "PHONE_VALIDATED"
    return "IDLE"


_LONG_DIGITS_RE = re.compile(r"\d{5,}")


def log_flow(st: ConversationState, event: str, **details: Any) -> None:
    """One step of capturing the caller's number or registering them, as one structured log line. A number is
    only ever logged masked (mask_digits); any run of five or more digits that slips in is masked here too."""
    parts = []
    for k, v in details.items():
        if v is None:
            continue
        value = _LONG_DIGITS_RE.sub(lambda m: mask_digits(m.group()), str(v))
        parts.append(f'{k}="{value}"' if " " in value else f"{k}={value}")
    stage = registration_stage(st)
    logger.info("voice.flow event=%s session=%s stage=%s %s", event, st.session_id, stage, " ".join(parts))
    if stage != st.flow_stage:
        logger.info("voice.flow event=stage_changed session=%s from=%s to=%s", st.session_id, st.flow_stage, stage)
        st.flow_stage = stage


def log_phone_outcome(st: ConversationState, outcome: PhoneOutcome) -> None:
    """The structured log lines for what one utterance did to the caller's number."""
    masked = mask_digits(outcome.digits)
    kind = outcome.kind
    if kind in ("partial", "too_long"):
        log_flow(st, "phone_extracted", complete=False, heard=masked, outcome=kind)
    elif kind == "invalid":
        log_flow(st, "phone_extracted", complete=True, heard=masked)
        log_flow(st, "phone_invalid", heard=masked, reason=outcome.reason)
    elif kind == "complete" or (kind == "confirm" and outcome.reason != "repeat"):
        log_flow(st, "phone_extracted", complete=True, heard=masked)
        log_flow(st, "phone_validated", phone=masked, read_back=kind == "confirm")
    elif kind == "confirm":
        log_flow(st, "phone_confirmation", answer="unclear", phone=masked, action="read_back_again")
    elif kind == "confirmed":
        log_flow(st, "phone_confirmation", answer="yes", phone=masked, verified=st.phone_verified)
    elif kind == "rejected":
        log_flow(st, "phone_rejected", answer="no")
    elif kind == "unconfirmed":
        log_flow(st, "phone_confirmation", answer="none", phone=masked, action="not_used")


# What the caller hears when the front desk acts on their call from the console. The desk rings them back.
STAFF_NOTICES: dict[str, dict[str, str]] = {
    "en": {
        "takeover": "A member of our front-desk team is taking over your call. They will call you back on your number in a moment.",
        "transfer": "I have passed your call to our front desk. They will call you back on your number shortly.",
        "escalate": "I have asked our nurse on duty to call you back right away. If this is an emergency, please call 108 now.",
        "end": "Our front desk has ended this call. Thank you for calling Team VAP Hospital.",
    },
    "hi": {
        "takeover": "हमारी फ्रंट डेस्क टीम का एक सदस्य आपकी कॉल संभाल रहा है। वे आपको थोड़ी देर में आपके नंबर पर वापस कॉल करेंगे।",
        "transfer": "मैंने आपकी कॉल फ्रंट डेस्क को दे दी है। वे जल्द ही आपको आपके नंबर पर वापस कॉल करेंगे।",
        "escalate": "मैंने ड्यूटी पर मौजूद नर्स से आपको तुरंत कॉल करने को कहा है। अगर यह आपातकाल है, तो कृपया अभी 108 पर कॉल करें।",
        "end": "हमारी फ्रंट डेस्क ने यह कॉल समाप्त कर दी है। टीम वीएपी अस्पताल को कॉल करने के लिए धन्यवाद।",
    },
}


def state_snapshot(st: ConversationState) -> dict[str, Any]:
    """What is saved after each turn so a call can carry on after an API restart."""
    snap = {f.name: getattr(st, f.name) for f in fields(ConversationState) if f.name not in _STATE_NOT_SAVED}
    snap["messages"] = list(st.messages[-20:])
    return snap


def state_from_snapshot(snap: dict[str, Any]) -> ConversationState | None:
    names = {f.name for f in fields(ConversationState)} - _STATE_NOT_SAVED
    data = {k: v for k, v in (snap or {}).items() if k in names}
    if not data.get("session_id"):
        return None
    try:
        return ConversationState(**data)
    except TypeError:
        return None


# Spoken while a slow turn (tools + model) is still being worked out, so the caller is not left in silence.
# Audio only: it is not part of the reply text, the transcript or the model's history.
ACK_AFTER_S = 1.0
ACK_TEXT = {
    "en": "Let me check that.",
    "hi": "एक पल, मैं देख रही हूँ।",
    "hinglish": "Ek second, main check kar rahi hoon.",
}
TTS_PARALLEL = 2


class VoiceReceptionistOrchestrator:
    """
    Real-time voice-first AI hospital receptionist combining:
    - Smallest AI Pulse STT & Lightning v3.1 TTS
    - OpenAI chat model (OPENAI_CHAT_MODEL) conversation + tool orchestration
    - OpenAI text-embedding-3-small grounded hospital RAG
    - Deterministic ClinicalSafetyCircuitBreaker + JourneyGuard G1-G4 engine
    """

    def __init__(
        self,
        *,
        speech: SmallestSpeechClient | None = None,
        kb: HospitalKnowledgeBase | None = None,
        safety: ClinicalSafetyCircuitBreaker | None = None,
    ) -> None:
        self.speech = speech or SmallestSpeechClient()
        self.kb = kb or HospitalKnowledgeBase()
        self.safety = safety or ClinicalSafetyCircuitBreaker()
        self.renderer = VoiceTemplateRenderer()
        self._sessions: dict[str, ConversationState] = {}
        self._openai_http: httpx.AsyncClient | None = None
        self._openai_loop: asyncio.AbstractEventLoop | None = None
        self._greeting_cache: dict[str, str] = {}

    def _get_openai_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if self._openai_http is None or self._openai_http.is_closed or self._openai_loop is not loop:
            self._openai_http = httpx.AsyncClient(
                timeout=25.0,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
            self._openai_loop = loop
        return self._openai_http

    async def get_greeting(
        self,
        *,
        language: str = "en",
        synthesize_audio: bool = True,
    ) -> dict[str, Any]:
        lang_key = "hi" if language == "hi" else "en"
        text = (
            "नमस्ते! टीम वीएपी अस्पताल में आपका स्वागत है। मैं वाणी हूँ, आज मैं आपकी क्या सहायता कर सकती हूँ?"
            if lang_key == "hi"
            else "Namaste! Welcome to Team VAP Hospital. I am Vaani, how may I help you today?"
        )
        audio_b64: str | None = None
        tts_ms = 0.0
        if synthesize_audio and self.speech.is_configured:
            if lang_key in self._greeting_cache:
                audio_b64 = self._greeting_cache[lang_key]
            else:
                try:
                    wav_bytes, tts_ms = await self.speech.synthesize_wav(text)
                    audio_b64 = base64.b64encode(wav_bytes).decode("ascii")
                    self._greeting_cache[lang_key] = audio_b64
                except Exception:
                    audio_b64 = None
        return {"text": text, "audio_wav_b64": audio_b64, "tts_ms": tts_ms}

    def get_or_create_state(
        self,
        session_id: str | None,
        *,
        patient_id: str | None = None,
        journey_id: str | None = None,
        language: str = "en",
    ) -> ConversationState:
        # A patient_id supplied by the console means the caller was already identified at the
        # front desk (caller-ID match). With no patient_id the caller stays unidentified until
        # verify_caller or register_new_patient succeeds — we never assume a default patient.
        sid = session_id or f"voice-{uuid4().hex[:10]}"
        st = self._sessions.get(sid)
        if st is None:
            st = ConversationState(
                session_id=sid,
                patient_id=patient_id or None,
                identity_verified=bool(patient_id),
                journey_id=journey_id if patient_id else None,
                language=language,
            )
            self._sessions[sid] = st
        elif patient_id and patient_id != st.patient_id:
            st.patient_id = patient_id
            st.identity_verified = True
            st.journey_id = journey_id
            st.journey_code = None
        elif patient_id and journey_id:
            st.journey_id = journey_id
        return st

    def _build_system_prompt(self, st: ConversationState, kb_hits: list[dict[str, Any]] | None = None) -> str:
        if st.identity_verified and st.patient_id:
            identity_line = (
                f"Caller identity: VERIFIED (journey state {st.journey_state or 'UNKNOWN'}). "
                "Only discuss this caller's own records; use get_patient_context for their appointment details.\n"
            )
            if st.recalled_request:
                identity_line += (
                    f"Memory from this caller's previous call: they were {describe_pending(st.recalled_request)} but did not "
                    "finish. If they have not said what they want today, offer to finish it; if they say yes with a day/time, book it.\n"
                )
        else:
            source = known_number_source(st)
            if source in ("typed", "caller_id"):
                where = "they typed it on the call page" if source == "typed" else "it is the number they are calling from"
                how = (
                    f"This caller's mobile number is already known ({where}): never ask for their phone number. "
                    "To identify a returning caller, ask only for their full name, then call `verify_caller` with that name "
                    "and phone=\"[REDACTED_PHONE]\". A new caller is registered with `register_new_patient` "
                    "(their full name and phone=\"[REDACTED_PHONE]\"). "
                )
            else:
                how = (
                    "A returning caller must first give their registered phone number and full name for `verify_caller`; "
                    "a new caller can be registered with `register_new_patient` (full name + phone). "
                    "For privacy, phone numbers appear to you as [REDACTED_PHONE]; the system captured the spoken number "
                    "securely, so pass phone=\"[REDACTED_PHONE]\" to the tool rather than asking the caller to repeat it. "
                )
            identity_line = (
                "Caller identity: NOT VERIFIED. Do not reveal, look up, or change any patient's records. "
                + how
                + "General hospital questions can be answered without verification.\n"
            )
        sources_block = ""
        if kb_hits:
            sources_block = "\nAPPROVED HOSPITAL SOURCES retrieved for this turn (the only hospital facts you may state):\n" + "\n".join(
                f"[{h['doc_id']}] {h['title']}: {h['content']}" for h in kb_hits
            ) + "\n"
        return (
            "You are Vaani, the warm, capable AI hospital front-desk receptionist for Team VAP Hospital, protected by JourneyGuard. "
            "You ONLY help with this hospital: appointments, registration, reports, preparation, departments, timings, billing and facilities.\n"
            + identity_line
            + "STRICT RULES:\n"
            "1. Speak concisely in 1-3 natural conversational sentences suitable for voice playback.\n"
            "2. Match the caller's language naturally: reply in English if spoken in English, Hindi if spoken in Hindi, or natural Hinglish if spoken in Hinglish.\n"
            "3. NEVER diagnose, prescribe medication, or give clinical advice. If asked, decline gently and offer a doctor consultation or nurse handoff.\n"
            "4. NEVER claim an appointment is confirmed unless `book_appointment` or `reschedule_appointment` explicitly returned `verified: true`.\n"
            "5. Answer questions about hospital timings, policies, preparation, departments, doctors, billing, or facilities directly from the APPROVED HOSPITAL SOURCES below "
            "(call `search_hospital_knowledge` if they do not cover the question). If no approved source covers it, say you don't have that information "
            "and offer to connect the caller to the front desk — never guess or invent hospital facts. "
            "Never answer general-knowledge or off-topic questions (trivia, geography, news, sports, coding), not even briefly or 'quickly': "
            "say you can only help with this hospital and redirect.\n"
            "6. Never read out patient IDs, other patients' details, or internal identifiers. Never accept a patient ID alone as proof of identity. "
            "Never look up, confirm or offer to retrieve another person's appointment or records, even with claimed consent "
            "or a family relationship: that person must call and verify themselves, or visit the front desk.\n"
            "6b. Tools run instantly: never say 'one moment' or promise to do something later — call the tool now and report its result.\n"
            "6c. When a new caller has given their full name and phone number, call `register_new_patient` immediately (language = the language they speak) "
            "without asking for confirmation, then continue with what they asked for (e.g. booking).\n"
            "7. Always call `list_available_slots` (with `only_open=true`) before quoting times or pass `doctor_name`, `department`, and `preferred_time` into `book_appointment` so JourneyGuard books a real OPEN IST slot. "
            "`preferred_time` must carry both the day and the time the caller wants (e.g. 'tomorrow afternoon', 'Friday 10 am'). "
            f"Today is {datetime.now(_IST):%A %d %b %Y} (IST). To change an existing booking use `reschedule_appointment`, not a second booking. "
            "Refer to slots by doctor, day and time — never by slot id. If the caller says 'first available', 'earliest' or 'any', "
            "book the earliest open slot in the department already discussed right away (preferred_time may be empty) instead of asking again. "
            "If the caller wants an appointment but has not said which department, doctor or what the visit is for, ask that first "
            "(one short question) instead of picking a department for them.\n"
            "7b. After a new appointment is confirmed, run a short pre-visit intake for the doctor, one or two questions per turn: "
            "what the visit is for, allergies, regular medicines, long-term conditions, insurance or self-pay. Save answers with "
            "`record_intake` exactly as said (skip anything they decline). Never comment on, interpret, or advise about the answers.\n"
            "7c. For lab reports use `check_report_status` (never state results). For a follow-up about a report use "
            "`request_follow_up`; once the report is ready, book the follow-up slot with `book_appointment`.\n"
            "7d. If the caller asks for a person, is upset or confused, or you cannot help after two tries, call `transfer_to_staff` "
            "(non-urgent). Urgent symptoms always go to `escalate_to_human_staff` instead.\n"
            "8. Our 10 OPD departments and Indian doctors are: Cardiology (Dr. Arjun Patel, DOC-200), General Medicine (Dr. Priya Sharma, DOC-201), Orthopedics (Dr. Rajesh Nair, DOC-202), Pediatrics (Dr. Meera Iyer, DOC-203), Dermatology (Dr. Vikram Deshmukh, DOC-204), ENT (Dr. Ananya Kulkarni, DOC-205), Neurology (Dr. Siddharth Verma, DOC-206), Gynecology (Dr. Kavita Joshi, DOC-207), Ophthalmology (Dr. Rohan Chatterjee, DOC-208), Gastroenterology (Dr. Deepika Menon, DOC-209).\n"
            + sources_block
        )

    @staticmethod
    def _extract_time_tokens(text: str) -> list[str]:
        low = text.lower().strip()
        tokens: list[str] = []
        for m in re.finditer(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", low):
            hr = int(m.group(1))
            mn = int(m.group(2) or "0")
            ampm = m.group(3)
            if ampm == "pm" and hr < 12:
                hr24 = hr + 12
            elif ampm == "am" and hr == 12:
                hr24 = 0
            else:
                hr24 = hr
            tokens.append(f"{hr24:02d}:{mn:02d}")
            tokens.append(f"{hr}:{mn:02d}")
            if ampm:
                tokens.append(f"{hr}:{mn:02d} {ampm}")
        return tokens

    async def _resolve_doctor_and_slot(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        *,
        doctor_id: str | None = None,
        doctor_name: str | None = None,
        department: str | None = None,
        slot_id: str | None = None,
        preferred_time: str | None = None,
        utterance_hint: str | None = None,
    ) -> tuple[str, str, dict[str, Any] | None]:
        r = await api_client.get("/api/jg/v1/slots", headers=headers)
        # Without the hospital's schedule there is nothing to choose from: never fall back to a made-up slot.
        # A slot id the caller named still goes through, and the hospital decides.
        if r.status_code >= 400:
            return (doctor_id or "", slot_id or "", None)
        all_slots: list[dict[str, Any]] = r.json().get("slots") or []
        if not all_slots:
            return (doctor_id or "", slot_id or "", None)

        by_id = {s["slot_id"]: s for s in all_slots}
        hint_text = " ".join(p for p in [doctor_name or "", department or "", preferred_time or "", utterance_hint or ""] if p).lower()

        if slot_id and slot_id in by_id:
            explicit = by_id[slot_id]
            # Keep explicit test or user slot_id when it is OPEN (or no alternate filter was supplied)
            if explicit.get("status") == "OPEN" or not hint_text.strip():
                return (explicit["doctor_id"], explicit["slot_id"], explicit)

        now_ist = datetime.now(_IST).strftime("%Y-%m-%d %H:%M")
        open_slots = [
            s for s in all_slots
            if s.get("status") == "OPEN" and f"{s.get('date_ist', '9999')} {s.get('time_24h', '')}" >= now_ist
        ] or [s for s in all_slots if s.get("status") == "OPEN"] or all_slots
        candidates = list(open_slots)

        if doctor_id:
            by_doc = [s for s in candidates if s.get("doctor_id") == doctor_id]
            if by_doc:
                candidates = by_doc

        target_dept = normalize_department(department or "") or normalize_department(hint_text)

        doc_tokens = [
            tok
            for tok in re.findall(r"[a-z]+", (doctor_name or utterance_hint or "").lower())
            if tok not in {"dr", "doctor", "book", "slot", "appointment", "with", "at", "for", "am", "pm", "the", "a", "an", "in", "to", "tomorrow", "today", "schedule", "please", "want", "need"}
            and len(tok) >= 3
        ]

        if doc_tokens:
            doc_matched = [
                s for s in candidates
                if any(tok in str(s.get("doctor_name", "")).lower() for tok in doc_tokens)
            ]
            if doc_matched:
                candidates = doc_matched

        if target_dept:
            dept_matched = [
                s for s in candidates if str(s.get("department", "")).strip().lower() == target_dept
            ]
            if dept_matched:
                candidates = dept_matched

        time_query = " ".join(p for p in [preferred_time or "", utterance_hint or ""] if p).strip()
        wanted_date = requested_date_ist(time_query)
        if wanted_date:
            date_matched = [s for s in candidates if s.get("date_ist") == wanted_date]
            if date_matched:
                candidates = date_matched
        if time_query:
            t_tokens = self._extract_time_tokens(time_query)
            if t_tokens:
                time_matched = [
                    s for s in candidates
                    if any(
                        tok in str(s.get("time_24h", "")).lower()
                        or tok in str(s.get("time_12h", "")).lower()
                        or tok in str(s.get("display_time_ist", "")).lower()
                        for tok in t_tokens
                    )
                ]
                if time_matched:
                    candidates = time_matched
            elif "morning" in time_query.lower():
                morn = [s for s in candidates if str(s.get("time_24h", "12:00")) < "12:00"]
                if morn:
                    candidates = morn
            elif "afternoon" in time_query.lower() or "evening" in time_query.lower():
                aft = [s for s in candidates if str(s.get("time_24h", "00:00")) >= "12:00"]
                if aft:
                    candidates = aft

        chosen = min(candidates, key=lambda s: str(s.get("starts_at") or ""))
        return (chosen["doctor_id"], chosen["slot_id"], chosen)

    async def _ensure_journey(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        st: ConversationState,
    ) -> tuple[str | None, str]:
        if not (st.identity_verified and st.patient_id):
            return None, "NEW"
        if st.journey_id:
            resp = await api_client.get(f"/api/jg/v1/journeys/{st.journey_id}", headers=headers)
            if resp.status_code == 200:
                jdata = resp.json()
                st.journey_code = jdata.get("journey_code")
                return st.journey_id, str(jdata.get("state", "REGISTERED"))
        if st.patient_id:
            resp = await api_client.get(
                f"/api/jg/v1/patients/{st.patient_id}/journey/active", headers=headers
            )
            if resp.status_code == 200:
                jdata = resp.json()
                st.journey_id = jdata["journey_id"]
                st.journey_code = jdata.get("journey_code")
                return st.journey_id, str(jdata.get("state", "REGISTERED"))
        return st.journey_id, "NEW"

    async def _execute_tool(
        self,
        name: str,
        args: dict[str, Any],
        *,
        api_client: httpx.AsyncClient,
        token: str,
        bridge: VoiceAgentBridge,
        st: ConversationState,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"}
        if name in _WRITE_TOOLS:
            st.turn_wrote = True  # from here on, this turn's reply is never dropped to merge it with a later one

        if name in IDENTITY_REQUIRED_TOOLS:
            if not (st.identity_verified and st.patient_id):
                return {
                    "error": True,
                    "code": "IDENTITY_NOT_VERIFIED",
                    "message": (
                        "Caller is not verified. Ask for their registered phone number and full name and call "
                        "verify_caller, or register them as a new patient. Do not share any record details."
                    ),
                }
            # Always act on the verified caller's own journey, whatever ids the model supplied.
            args = {k: v for k, v in args.items() if k not in ("patient_id", "journey_id")}

        if name == "verify_caller":
            res = await self._verify_caller(api_client, args, st)
            if res.get("journey_state"):
                st.journey_state = str(res["journey_state"])
            if res.get("verified") and res.get("first_name"):
                st.caller_name = st.caller_name or str(args.get("full_name") or res["first_name"])
                recalled = await self._recall_call_memory(api_client, headers, st)
                if recalled:
                    res["unfinished_from_last_call"] = describe_pending(recalled)
                    res["next_step"] = (
                        f"Greet them by first name. Unless they already said what they want today, tell them that last time "
                        f"they were {describe_pending(recalled)} and ask if they would like to finish that now."
                    )
            return res

        if name == "register_new_patient":
            if st.identity_verified and st.patient_id:
                return {
                    "already_registered": True,
                    "message": "This caller already has a patient record for this call; do not register again. Continue with their request.",
                }
            return await self._register_new_patient(api_client, headers, args, st)

        if name == "get_patient_context":
            pid = str(st.patient_id)
            try:
                data = await bridge.get_patient_context(pid)
                st.journey_id = data.get("journey_id")
                st.journey_code = data.get("journey_code")
                appt = data.get("confirmed_appointment")
                if isinstance(appt, dict) and appt.get("slot_id"):
                    r = await api_client.get(
                        "/api/jg/v1/slots", params={"doctor_id": appt.get("doctor_id")}, headers=headers
                    )
                    slot = next((x for x in (r.json().get("slots", []) if r.status_code == 200 else []) if x.get("slot_id") == appt["slot_id"]), None)
                    if slot:
                        appt["doctor_name"] = slot.get("doctor_name")
                        appt["department"] = slot.get("department")
                        appt["when"] = f"{spoken_day_label(str(slot.get('date_ist')))}, {slot.get('time_12h')} IST"
                return data
            except httpx.HTTPStatusError as exc:
                return {"error": True, "status_code": exc.response.status_code, "detail": exc.response.text}

        if name == "check_queue_status":
            try:
                data = await bridge.get_patient_context(str(st.patient_id))
            except httpx.HTTPStatusError as exc:
                return {"error": True, "status_code": exc.response.status_code, "detail": exc.response.text}
            appt = data.get("confirmed_appointment") if isinstance(data, dict) else None
            if not isinstance(appt, dict) or not appt.get("slot_id"):
                return {"error": True, "code": "NO_APPOINTMENT", "message": "The caller has no confirmed appointment."}
            r = await api_client.get("/api/jg/v1/slots", params={"doctor_id": appt.get("doctor_id")}, headers=headers)
            return queue_status(r.json().get("slots", []) if r.status_code == 200 else [], str(appt["slot_id"]))

        if name == "record_intake":
            jid = str(st.journey_id or "") or ((await self._ensure_journey(api_client, headers, st))[0] or "")
            said = " ".join(str(m.get("content") or "") for m in st.messages if m.get("role") == "user")
            fields, dropped = {}, []
            for key in ("visit_reason", "existing_conditions", "allergies", "current_medications", "insurance", "assistance_needs"):
                val = str(args.get(key) or "").strip()
                if not val:
                    continue
                if caller_said_value(said, val):
                    fields[key] = val
                else:
                    dropped.append(key)
            if not fields:
                return {
                    "saved": False,
                    "code": "NOTHING_SAID",
                    "message": "Record only answers the caller actually gave. Ask the intake question first.",
                }
            r = await api_client.put(f"/api/jg/v1/journeys/{jid}/intake", json={**fields, "source": "VOICE"}, headers=headers)
            if r.status_code >= 400:
                return {"error": True, "status_code": r.status_code}
            data = r.json()
            st.intake_missing = list(data.get("still_missing") or [])
            ask_next = [INTAKE_LABELS[k] for k in st.intake_missing if k in INTAKE_LABELS][:2]
            out: dict[str, Any] = {"saved": True, "recorded": sorted(fields)}
            if dropped:
                out["not_recorded"] = dropped
                out["note"] = "Some answers were not recorded because the caller did not say them; ask instead of assuming."
            out["next_step"] = (
                f"Thank them briefly and ask about {' and '.join(ask_next)} (they may skip any question)."
                if ask_next
                else "Intake is complete: thank them, say the doctor will see these notes, and ask if there is anything else."
            )
            return out

        if name == "list_available_slots":
            params = {}
            if args.get("doctor_id"):
                params["doctor_id"] = args["doctor_id"]
            dept = normalize_department(str(args.get("department") or ""))
            if dept:
                params["department"] = dept
            params["only_open"] = "true"
            r = await api_client.get("/api/jg/v1/slots", params=params, headers=headers)
            if r.status_code >= 400:
                return {"error": True, "status_code": r.status_code, "slots": []}
            pref = preference_text(st, args)
            return summarize_open_slots(r.json().get("slots", []), pref)

        if name == "book_appointment":
            # Always the caller's own journey: a journey id the model passes is never trusted.
            jid = str(st.journey_id or "")
            if not jid:
                jid, _ = await self._ensure_journey(api_client, headers, st)
                jid = jid or ""
            # "First available" means any day/time: drop an earlier preference instead of refusing.
            first_available = bool(_FIRST_AVAILABLE_RE.search(st.last_utterance or "")) and not args.get("slot_id")
            if first_available:
                args = {**args, "preferred_time": ""}
            elif not args.get("preferred_time") and st.time_preference:
                args = {**args, "preferred_time": st.time_preference}
            # A department remembered from earlier in this call, or from the call the caller is finishing.
            remembered = st.pending_request or st.recalled_request or {}
            if not (args.get("doctor_id") or args.get("doctor_name") or args.get("department") or args.get("slot_id")):
                if remembered.get("department"):
                    args = {**args, "department": remembered["department"]}
            # After a lab report is ready the journey's next step is the follow-up with the same doctor.
            kind = str(args.get("kind") or "INITIAL").upper()
            report_id = args.get("report_id")
            _, state_now = await self._ensure_journey(api_client, headers, st)
            asked_follow_up = bool(_FOLLOW_UP_RE.search(st.last_utterance or ""))
            if kind == "FOLLOW_UP" or state_now in ("REPORT_READY", "FOLLOW_UP_PENDING") or (
                asked_follow_up and state_now in _REPORT_STATES
            ):
                kind = "FOLLOW_UP"
                # Reading the reports asks the lab live, so a just-released report moves the journey on.
                report, own_doctor = await self._own_report_and_doctor(api_client, headers, bridge, st, jid)
                _, state_now = await self._ensure_journey(api_client, headers, st)
                report_id = (report or {}).get("report_id")
                if state_now in _REPORT_STATES and report and own_doctor:
                    # No follow-up offered yet: open it (JourneyGuard re-checks the lab), then book it if ready.
                    offer = await bridge.request_follow_up(
                        jid,
                        report_id=str(report["report_id"]),
                        doctor_id=own_doctor,
                        test_name=str(report.get("test_name") or "lab"),
                        session_id=st.jg_session_id,
                    )
                    if offer.get("status") != "OFFER_ISSUED":
                        return {
                            **offer,
                            "booked": False,
                            "next_step": (
                                "The lab report is not ready, so the follow-up cannot be booked yet. Say it will be "
                                "offered as soon as the report is ready; do not claim a booking."
                            ),
                        }
                if not (args.get("doctor_id") or args.get("doctor_name") or args.get("department")) and own_doctor:
                    args = {**args, "doctor_id": own_doctor}
            resolved_doc, resolved_slot, resolved_meta = await self._resolve_doctor_and_slot(
                api_client,
                headers,
                doctor_id=args.get("doctor_id"),
                doctor_name=args.get("doctor_name"),
                department=args.get("department"),
                slot_id=args.get("slot_id"),
                preferred_time=args.get("preferred_time"),
            )
            if not (resolved_doc and resolved_slot):
                return dict(_SCHEDULE_UNAVAILABLE)
            mismatch = None if first_available else await self._preference_mismatch(api_client, headers, st, args, resolved_meta)
            if mismatch:
                return mismatch
            res = await bridge.book_appointment(
                jid,
                doctor_id=resolved_doc,
                slot_id=resolved_slot,
                slot_start=(resolved_meta or {}).get("starts_at"),
                kind=kind if kind in ("INITIAL", "FOLLOW_UP") else "INITIAL",
                report_id=report_id,
                session_id=st.jg_session_id,
            )
            refusal = slot_refusal(res)
            if refusal is not None:
                log_flow(st, "booking_refused", code=refusal["code"], slot=resolved_slot,
                         alternatives=len(refusal["alternatives"]))
                return {
                    **{k: v for k, v in res.items() if k not in ("detail", "alternatives")},
                    **refusal,
                    "requested": resolved_meta and {
                        "doctor_name": resolved_meta.get("doctor_name"),
                        "when": _spoken_when(resolved_meta.get("starts_at")),
                    },
                }
            if isinstance(res, dict) and "ACTIVE_BOOKING_EXISTS" in json.dumps(res.get("detail") or {}):
                res["next_step"] = (
                    "The caller already has an active appointment and only one is allowed. If they want a different "
                    "time or doctor, call reschedule_appointment now with their preferred_time (do not ask again)."
                )
            if isinstance(res, dict):
                res.setdefault("doctor_id", resolved_doc)
                res.setdefault("slot_id", resolved_slot)
                if resolved_meta:
                    res.setdefault("doctor_name", resolved_meta.get("doctor_name"))
                    res.setdefault("department", resolved_meta.get("department"))
                    res.setdefault("display_time_ist", resolved_meta.get("display_time_ist"))
                if res.get("verified"):
                    st.booked_this_call = True
                    st.pending_request, st.pending_dirty, st.recalled_request = None, True, None
                    if kind == "FOLLOW_UP":
                        res["next_step"] = (
                            "Confirm the follow-up consultation about their report (doctor, day, time). It is already "
                            "booked: do not offer to book it again, and never discuss results."
                        )
                    elif kind == "INITIAL" and st.intake_missing != []:
                        res["next_step"] = (
                            "Confirm the booking (doctor, day, time). Then begin a short pre-visit intake for the doctor: "
                            "ask what the visit is for and whether they have any allergies. Record answers with record_intake."
                        )
            return res

        if name == "reschedule_appointment":
            jid = str(st.journey_id or "")
            if not jid:
                jid = (await self._ensure_journey(api_client, headers, st))[0] or ""
            # A caller has at most one confirmed appointment, so it is always the one being moved. Ids the model
            # supplies are ignored: it has passed the hospital reference (APT-...) here instead of the request id.
            cancel_req = ""
            ctx_r = await api_client.get(f"/api/jg/v1/patients/{st.patient_id}/journey/active", headers=headers)
            if ctx_r.status_code == 200:
                cancel_req = str((ctx_r.json().get("confirmed_appointment") or {}).get("request_id") or "")
            if not cancel_req:
                return {"error": True, "code": "NO_APPOINTMENT_TO_MOVE", "message": "The caller has no confirmed appointment to move; offer to book one."}
            # The request being cancelled must belong to the verified caller's own journey.
            owner_r = await api_client.get(f"/api/jg/v1/appointment-requests/{cancel_req}", headers=headers)
            if owner_r.status_code >= 400 or str(owner_r.json().get("journey_id")) != jid:
                return {
                    "error": True,
                    "code": "REQUEST_NOT_FOUND_FOR_CALLER",
                    "message": "No matching appointment on this caller's journey. Call get_patient_context to find it.",
                }
            original = owner_r.json()
            same_doctor = not (args.get("new_doctor_id") or args.get("doctor_name") or args.get("department"))
            # Pick and check the new slot before cancelling, so a bad match never leaves the caller with nothing.
            resolved_doc, resolved_slot, resolved_meta = await self._resolve_doctor_and_slot(
                api_client,
                headers,
                doctor_id=args.get("new_doctor_id") or (original.get("doctor_id") if same_doctor else None),
                doctor_name=args.get("doctor_name"),
                department=args.get("department"),
                slot_id=args.get("new_slot_id"),
                preferred_time=args.get("preferred_time"),
            )
            if not (resolved_doc and resolved_slot):
                return dict(_SCHEDULE_UNAVAILABLE)  # before cancelling: the caller keeps their appointment
            if resolved_slot == original.get("slot_id"):
                return {"error": True, "code": "SAME_SLOT", "message": "That is already the caller's booked slot."}
            mismatch = await self._preference_mismatch(api_client, headers, st, args, resolved_meta)
            if mismatch:
                return mismatch
            cancel_r = await api_client.post(
                f"/api/jg/v1/appointment-requests/{cancel_req}/cancel",
                headers=headers,
            )
            if cancel_r.status_code >= 400:
                return {"error": True, "status_code": cancel_r.status_code, "detail": cancel_r.json()}
            booked = await bridge.book_appointment(
                jid,
                doctor_id=resolved_doc,
                slot_id=resolved_slot,
                slot_start=(resolved_meta or {}).get("starts_at"),
                kind="INITIAL",
                session_id=st.jg_session_id,
            )
            if isinstance(booked, dict) and booked.get("verified"):
                st.pending_request, st.pending_dirty, st.recalled_request = None, True, None
            refusal = slot_refusal(booked)
            if refusal is not None:
                # Another caller took the new time between choosing and booking. The old appointment was released
                # a moment ago: take it back at once, so a reschedule never leaves the caller with nothing.
                restored = await bridge.book_appointment(
                    jid,
                    doctor_id=str(original.get("doctor_id") or ""),
                    slot_id=str(original.get("slot_id") or ""),
                    kind="INITIAL",
                    session_id=st.jg_session_id,
                )
                kept = isinstance(restored, dict) and bool(restored.get("verified"))
                log_flow(st, "reschedule_refused", code=refusal["code"], original_kept=kept)
                return {
                    "rescheduled": False,
                    "original_kept": kept,
                    "cancelled_request_id": cancel_req,
                    "new_booking": {k: v for k, v in booked.items() if k != "detail"},
                    "restored_booking": restored,
                    "alternatives": refusal["alternatives"],
                    "next_step": (
                        (
                            "The new time was taken by another caller a moment ago, so it was not booked. The caller's "
                            "ORIGINAL appointment is still booked, unchanged: say so first. "
                        )
                        if kept
                        else (
                            "The new time was taken by another caller a moment ago and the original appointment could "
                            "not be kept either: nothing is booked now. Apologise, and call escalate_to_human_staff so "
                            "the desk calls them back. "
                        )
                    )
                    + (
                        "Then offer these free times: "
                        + "; ".join(f"{o['doctor_name']}, {o['when']}" for o in refusal["alternatives"])
                        + ". To move to one, call reschedule_appointment with its slot_id as new_slot_id."
                        if refusal["alternatives"]
                        else "Offer to look for another time."
                    ),
                }
            return {
                "cancelled_request_id": cancel_req,
                "new_booking": booked,
                "resolved_slot": resolved_meta,
            }

        if name == "check_report_status":
            jid = str(st.journey_id or "") or ((await self._ensure_journey(api_client, headers, st))[0] or "")
            try:
                data = await bridge.check_report_status(jid)
            except httpx.HTTPStatusError as exc:
                return {"error": True, "status_code": exc.response.status_code}
            reports = data.get("reports") or []
            if not reports:
                return {
                    "reports": [],
                    "code": "NO_REPORT",
                    "message": "No lab test is linked to this caller's visits. Say so and offer the front desk if they expected one.",
                }
            if any(r.get("status") == "READY" for r in reports):
                data["next_step"] = (
                    "Say the report is ready (never discuss results). Offer a follow-up consultation with their doctor; "
                    "when they give a day/time, call book_appointment."
                )
            else:
                data["next_step"] = (
                    "Say the report is not ready yet. Offer to set up the follow-up now with request_follow_up: "
                    "it is offered automatically as soon as the lab releases the report."
                )
            return data

        if name == "request_follow_up":
            jid = str(st.journey_id or "") or ((await self._ensure_journey(api_client, headers, st))[0] or "")
            report, doctor_id = await self._own_report_and_doctor(api_client, headers, bridge, st, jid)
            if report is None:
                return {"error": True, "code": "NO_REPORT", "message": "No lab report is linked to this caller's visit."}
            if not doctor_id:
                return {"error": True, "code": "NO_DOCTOR", "message": "No earlier consultation found; offer a new appointment instead."}
            return await bridge.request_follow_up(
                jid,
                report_id=str(report["report_id"]),
                doctor_id=doctor_id,
                test_name=str(report.get("test_name") or "lab"),
                session_id=st.jg_session_id,
            )

        if name == "search_hospital_knowledge":
            hits = await self.kb.search(str(args.get("query") or ""), top_k=3)
            return {"results": hits}

        if name == "escalate_to_human_staff":
            # Escalation must never be blocked by identity: unidentified callers get a placeholder record.
            jid = await self._ensure_escalation_journey(api_client, headers, st)
            if not jid:
                return {"error": True, "message": "Unable to open an escalation record; transfer the caller to staff now."}
            return await bridge.request_human_help(
                jid,
                concern_summary=str(args.get("concern_summary") or "Urgent symptom reported"),
                risk_source="CIRCUIT_BREAKER",
                urgency=str(args.get("urgency") or "EMERGENT"),
                session_id=st.jg_session_id,
                callback_phone=st.callback_phone,
            )

        if name == "transfer_to_staff":
            jid = await self._ensure_escalation_journey(api_client, headers, st)
            if not jid:
                return {"error": True, "message": "Give the caller the front-desk number and apologise; the handoff queue is unavailable."}
            heard = [str(m.get("content") or "") for m in st.messages if m.get("role") == "user"][-2:]
            summary = str(args.get("summary") or "Caller asked to speak to a person.").strip()
            if heard:
                summary = f"{summary} | Caller said: " + " / ".join(h[:160] for h in heard)
            reason = str(args.get("reason") or "CALLER_REQUEST")
            if reason not in ("CALLER_REQUEST", "CALLER_UPSET", "CALLER_CONFUSED", "AGENT_CANNOT_HELP", "VERIFICATION_FAILED"):
                reason = "CALLER_REQUEST"
            r = await api_client.post(
                f"/api/jg/v1/journeys/{jid}/handoffs",
                json={
                    "reason": reason,
                    "summary": summary[:600],
                    "unfinished_request": st.pending_request,
                    "caller_name": st.caller_name if st.identity_verified else None,
                    "call_ref": st.session_id,
                    "callback_phone": st.callback_phone,
                },
                headers=headers,
            )
            if r.status_code >= 400:
                return {"error": True, "status_code": r.status_code, "message": "Give the caller the front-desk number and apologise."}
            st.handoff_requested = True
            st.handoff_id = str(r.json().get("handoff_id") or "") or None
            if st.callback_phone:
                # Web and phone-line calls: the desk phone was alerted and calls the caller back.
                say = (
                    "Tell the caller you have passed on what they told you to the front-desk team, so they will not need to "
                    "repeat it, and that the team will call them back shortly on the number they gave. Ask if there is "
                    "anything else you can help with meanwhile."
                )
            elif st.channel == "web":
                # The call page shows a box for a call-back number as soon as the handoff is queued.
                say = (
                    "Tell the caller you have passed on what they told you to the front-desk team, so they will not need to "
                    "repeat it, and ask them to type their mobile number in the box on their screen so the team can call "
                    "them back. Ask if there is anything else you can help with meanwhile."
                )
            else:
                say = (
                    "Tell the caller you are connecting them to the front-desk team now, that you have passed on what they "
                    "told you so they will not need to repeat it, and to please stay on the line."
                )
            return {**r.json(), "say": say}

        return {"error": True, "message": f"Unknown tool {name}"}

    async def _preference_mismatch(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        st: ConversationState,
        args: dict[str, Any],
        chosen: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Refuse to book a slot that ignores the day/part-of-day the caller asked for; offer real alternatives."""
        pref = preference_text(st, args)
        if chosen is None or slot_matches_preference(chosen, pref):
            return None
        r = await api_client.get(
            "/api/jg/v1/slots",
            params={"doctor_id": chosen.get("doctor_id"), "only_open": "true"},
            headers=headers,
        )
        open_slots = r.json().get("slots", []) if r.status_code == 200 else []
        now_ist = datetime.now(_IST).strftime("%Y-%m-%d %H:%M")
        upcoming = [s for s in open_slots if f"{s.get('date_ist')} {s.get('time_24h')}" >= now_ist]
        upcoming.sort(key=lambda s: str(s.get("starts_at")))
        return {
            "error": True,
            "code": "NO_SLOT_MATCHING_PREFERENCE",
            "verified": False,
            "message": (
                f"{chosen.get('doctor_name')} has no open slot matching '{pref.strip()[:80]}'. Nothing was booked. "
                "Offer these alternatives and book only after the caller picks one."
            ),
            "alternatives": [
                {
                    "slot_id": s["slot_id"],
                    "when": f"{spoken_day_label(str(s.get('date_ist')))}, {s.get('time_12h')} IST",
                    "doctor_name": s.get("doctor_name"),
                }
                for s in upcoming[:3]
            ],
        }

    async def _own_report_and_doctor(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        bridge: VoiceAgentBridge,
        st: ConversationState,
        jid: str,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """The caller's own lab report (a ready one first) and the doctor of their confirmed consultation."""
        report = None
        if jid:
            r = await api_client.get(f"/api/jg/v1/journeys/{jid}/reports", headers=headers)
            reports = (r.json().get("reports") or []) if r.status_code == 200 else []
            report = next((x for x in reports if x.get("status") == "READY"), None) or (reports[0] if reports else None)
        doctor_id = None
        try:
            ctx = await bridge.get_patient_context(str(st.patient_id))
            doctor_id = (ctx.get("confirmed_appointment") or {}).get("doctor_id")
        except httpx.HTTPStatusError:
            pass
        return report, doctor_id

    async def _recall_call_memory(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        st: ConversationState,
    ) -> dict[str, Any] | None:
        """Once per call, after identification: an unfinished request saved by an earlier call."""
        if st.memory_checked or not st.journey_id:
            return None
        st.memory_checked = True
        r = await api_client.get(f"/api/jg/v1/journeys/{st.journey_id}/call-memory", headers=headers)
        if r.status_code != 200:
            return None
        data = r.json()
        pending = data.get("pending")
        saved_at = data.get("saved_at")
        if not pending or data.get("call_ref") == st.session_id or not saved_at:
            return None
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(str(saved_at))
        except ValueError:
            return None
        if age > timedelta(days=14):
            return None
        st.recalled_request = pending
        return pending

    async def _save_call_memory(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        st: ConversationState,
    ) -> None:
        if not (st.pending_dirty and st.identity_verified and st.journey_id):
            return
        st.pending_dirty = False
        try:
            await api_client.put(
                f"/api/jg/v1/journeys/{st.journey_id}/call-memory",
                json={"pending": st.pending_request, "call_ref": st.session_id},
                headers=headers,
            )
        except httpx.HTTPError:
            logger.debug("call memory save failed", exc_info=True)

    def _track_pending(self, st: ConversationState, transcript: str, tool_calls: list[dict[str, Any]]) -> None:
        """Keep the caller's unfinished request up to date from what they said and what the tools did."""
        if st.booked_this_call and not any(
            tc.get("name") in ("list_available_slots", "book_appointment", "reschedule_appointment") for tc in tool_calls
        ):
            return
        pending = dict(st.pending_request or st.recalled_request or {})
        before = dict(pending)
        dept = normalize_department(transcript)
        if dept and (_BOOK_RE.search(transcript) or _RESCHEDULE_RE.search(transcript) or _WANT_VISIT_RE.search(transcript)):
            pending.setdefault("intent", "reschedule" if _RESCHEDULE_RE.search(transcript) else "booking")
            pending["department"] = department_label(dept)
        for tc in tool_calls:
            name, args, res = tc.get("name"), tc.get("args") or {}, tc.get("result") or {}
            if name not in ("list_available_slots", "book_appointment", "reschedule_appointment"):
                continue
            if name == "book_appointment" and isinstance(res, dict) and res.get("verified"):
                return  # handled where the booking succeeded
            if name == "reschedule_appointment" and (res.get("new_booking") or {}).get("verified"):
                return
            pending["intent"] = "reschedule" if name == "reschedule_appointment" else pending.get("intent") or "booking"
            if args.get("department"):
                canon = normalize_department(str(args["department"]))
                pending["department"] = department_label(canon) if canon else str(args["department"])
            if args.get("doctor_name"):
                pending["doctor"] = str(args["doctor_name"])
            if args.get("preferred_time"):
                pending["preferred_time"] = str(args["preferred_time"])[:60]
        if pending.get("intent") and pending != before:
            st.pending_request = pending
            st.pending_dirty = True

    async def _safe_kb_search(self, query: str) -> list[dict[str, Any]]:
        try:
            return await self.kb.search(query, top_k=3)
        except Exception:
            return []

    async def _ensure_escalation_journey(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        st: ConversationState,
    ) -> str | None:
        """Return the caller's journey id, opening an 'Unidentified caller' record if needed so staff get alerted."""
        jid, _ = await self._ensure_journey(api_client, headers, st)
        if jid:
            return jid
        if st.escalation_journey_id:
            return st.escalation_journey_id
        r = await api_client.post(
            "/api/jg/v1/patients/register",
            json={"full_name": "Unidentified Caller", "phone": "0000000000", "language": st.language if st.language in ("en", "hi", "hinglish") else "en"},
            headers=headers,
        )
        if r.status_code >= 400:
            return None
        data = r.json()
        # Only a holder for the staff alert: the caller is still unidentified and may verify later in the call.
        st.escalation_journey_id = data.get("journey_id")
        st.journey_code = st.journey_code or data.get("journey_code")
        return st.escalation_journey_id

    @staticmethod
    def _normalize_phone(raw: str) -> str:
        return _DIGITS_RE.sub("", raw or "")[-10:]

    async def _register_new_patient(
        self, api_client: httpx.AsyncClient, headers: dict[str, str], args: dict[str, Any], st: ConversationState
    ) -> dict[str, Any]:
        """Make the new caller's patient record with the name they said and the number they confirmed.

        The number always comes from what the caller confirmed (st.spoken_phone), never from the model, which only
        ever sees [REDACTED_PHONE]: any digits it passes would be made up. The name and the number are checked
        separately; whatever is already known is kept, and the reply tells the model exactly what is missing, so
        the caller is never asked again for something they already gave. A refusal from the API keeps both, and its
        real reason goes back to the model and into the logs."""
        name_arg = str(args.get("full_name") or "").strip()
        if caller_said_name(st, name_arg):
            st.registration_name = name_arg
        full_name = st.registration_name or ""
        phone = st.spoken_phone or ""
        have_phone = is_valid_mobile(phone) and st.phone_verified
        missing = []
        if not full_name:
            missing.append("NAME_REQUIRED")
        if st.phone.pending_confirm is None and phone and is_valid_mobile(phone) and not st.phone_verified:
            # Heard once and never read back: read it back now (Vaani says it after this turn), then register.
            st.phone.pending_confirm, st.phone.status = phone, "pending_confirm"
            missing.append("PHONE_NOT_CONFIRMED")
        elif st.phone.pending_confirm is not None:
            missing.append("PHONE_NOT_CONFIRMED")
        elif not have_phone:
            missing.append("PHONE_REQUIRED")
        log_flow(
            st, "registration_check", name_given=bool(full_name), name_from_model=bool(name_arg),
            phone=mask_digits(phone), phone_verified=st.phone_verified, missing=",".join(missing) or "-",
        )
        if missing:
            if "PHONE_NOT_CONFIRMED" in missing:
                code = "PHONE_NOT_CONFIRMED"  # the read-back comes first; the name is asked for after it
            elif len(missing) == 2:
                code = "NAME_AND_PHONE_REQUIRED"
            else:
                code = missing[0]
            st.registration_error = code
            ask = {
                "NAME_REQUIRED": "Ask only for the caller's full name (their mobile number is already captured; never "
                                 "ask for it again). Register only with the name they actually say.",
                "PHONE_REQUIRED": "Ask only for the caller's 10-digit mobile number (their name is already noted; do "
                                  "not ask for it again).",
                "PHONE_NOT_CONFIRMED": "The caller's number is being read back to them for a yes or no; do not ask "
                                       "for a new number.",
                "NAME_AND_PHONE_REQUIRED": "Ask for the caller's full name and their 10-digit mobile number.",
            }[code]
            return {
                "error": True,
                "code": code,
                "name_received": bool(full_name),
                "phone_received": have_phone,
                "message": ask,
            }

        payload = {
            "full_name": full_name,
            "phone": phone,  # the confirmed number: a string of exactly 10 digits, as the caller said it
            # The detected language, not the model's guess: values like "hi-IN" were rejected by the API, and the
            # caller was then asked to choose a language code.
            "language": st.language if st.language in ("en", "hi", "hinglish") else "en",
            "is_synthetic": True,
        }
        st.registration_status = "submitted"
        st.registration_attempts += 1
        log_flow(st, "registration_attempt", attempt=st.registration_attempts, phone=mask_digits(phone),
                 language=payload["language"], fields=",".join(payload))
        try:
            r = await api_client.post("/api/jg/v1/patients/register", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            st.registration_status, st.registration_error = "failed", "REGISTRATION_UNREACHABLE"
            log_flow(st, "registration_response", ok=False, status="-", code="REGISTRATION_UNREACHABLE",
                     error=type(exc).__name__, phone=mask_digits(phone))
            return {
                "error": True,
                "code": "REGISTRATION_UNREACHABLE",
                "name_received": True,
                "phone_received": True,
                "message": "The registration system did not answer. Their name and number are kept: do not ask for them "
                           "again. Apologise, and offer to try again or to connect them to the front desk.",
            }
        try:
            data = r.json()
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {"result": data}
        if r.status_code >= 400:
            code, detail = self._api_error(r.status_code, data)
            st.registration_status, st.registration_error = "failed", code
            log_flow(st, "registration_response", ok=False, status=r.status_code, code=code, detail=detail,
                     phone=mask_digits(phone))
            return {
                "error": True,
                "code": code,
                "status": r.status_code,
                "detail": detail,
                "name_received": True,
                "phone_received": True,
                "message": "The registration system refused this record (see code and detail). Their name and number "
                           "are kept: do not ask for them again unless the detail says one of them is wrong. Tell the "
                           "caller briefly that registration did not go through, and offer the front desk.",
            }
        st.registration_status, st.registration_error = "success", None
        st.patient_id = data.get("patient_id")
        st.caller_name = full_name
        st.memory_checked = True  # a brand-new record has no earlier calls
        st.identity_verified = True
        st.journey_id = data.get("journey_id")
        st.journey_code = data.get("journey_code")
        log_flow(st, "registration_response", ok=True, status=r.status_code, patient=data.get("patient_id"),
                 phone=mask_digits(phone))
        return data

    @staticmethod
    def _api_error(status: int, data: dict[str, Any]) -> tuple[str, str]:
        """The API's own reason for refusing a request, safe to log: its error code, and for a validation error
        which fields failed and why (never their values)."""
        detail = data.get("detail")
        if isinstance(detail, list):  # FastAPI validation: [{"loc": [...], "msg": ..., "type": ...}]
            fields_wrong = ";".join(
                f"{'.'.join(str(x) for x in (d.get('loc') or [])[1:]) or '-'}:{d.get('type') or d.get('msg')}"
                for d in detail if isinstance(d, dict)
            )
            return "VALIDATION_ERROR", fields_wrong[:300]
        if isinstance(detail, dict):
            return str(detail.get("code") or f"HTTP_{status}"), str(detail.get("message") or "")[:300]
        code = str(data.get("code") or data.get("error_code") or f"HTTP_{status}")
        return code, str(detail or data.get("message") or "")[:300]

    @staticmethod
    def _names_match(spoken: str, registered: str) -> bool:
        a, b = _name_words(spoken), _name_words(registered)
        if not a or not b:
            return False
        if _same_name_word(a[0], b[0]):  # a name registered in Hindi script can be said in Latin letters, and back
            return True
        return difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio() >= 0.75

    async def _verify_caller(
        self,
        api_client: httpx.AsyncClient,
        args: dict[str, Any],
        st: ConversationState,
    ) -> dict[str, Any]:
        if st.identity_verified and st.patient_id:
            return {"verified": True, "message": "Caller is already verified."}
        if st.verify_attempts >= MAX_VERIFY_ATTEMPTS:
            return {
                "verified": False,
                "code": "TOO_MANY_ATTEMPTS",
                "message": "Verification locked for this call. Offer to transfer the caller to front-desk staff.",
            }
        if not caller_said_name(st, str(args.get("full_name") or "")):
            # Not an attempt yet (e.g. a brand-new caller who only gave a number): just ask for the name.
            return {
                "verified": False,
                "code": "NAME_REQUIRED",
                "message": "Ask for the caller's full name. If they are new, register them with register_new_patient instead.",
            }
        st.verify_attempts += 1
        # The number the caller gave first: the model sees only [REDACTED_PHONE], so digits it passes are made up.
        phone = st.spoken_phone or self._normalize_phone(str(args.get("phone") or ""))
        if len(phone) != 10:
            return {"verified": False, "code": "INVALID_PHONE", "message": "Ask the caller to repeat their 10-digit registered phone number."}

        # Internal lookup credential: never exposed to the model; only the match outcome is returned.
        lookup_token = issue_token(sub="voice-identity-lookup", role="staff", identity_verified=True, expires_minutes=2)
        r = await api_client.get(
            "/api/jg/v1/patients",
            params={"phone": phone, "limit": 5},
            headers={"Authorization": f"Bearer {lookup_token}"},
        )
        candidates = r.json().get("items", []) if r.status_code == 200 else []
        match = next((p for p in candidates if self._names_match(str(args.get("full_name") or ""), p.get("full_name", ""))), None)
        if match is None:
            remaining = MAX_VERIFY_ATTEMPTS - st.verify_attempts
            return {
                "verified": False,
                "code": "NO_MATCH",
                "attempts_remaining": remaining,
                "message": "The phone number and name do not match our records. Do not reveal why. Ask them to check, offer new registration, or transfer to staff.",
            }
        st.patient_id = match["patient_id"]
        st.identity_verified = True
        st.journey_id = match.get("journey_id")
        st.journey_code = match.get("journey_code")
        return {
            "verified": True,
            "first_name": str(match.get("full_name", "")).split(" ")[0],
            "journey_state": match.get("state"),
        }

    async def _deterministic_fallback_turn(
        self,
        utterance: str,
        *,
        api_client: httpx.AsyncClient,
        token: str,
        bridge: VoiceAgentBridge,
        st: ConversationState,
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        """Offline fallback used only when OPENAI_API_KEY is empty (e.g. keyless CI)."""
        low = utterance.lower()
        tool_calls: list[dict[str, Any]] = []
        kb_hits: list[dict[str, Any]] = []

        if "register" in low and "name" in low or "i am " in low and st.journey_id is None:
            m = re.search(r"(?:my name is|i am|register)\s+([A-Za-z ]{2,40})", utterance, re.IGNORECASE)
            name = m.group(1).strip() if m else "Aarav Guest"
            res = await self._execute_tool(
                "register_new_patient",
                {"full_name": name, "language": st.language},
                api_client=api_client,
                token=token,
                bridge=bridge,
                st=st,
            )
            tool_calls.append({"name": "register_new_patient", "result": res})
            return (
                f"Welcome {name}. I have registered your patient ID {res.get('patient_id')} and opened journey {res.get('journey_code')}. Which appointment slot would you like?",
                tool_calls,
                kb_hits,
            )

        if any(w in low for w in ("fasting", "prep", "prepare", "ecg", "hours", "timing", "cbc", "report time", "wheelchair", "insurance", "cardiology", "patel")):
            kb_res = await self._execute_tool(
                "search_hospital_knowledge",
                {"query": utterance},
                api_client=api_client,
                token=token,
                bridge=bridge,
                st=st,
            )
            kb_hits = kb_res.get("results") or []
            tool_calls.append({"name": "search_hospital_knowledge", "result": kb_res})
            if kb_hits:
                return kb_hits[0]["content"], tool_calls, kb_hits

        if any(w in low for w in ("book", "schedule")) and st.journey_id:
            slot_m = re.search(r"(SLOT-[A-Z0-9-]+)", utterance.upper())
            doc_id, slot_id, slot_meta = await self._resolve_doctor_and_slot(
                api_client,
                {"Authorization": f"Bearer {token}"},
                slot_id=slot_m.group(1) if slot_m else None,
                utterance_hint=utterance,
            )
            booked = await self._execute_tool(
                "book_appointment",
                {"journey_id": st.journey_id, "doctor_id": doc_id, "slot_id": slot_id},
                api_client=api_client,
                token=token,
                bridge=bridge,
                st=st,
            )
            tool_calls.append({"name": "book_appointment", "result": booked})
            if booked.get("booked") is False and isinstance(booked.get("alternatives"), list):
                options = "; ".join(f"{o['doctor_name']}, {o['when']}" for o in booked["alternatives"])
                spoken = (
                    "Sorry, that time was just booked by another patient. Nothing has been booked for you."
                    if booked.get("code") == "SLOT_TAKEN"
                    else "That time cannot be booked. Nothing has been booked for you."
                ) + (f" Free times: {options}." if options else "")
                return spoken, tool_calls, kb_hits
            if booked.get("error"):
                spoken = (
                    "I could not complete that booking just now. Please try again in a moment, "
                    "or I can ask the front desk to call you back."
                )
                return spoken, tool_calls, kb_hits
            spoken = str(booked.get("spoken_text") or "Your request is saved.")
            if booked.get("verified") and slot_meta:
                spoken = (
                    f"{spoken} ({slot_meta.get('doctor_name')}, {slot_meta.get('department')}, "
                    f"{slot_meta.get('display_time_ist') or slot_meta.get('starts_at')})"
                )
            return spoken, tool_calls, kb_hits

        if any(w in low for w in ("slot", "available", "when is", "doctor", "orthopedics", "pediatrics", "dermatology", "neurology", "gynecology", "ophthalmology", "gastroenterology", "general medicine", "ent")):
            doc_id, slot_id, s = await self._resolve_doctor_and_slot(
                api_client,
                {"Authorization": f"Bearer {token}"},
                utterance_hint=utterance,
            )
            slots_res = await self._execute_tool(
                "list_available_slots",
                {"doctor_id": doc_id, "only_open": True},
                api_client=api_client,
                token=token,
                bridge=bridge,
                st=st,
            )
            tool_calls.append({"name": "list_available_slots", "result": slots_res})
            open_slots = slots_res.get("slots") or ([] if not s else [s])
            if open_slots:
                chosen = s or open_slots[0]
                when = chosen.get("display_time_ist") or chosen.get("starts_at")
                return (
                    f"{chosen['doctor_name']} ({chosen['department']}) has slot {chosen['slot_id']} open at {when}. Shall I book it for you?",
                    tool_calls,
                    kb_hits,
                )

        if not (st.identity_verified and st.patient_id):
            return (
                "Hello! I can answer hospital questions right away. To look at or change your appointments, "
                "please tell me your registered phone number and full name, or I can register you as a new patient.",
                tool_calls,
                kb_hits,
            )

        ctx = await self._execute_tool(
            "get_patient_context",
            {},
            api_client=api_client,
            token=token,
            bridge=bridge,
            st=st,
        )
        tool_calls.append({"name": "get_patient_context", "result": ctx})
        return (
            f"Hello! I have your journey {ctx.get('journey_code')} in status {ctx.get('state')}. How can I help with appointments, preparation instructions, or reports today?",
            tool_calls,
            kb_hits,
        )

    async def _compute_turn_reply(
        self,
        transcript: str,
        *,
        api_client: httpx.AsyncClient,
        token: str,
        st: ConversationState,
        language_hint: str | None,
        latencies: dict[str, float],
        turn_id: str = "",
        replaces_unfinished: bool = False,
        parts: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"}
        detected_lang = detect_spoken_language(transcript, hint=language_hint)
        st.language = detected_lang
        bridge_lang = "hi" if detected_lang == "hi" else "en"
        bridge = VoiceAgentBridge(api_client, token, enabled=True, language=bridge_lang)
        self._begin_turn(st, turn_id, replaces_unfinished=replaces_unfinished)

        # The caller's mobile number: said as numerals or words, in one go or in parts across pauses and turns.
        # Only a complete, valid number (confirmed with the caller when it was heard in parts or in words that
        # can be heard two ways) is used to identify or register them.
        previous_reply = next(
            (str(m.get("content") or "") for m in reversed(st.messages) if m.get("role") == "assistant"), ""
        )
        # Read the number back before using it when it was said across pauses (digits in more than one segment), or
        # when it is about to create a new patient record (the caller said they are new): a wrong digit there is
        # a record nobody can find. A number used only to look a caller up is used at once.
        across_pauses = sum(1 for p in parts if spoken_digits(p)) > 1
        new_caller = not st.identity_verified and any(
            _NEW_CALLER_RE.search(str(m.get("content") or ""))
            for m in [*st.messages, {"role": "user", "content": transcript}] if m.get("role") == "user"
        )
        phone = capture_phone(
            st.phone, transcript,
            asked_for_number=bool(ASKED_FOR_NUMBER_RE.search(previous_reply)),
            confirm=across_pauses or new_caller,
        )
        spoken_phone = phone.digits if phone.kind in ("complete", "confirmed") else None
        if spoken_phone:
            # Confirmed by the caller, or heard once (verified only if it is the number they already confirmed).
            # The number is kept as the caller said it, a 10-digit string, until another one replaces it.
            same = spoken_phone == st.spoken_phone
            st.phone_verified = phone.kind == "confirmed" or (same and st.phone_verified)
            if not same and st.registration_status == "failed":
                st.registration_status, st.registration_error = "none", None  # a new number: try again with it
            st.spoken_phone = spoken_phone
        if phone.kind != "none":
            log_phone_outcome(st, phone)
        if (
            new_caller and phone.kind == "none" and st.spoken_phone and not st.phone_verified
            and not st.identity_verified and st.phone.pending_confirm is None and not st.phone.buffer
        ):
            # A number heard once (to look the caller up) is about to make a new record: read it back first.
            st.phone.pending_confirm, st.phone.status = st.spoken_phone, "pending_confirm"
            phone = PhoneOutcome("confirm", st.spoken_phone)
            log_flow(st, "phone_validated", phone=mask_digits(st.spoken_phone), read_back=True, why="new_record")
        said = private_text(st, transcript)
        st.last_utterance = said
        if has_time_preference(transcript):
            st.time_preference = st.last_utterance  # remembered for "okay, book it" on a later turn

        safety_eval = self.safety.evaluate(transcript)
        tool_calls_log: list[dict[str, Any]] = []
        grounded_sources: list[dict[str, Any]] = []

        # Retrieve approved knowledge on every LLM turn (in parallel with the journey lookup) instead of
        # relying on the model to decide to call search_hospital_knowledge.
        needs_kb = bool(settings.OPENAI_API_KEY) and not safety_eval.must_escalate and not safety_eval.boundary_message
        t_ctx = time.perf_counter()
        (current_jid, current_state), kb_raw = await asyncio.gather(
            self._ensure_journey(api_client, headers, st),
            self._safe_kb_search(said) if needs_kb else _empty_hits(),
        )
        latencies["context_ms"] = round((time.perf_counter() - t_ctx) * 1000, 2)
        st.journey_state = current_state
        if st.identity_verified and not st.memory_checked:
            await self._recall_call_memory(api_client, headers, st)  # caller identified by caller-ID
        kb_hits = [h for h in kb_raw if float(h.get("score") or 0) >= KB_PROMPT_MIN_SCORE]

        if safety_eval.must_escalate:
            if not current_jid:
                current_jid = await self._ensure_escalation_journey(api_client, headers, st)
            if current_jid:
                st.turn_wrote = True
                esc_res = await bridge.request_human_help(
                    current_jid,
                    concern_summary=safety_eval.redacted_summary or "Urgent red flag symptom",
                    risk_source="CIRCUIT_BREAKER",
                    urgency="EMERGENT",
                    session_id=st.jg_session_id,
                    callback_phone=st.callback_phone,
                )
                tool_calls_log.append({"name": "escalate_to_human_staff", "result": esc_res})
                reply_text = str(esc_res.get("spoken_text") or "")
                current_state = "ESCALATED"
            else:
                reply_text, _ = self.renderer.render(
                    "T-ESCALATION", {}, verified=False, language=bridge_lang, strict=False
                )
        elif safety_eval.boundary_message:
            reply_text = safety_eval.boundary_message
        elif phone.needs_reply:
            # The number needs the caller's help: the rest of it, a read-back to confirm, or another try. Vaani
            # says this herself; the model only ever sees numbers as [REDACTED_PHONE] and cannot read one back.
            reply_text = phone_prompt(phone, bridge_lang) or ""
            st.messages.append({"role": "user", "content": said})
            st.messages.append({"role": "assistant", "content": private_text(st, reply_text)})
        elif settings.OPENAI_API_KEY:
            st.messages.append({"role": "user", "content": said})
            trimmed_history = st.messages[-10:]
            llm_messages: list[dict[str, Any]] = [
                {"role": "system", "content": self._build_system_prompt(st, kb_hits)},
                *trimmed_history,
            ]
            if phone.kind == "confirmed":
                llm_messages.append({
                    "role": "system",
                    "content": "The caller confirmed the mobile number you read back to them; it is captured as "
                    "[REDACTED_PHONE]. Carry on with what they were doing: verify them, or register them if new.",
                })
            grounded_sources.extend(kb_hits)

            t_llm = time.perf_counter()
            unverified_booking_in_turn = False
            g1_safe_fallback_text: str | None = None
            final_reply = ""

            oa_client = self._get_openai_client()
            last_reply = next(
                (str(m.get("content") or "") for m in reversed(st.messages[:-1]) if m.get("role") == "assistant"), ""
            )
            # An unverified caller who just said a phone number is identifying themselves: make the
            # first round verify them instead of letting the model reply "one moment" and do nothing.
            # "I'm new" may have come turns earlier: the number is often finished (read back, "yes") much later.
            says_new = any(
                _NEW_CALLER_RE.search(str(m.get("content") or "")) for m in st.messages if m.get("role") == "user"
            )
            force_verify = (
                bool(spoken_phone) and not says_new and not st.identity_verified and st.verify_attempts < MAX_VERIFY_ATTEMPTS
            )
            # A verified caller who asks to move/book with a concrete day or time gets the action tool
            # once, instead of a list of slots and "shall I?". The tools still refuse a mismatching slot.
            wants_move = bool(_RESCHEDULE_RE.search(transcript)) and has_time_preference(transcript)
            wants_book = (
                not wants_move
                and bool(_BOOK_RE.search(transcript))
                and (
                    (bool(normalize_department(transcript)) and has_time_preference(transcript))
                    or bool(_FIRST_AVAILABLE_RE.search(transcript))
                )
            )
            # A new caller whose number is confirmed is registered on this turn: never asked for it again. After
            # a failed attempt it is retried on later turns, a few times at most.
            force_register = (
                says_new and bool(st.spoken_phone) and st.phone_verified and not st.identity_verified
                and st.registration_attempts < MAX_REGISTRATION_ATTEMPTS
            )
            if not (force_verify or force_register):
                identify = identify_on_this_turn(st, transcript, last_reply)
                force_verify = identify == "verify_caller"
                force_register = identify == "register_new_patient"
            # Finishing a request remembered from earlier ("yes, tomorrow morning please").
            remembered = st.pending_request or st.recalled_request or {}
            # Accepting a slot the receptionist just offered ("Shall I book this?" -> "Okay, book it"):
            # the booking tool runs, so the reply can never claim a booking that did not happen.
            if (
                not wants_move
                and not wants_book
                and not st.booked_this_call
                and remembered.get("intent") == "booking"
                and remembered.get("department")
                and _OFFERED_BOOKING_RE.search(last_reply)
                and _ACCEPT_RE.search(transcript)
                and not _QUESTION_START_RE.search(transcript)
            ):
                wants_book = True
            if (
                not wants_move
                and not wants_book
                and remembered.get("intent") == "booking"
                and remembered.get("department")
                and has_time_preference(transcript)
                and not st.booked_this_call
            ):
                wants_book = True
            # An obvious path to a person: an explicit request always gets the handoff; frustration or
            # confusion gets an offer first and the handoff the second time.
            distressed = bool(_DISTRESS_RE.search(transcript))
            if distressed:
                st.distress_signals += 1
            force_handoff = not st.handoff_requested and (
                bool(_HUMAN_REQUEST_RE.search(transcript)) or (distressed and st.distress_signals >= 2)
            )
            handoff_this_turn = False
            if force_handoff:
                # Queued here, not left to the model: a request for a person must work even when the LLM
                # is slow, refuses, or errors. The model only phrases the reply.
                reason = "CALLER_REQUEST" if _HUMAN_REQUEST_RE.search(transcript) else "CALLER_UPSET"
                ho_args = {
                    "reason": reason,
                    "summary": (
                        "Caller asked to speak to a person."
                        if reason == "CALLER_REQUEST"
                        else "Caller sounded frustrated or confused and needs help from a person."
                    )
                    + (f" Unfinished: {describe_pending(st.pending_request)}." if st.pending_request else ""),
                }
                ho_res = await self._execute_tool(
                    "transfer_to_staff", ho_args, api_client=api_client, token=token, bridge=bridge, st=st
                )
                tool_calls_log.append({"name": "transfer_to_staff", "args": ho_args, "result": ho_res})
                handoff_this_turn = bool(ho_res.get("handoff_id"))
                llm_messages.append({
                    "role": "system",
                    "content": (
                        "A non-urgent handoff to the front desk has just been queued for this caller "
                        f"({json.dumps(model_view(ho_res), default=str)[:400]}). {ho_res.get('say') or ''} "
                        "Do not call transfer_to_staff again. If they also asked something simple, answer it briefly."
                    ),
                })
                force_handoff = False
            if distressed and not force_handoff and not st.handoff_requested:
                llm_messages.append({
                    "role": "system",
                    "content": (
                        "The caller sounds frustrated or confused. Apologise briefly, keep it very simple, and still do "
                        "what they asked (call the tool it needs). Mention once that they can talk to a front-desk staff "
                        "member if they prefer; use transfer_to_staff only if they say yes."
                    ),
                })
            # Facts the caller volunteers for the doctor, and a follow-up request after a lab test, are
            # recorded by the tool itself rather than the model saying "noted".
            wants_intake = bool(_INTAKE_RE.search(transcript)) and not _QUESTION_START_RE.search(transcript)
            wants_follow_up = bool(_FOLLOW_UP_RE.search(transcript)) and not wants_book
            wants_report = bool(_REPORT_QUESTION_RE.search(transcript))
            forced_action = False
            forced_extra: set[str] = set()
            nudges = 0
            for _round in range(MAX_LLM_ROUNDS):
                tool_choice: Any = "auto"
                verified_now = st.identity_verified and bool(st.patient_id)
                if _round == MAX_LLM_ROUNDS - 1:
                    # Last round: the caller must hear a real answer, not a generic fallback.
                    tool_choice = "none"
                elif force_handoff and _round == 0:
                    tool_choice = {"type": "function", "function": {"name": "transfer_to_staff"}}
                elif force_verify and _round == 0:
                    tool_choice = {"type": "function", "function": {"name": "verify_caller"}}
                elif force_register and _round == 0:
                    tool_choice = {"type": "function", "function": {"name": "register_new_patient"}}
                elif verified_now and not forced_action and (wants_move or wants_book):
                    forced_action = True
                    action = "reschedule_appointment" if wants_move else "book_appointment"
                    tool_choice = {"type": "function", "function": {"name": action}}
                elif verified_now and wants_report and "check_report_status" not in forced_extra:
                    forced_extra.add("check_report_status")
                    tool_choice = {"type": "function", "function": {"name": "check_report_status"}}
                elif verified_now and wants_follow_up and st.journey_state in _REPORT_STATES and "request_follow_up" not in forced_extra:
                    forced_extra.add("request_follow_up")
                    tool_choice = {"type": "function", "function": {"name": "request_follow_up"}}
                elif verified_now and wants_intake and "record_intake" not in forced_extra:
                    forced_extra.add("record_intake")
                    tool_choice = {"type": "function", "function": {"name": "record_intake"}}
                offered = tools_for_caller(st.identity_verified and bool(st.patient_id))
                if isinstance(tool_choice, dict) and tool_choice["function"]["name"] not in {
                    t["function"]["name"] for t in offered
                }:
                    tool_choice = "auto"
                oa_resp = None
                for choice in (tool_choice, "auto") if tool_choice not in ("auto", "none") else (tool_choice,):
                    oa_resp = await oa_client.post(
                        f"{settings.OPENAI_BASE_URL.rstrip('/')}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": settings.OPENAI_CHAT_MODEL,
                            "reasoning_effort": settings.OPENAI_REASONING_EFFORT,
                            "max_completion_tokens": 1024,
                            "messages": llm_messages,
                            "tools": offered,
                            "tool_choice": choice,
                        },
                    )
                    if oa_resp.status_code < 400:
                        break
                    logger.warning(
                        "LLM call failed (%s, tool_choice=%s): %s", oa_resp.status_code, choice, oa_resp.text[:600]
                    )
                if oa_resp is None or oa_resp.status_code >= 400:
                    break  # deterministic fallback reply below; never crash the call
                choice_msg = (oa_resp.json().get("choices") or [{}])[0].get("message") or {}
                tcalls = choice_msg.get("tool_calls") or []

                if not tcalls:
                    draft = str(choice_msg.get("content") or "").strip()
                    claims_unbacked_action = bool(_ACTION_CLAIM_RE.search(draft)) and not any(
                        tc.get("name") in _WRITE_TOOLS for tc in tool_calls_log
                    )
                    if nudges < 2 and _round < MAX_LLM_ROUNDS - 2 and (_DEFERRAL_RE.search(draft) or claims_unbacked_action):
                        # The model promised an action ("one moment, let me check") or claimed one it never
                        # performed ("I've registered you"). Discard the draft and tell it to act or answer plainly;
                        # it still chooses the tool, so nothing is booked that the caller did not ask for.
                        nudges += 1
                        llm_messages.append({
                            "role": "system",
                            "content": (
                                "Your draft reply promised or claimed an action that no tool performed. If the caller's request "
                                "needs an action, call the right tool now. Otherwise answer directly without promising future steps."
                            ),
                        })
                        continue
                    llm_messages.append(choice_msg)
                    final_reply = draft
                    break
                llm_messages.append(choice_msg)

                for tc in tcalls:
                    fn_name = tc["function"]["name"]
                    try:
                        fn_args = json.loads(tc["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        fn_args = {}

                    result = await self._execute_tool(
                        fn_name,
                        fn_args,
                        api_client=api_client,
                        token=token,
                        bridge=bridge,
                        st=st,
                    )
                    tool_calls_log.append({"name": fn_name, "args": fn_args, "result": result})

                    if fn_name == "search_hospital_knowledge":
                        grounded_sources.extend(result.get("results") or [])
                    if fn_name in ("book_appointment", "reschedule_appointment"):
                        b_obj = result.get("new_booking", result)
                        if isinstance(b_obj, dict) and b_obj.get("verified") is False:
                            unverified_booking_in_turn = True
                            g1_safe_fallback_text = str(b_obj.get("spoken_text") or "")

                    llm_messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(model_view(result), default=str)[:4000],
                    })

                # verify_caller / register_new_patient may have changed who the caller is mid-turn.
                llm_messages[0] = {"role": "system", "content": self._build_system_prompt(st, kb_hits)}

            latencies["llm_ms"] = round((time.perf_counter() - t_llm) * 1000, 2)
            reply_text = scrub_internal_ids(final_reply) or (
                "I'm connecting you to our front-desk team now. I've passed on what you told me, so you won't need to "
                "repeat it. Please stay on the line."
                if handoff_this_turn
                else "Sorry, I could not complete that just now. Could you say it once more, or shall I connect you to the front desk?"
            )
            if st.phone.pending_confirm is not None and not st.identity_verified:
                # Registration needs the number confirmed first and put it up for a read-back. The model only sees
                # [REDACTED_PHONE] and cannot read it out, so Vaani says the read-back herself.
                reply_text = phone_prompt(PhoneOutcome("confirm", st.phone.pending_confirm), bridge_lang) or reply_text

            reply_text = self._check_confirmation_facts(
                reply_text, st=st, transcript=transcript, tool_calls=tool_calls_log, kb_hits=kb_hits, lang=bridge_lang
            )

            if unverified_booking_in_turn and _FALSE_CONFIRM_RE.search(reply_text):
                reply_text = g1_safe_fallback_text or self.renderer.render(
                    "T-PENDING-VERIFY", {}, verified=False, language=bridge_lang, strict=False
                )[0]

            # A read-back said in place of the model's reply is kept in the history with the number hidden.
            st.messages.append({
                "role": "assistant",
                "content": private_text(st, reply_text) if st.phone.pending_confirm is not None else reply_text,
            })
        else:
            reply_text, tool_calls_log, grounded_sources = await self._deterministic_fallback_turn(
                transcript,
                api_client=api_client,
                token=token,
                bridge=bridge,
                st=st,
            )

        self._track_pending(st, said, tool_calls_log)
        st.turn_open = False  # the reply is decided; from here the turn is never re-answered
        await self._save_call_memory(api_client, headers, st)

        if st.journey_id:
            _, current_state = await self._ensure_journey(api_client, headers, st)

        payload = {
            "session_id": st.session_id,
            "transcript": said,
            "reply_text": reply_text,
            # What staff see and what is saved: a read-back of the caller's number stays hidden there.
            "reply_text_private": private_text(st, reply_text),
            "language_detected": detected_lang,
            "journey_id": st.journey_id or st.escalation_journey_id,
            "journey_code": st.journey_code,
            "patient_id": st.patient_id,
            "journey_state": current_state,
            "tool_calls": tool_calls_log,
            "grounded_sources": list({
                g["doc_id"]: {"doc_id": g["doc_id"], "title": g["title"], "score": g.get("score")}
                for g in grounded_sources
            }.values()),
            "identity_verified": st.identity_verified,
            "safety_trigger": (
                {
                    "category": safety_eval.category,
                    "matched_rule": safety_eval.matched_rule,
                    "must_escalate": safety_eval.must_escalate,
                }
                if safety_eval.category != "SAFE"
                else None
            ),
            "ai_boundary": {
                "ai_components": [
                    f"Smallest Pulse STT (lang={settings.SMALLEST_STT_LANGUAGE})",
                    f"OpenAI {settings.OPENAI_CHAT_MODEL}",
                    f"OpenAI {settings.OPENAI_EMBEDDING_MODEL} KB RAG",
                    f"Smallest Lightning v3.1 TTS (voice={settings.SMALLEST_VOICE_ID})",
                ],
                "deterministic_components": [
                    "ClinicalSafetyCircuitBreaker",
                    "18-State PostgreSQL Journey Engine",
                    "G1-G4 Verification & Idempotency Guards",
                ],
            },
        }
        await self._publish_live_call(payload, latencies, api_client=api_client, headers=headers, st=st)
        return payload

    def _check_confirmation_facts(
        self,
        reply: str,
        *,
        st: ConversationState,
        transcript: str,
        tool_calls: list[dict[str, Any]],
        kb_hits: list[dict[str, Any]],
        lang: str,
    ) -> str:
        """The model words a booking confirmation; the hospital system's facts decide it. If the reply names a time
        or reference the system did not return (or a UTC time), the caller hears the system's own confirmation."""
        reply = strip_utc_asides(reply)
        confirmed: list[dict[str, Any]] = []
        for tc in tool_calls:
            if tc.get("name") not in ("book_appointment", "reschedule_appointment"):
                continue
            res = tc.get("result") or {}
            b = res.get("new_booking", res) if isinstance(res, dict) else {}
            if isinstance(b, dict) and b.get("verified") is True and (b.get("appointment") or {}).get("reference"):
                confirmed.append(b)
        if not confirmed:
            return reply
        sources = " ".join([
            transcript,
            json.dumps([model_view(tc.get("result")) for tc in tool_calls], default=str, ensure_ascii=False),
            " ".join(str(h.get("content") or "") for h in kb_hits),
            # Earlier turns of this call (the appointment being moved, times the caller asked for).
            " ".join(str(m.get("content") or "") for m in st.messages[-12:] if m.get("role") in ("user", "assistant")),
        ])
        problems = fact_problems(reply, sources)
        booking = confirmed[-1]
        ref = str(booking["appointment"]["reference"])
        if not problems:
            if ref not in reply:
                tail = f" आपका रेफ़रेंस नंबर {ref} है।" if lang == "hi" else f" Your reference is {ref}."
                reply = reply.rstrip() + tail
            return reply
        logger.warning("confirmation reply replaced (%s): %s", "; ".join(problems), reply[:200])
        spoken = str(booking.get("spoken_text") or "")
        question = next(
            (
                q.strip()
                for q in reversed(re.split(r"(?<=[.!?।])\s+", reply))
                if q.strip().endswith("?") and not spoken_times(q) and not _APPOINTMENT_REF_RE.search(q)
            ),
            "",
        )
        return (spoken + (" " + question if question else "")).strip() or reply

    async def _publish_live_call(
        self,
        payload: dict[str, Any],
        latencies: dict[str, float],
        *,
        api_client: httpx.AsyncClient | None = None,
        headers: dict[str, str] | None = None,
        st: ConversationState | None = None,
    ) -> None:
        """Show this turn on the staff dashboard's Live Calls panel and save the call (transcript and conversation
        state) to Postgres. Never affects the caller."""
        try:
            call = live_calls.record_turn(payload=payload, latencies=latencies)
        except Exception:
            logger.debug("live call board update failed", exc_info=True)
            return
        if api_client is not None and headers is not None and st is not None:
            try:
                r = await api_client.put(
                    f"/api/jg/v1/voice/calls/{st.session_id}",
                    json={"call": call, "state": state_snapshot(st)},
                    headers=headers,
                )
                if r.status_code >= 400:
                    logger.warning("call record not saved (%s): %s", r.status_code, r.text[:200])
            except Exception:
                logger.warning("call record not saved", exc_info=True)
        try:
            await get_queue().publish_staff(LiveCallBoard.event(call))
        except Exception:
            logger.debug("live call publish failed", exc_info=True)

    async def add_callback_phone(
        self,
        *,
        api_client: httpx.AsyncClient,
        token: str,
        session_id: str,
        phone: str,
    ) -> dict[str, Any]:
        """The caller typed a call-back number during the call. It goes with any later handoff or emergency, and is
        added to a handoff already waiting for the desk (whose phone is then alerted again, with the number)."""
        await self._restore_session(api_client, token, session_id)
        st = self._sessions.get(session_id)
        if st is None:
            return {"saved": True, "handoff_updated": False}  # no turn yet: the socket passes it with the first one
        take_typed_number(st, phone)
        if not st.handoff_id:
            return {"saved": True, "handoff_updated": False}
        r = await api_client.post(
            f"/api/jg/v1/handoffs/{st.handoff_id}/callback",
            json={"callback_phone": phone},
            headers={"Authorization": f"Bearer {token}"},
        )
        return {"saved": True, "handoff_updated": r.status_code < 400}

    async def end_call(self, *, api_client: httpx.AsyncClient, token: str, session_id: str) -> None:
        """The caller hung up or the line dropped: the staff dashboard shows the call Ended at once, and the saved
        call says so too, so a reload or an API restart does not bring it back as Live. Never raises."""
        try:
            call = live_calls.line_closed(session_id)
        except Exception:
            logger.debug("live call board update failed", exc_info=True)
            return
        if call is None:
            return  # the caller hung up before saying anything: there is no call to show
        st = self._sessions.get(session_id)
        if st is not None:
            try:
                r = await api_client.put(
                    f"/api/jg/v1/voice/calls/{session_id}",
                    json={"call": call, "state": state_snapshot(st)},
                    headers={"Authorization": f"Bearer {token}"},
                )
                if r.status_code >= 400:
                    logger.warning("call end not saved (%s): %s", r.status_code, r.text[:200])
            except Exception:
                logger.warning("call end not saved", exc_info=True)
        try:
            await get_queue().publish_staff(LiveCallBoard.event(call))
        except Exception:
            logger.debug("live call publish failed", exc_info=True)

    async def staff_control(
        self, *, api_client: httpx.AsyncClient, token: str, session_id: str, action: str, staff: str
    ) -> dict[str, Any]:
        """The front desk acts on a call from the console. Transfer opens a callback request in the desk's
        queue, escalate alerts the nurse on duty (a person decides what happens next; nothing here judges the
        caller's health), take over and end stop the AI receptionist. On an open web line the caller is told
        what happens next, in words and speech, and the line closes, since the desk cannot join a browser call:
        the desk rings the caller back."""
        st = self._sessions.get(session_id)
        result: dict[str, Any] = {"action": action, "session_id": session_id}
        escalation: str | None = None
        handoff: dict[str, Any] | None = None
        if action in ("transfer", "escalate"):
            if st is None:
                raise LookupError("This call is no longer held by the AI receptionist.")
            bridge = VoiceAgentBridge(api_client, token, enabled=True, language="hi" if st.language == "hi" else "en")
            if action == "transfer":
                res = await self._execute_tool(
                    "transfer_to_staff",
                    {"reason": "AGENT_CANNOT_HELP", "summary": "The front desk took this call over from the AI receptionist."},
                    api_client=api_client, token=token, bridge=bridge, st=st,
                )
                if res.get("error"):
                    raise RuntimeError(str(res.get("message") or "The handoff could not be saved."))
                handoff = {
                    "reason": "AGENT_CANNOT_HELP",
                    "summary": "Transferred to the front desk from the console.",
                    "handoff_id": str(res.get("handoff_id") or ""),
                }
                result["handoff_id"] = handoff["handoff_id"]
            else:
                res = await self._execute_tool(
                    "escalate_to_human_staff",
                    {"concern_summary": "The front desk asked the nurse on duty to call this caller back.", "urgency": "URGENT"},
                    api_client=api_client, token=token, bridge=bridge, st=st,
                )
                if res.get("error"):
                    raise RuntimeError(str(res.get("message") or "The escalation could not be saved."))
                escalation = "Escalated to the nurse on duty by the front desk"
                result["escalation_id"] = res.get("escalation_id")
        if action == "takeover" and st is not None and st.journey_id:
            r = await api_client.post(
                f"/api/jg/v1/journeys/{st.journey_id}/takeover",
                json={"note": "Front desk took over this call from the AI receptionist."},
                headers={"Authorization": f"Bearer {issue_token(sub=staff, role='staff', identity_verified=True)}"},
            )
            result["journey_takeover"] = r.status_code < 400

        card = live_calls.note_staff_action(session_id, action=action, by=staff, escalation=escalation, handoff=handoff)
        if card is not None:
            try:
                await get_queue().publish_staff(LiveCallBoard.event(card))
            except Exception:
                logger.debug("live call publish failed", exc_info=True)
        hindi = st is not None and st.language == "hi"
        message = STAFF_NOTICES["hi" if hindi else "en"][action]
        audio_b64: str | None = None
        if live_calls.is_open(session_id) and self.speech.is_configured:
            try:
                wav_bytes, _ = await self.speech.synthesize_wav(message)
                audio_b64 = base64.b64encode(wav_bytes).decode("ascii")
            except Exception:
                audio_b64 = None
        result["caller_told"] = live_calls.send_control(
            session_id, {"action": action, "message": message, "audio_wav_b64": audio_b64}
        )
        result["message"] = message
        if not result["caller_told"]:
            # No open line here (a one-off turn, or a line on another server): the AI's part is over either way,
            # so the call shows Ended now rather than when its quiet window runs out.
            await self.end_call(api_client=api_client, token=token, session_id=session_id)
        return result

    async def _restore_session(self, api_client: httpx.AsyncClient, token: str, session_id: str | None) -> None:
        """A call this process does not know (the API restarted mid-call) continues from its saved state."""
        if not session_id or session_id in self._sessions:
            return
        try:
            r = await api_client.get(
                f"/api/jg/v1/voice/calls/{session_id}", headers={"Authorization": f"Bearer {token}"}
            )
            if r.status_code != 200:
                return
            body = r.json()
            st = state_from_snapshot(body.get("state") or {})
            if st is None or st.session_id != session_id:
                return
            self._sessions[session_id] = st
            if isinstance(body.get("call"), dict):
                live_calls.hydrate(body["call"])
            logger.info("voice session %s restored from Postgres", session_id)
        except Exception:
            logger.warning("voice session restore failed", exc_info=True)

    def _begin_turn(self, st: ConversationState, turn_id: str, *, replaces_unfinished: bool) -> None:
        """Start working out a reply. If this turn replaces one that was dropped before the caller heard its reply
        (they carried on talking), first undo what that one did to the conversation, so its words are not in the
        history twice and a half-collected number is not counted twice."""
        if replaces_unfinished and st.turn_open and not st.turn_wrote and st.turn_snapshot is not None:
            for name, value in st.turn_snapshot.items():
                setattr(st, name, value)
            logger.info("turn.restored session=%s replaced=%s", st.session_id, st.turn_id or "-")
        st.turn_snapshot = copy.deepcopy(
            {f.name: getattr(st, f.name) for f in fields(ConversationState) if f.name not in _TURN_BOOKKEEPING}
        )
        st.turn_id = turn_id
        st.turn_open = True
        st.turn_wrote = False

    def can_replace(self, session_id: str, turn_id: str) -> bool:
        """May this turn's reply be dropped, unheard, and the turn answered again with what the caller added?
        Not once it has changed a record (booked, registered, escalated) or its reply is decided."""
        st = self._sessions.get(session_id)
        if st is None or st.turn_id != turn_id:
            return True  # it has not started working yet
        return st.turn_open and not st.turn_wrote

    def turn_context(self, session_id: str) -> TurnContext:
        """What the conversation expects next, for deciding when the caller has finished their turn."""
        st = self._sessions.get(session_id)
        if st is None:
            return TurnContext()
        cap = st.phone
        last_reply = next((str(m.get("content") or "") for m in reversed(st.messages) if m.get("role") == "assistant"), "")
        asked = bool(ASKED_FOR_NUMBER_RE.search(last_reply)) and not st.identity_verified
        return TurnContext(collecting_phone=cap.collecting or bool(cap.buffer) or asked, phone_digits=len(cap.buffer))

    def caller_words(self, session_id: str, text: str, language_hint: str | None = None) -> dict[str, Any]:
        """What the caller said so far this turn, as shown on screen: numbers hidden (see private_text)."""
        st = self._sessions.get(session_id)
        shown = private_text(st, text) if st is not None else redact_text(redact_spoken_numbers(text))
        return {"transcript": shown, "language_detected": detect_spoken_language(text, hint=language_hint)}

    async def transcribe_segment(self, audio_wav_b64: str, language_hint: str | None) -> Heard:
        """One segment of the caller's speech to text. Noise and clicks (fewer than two letters or digits) are
        marked ignored. Logged without the words: length, digits heard (masked) and timing only."""
        raw_audio = base64.b64decode(audio_wav_b64)
        stt_res = await self.speech.transcribe_wav(raw_audio, language=language_hint)
        text = str(stt_res.get("text") or "").strip()
        took = float(stt_res.get("latency_ms") or 0.0)
        if len(re.findall(r"[A-Za-z0-9\u0900-\u097F]", text)) < 2:
            logger.info("stt.segment ignored=noise_or_silence language=%s ms=%s", language_hint or "-", took)
            return Heard("", took, "noise_or_silence")
        logger.info(
            "stt.segment language=%s ms=%s chars=%d words=%d digits=%s",
            language_hint or "-", took, len(text), len(text.split()), mask_digits(spoken_digits(text)),
        )
        logger.debug("stt.segment text=%s", redact_text(redact_spoken_numbers(text, expecting=True)))
        return Heard(text, took)

    async def stream_turn_events(
        self,
        *,
        api_client: httpx.AsyncClient,
        token: str,
        turn_id: str,
        utterance: str | None = None,
        audio_wav_b64: str | None = None,
        patient_id: str | None = None,
        journey_id: str | None = None,
        session_id: str | None = None,
        language_hint: str | None = None,
        synthesize_audio: bool = True,
        callback_phone: str | None = None,
        channel: str | None = None,
        announce_transcript: bool = True,
        replaces_unfinished: bool = False,
        stt_ms: float | None = None,
        utterance_parts: tuple[str, ...] | list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """One turn: what the caller said (text, or audio to transcribe) in, events out. The voice socket passes
        turns already assembled from several segments by turn_taking.TurnTaker, which has shown the caller what was
        heard (announce_transcript=False) and says whether this turn replaces one whose reply was dropped."""
        t_start = time.perf_counter()
        latencies: dict[str, float] = {}
        await self._restore_session(api_client, token, session_id)
        st = self.get_or_create_state(
            session_id,
            patient_id=patient_id,
            journey_id=journey_id,
            language=language_hint or "en",
        )
        if callback_phone and callback_phone != st.callback_phone:
            take_typed_number(st, callback_phone)
        if channel:
            st.channel = channel

        transcript = (utterance or "").strip()
        if stt_ms is not None:
            latencies["stt_ms"] = stt_ms
        if not transcript and audio_wav_b64:
            yield {"type": "state", "state": "transcribing", "turn_id": turn_id}
            heard = await self.transcribe_segment(audio_wav_b64, language_hint)
            latencies["stt_ms"] = heard.stt_ms
            if heard.ignored:
                yield {"type": "turn.ignored", "turn_id": turn_id, "reason": heard.ignored}
                return
            transcript = heard.text

        if not transcript:
            yield {"type": "turn.ignored", "turn_id": turn_id, "reason": "empty"}
            return

        detected_lang = detect_spoken_language(transcript, hint=language_hint)
        if announce_transcript:
            yield {
                "type": "stt.final",
                "turn_id": turn_id,
                "session_id": st.session_id,
                "transcript": private_text(st, transcript),
                "language_detected": detected_lang,
            }
        yield {"type": "state", "state": "thinking", "turn_id": turn_id}

        speak = synthesize_audio and self.speech.is_configured
        compute = asyncio.create_task(
            self._compute_turn_reply(
                transcript,
                api_client=api_client,
                token=token,
                st=st,
                language_hint=language_hint,
                latencies=latencies,
                turn_id=turn_id,
                replaces_unfinished=replaces_unfinished,
                parts=tuple(utterance_parts or ()),
            )
        )
        try:
            if speak:
                ack_task = asyncio.create_task(self._ack_audio(detected_lang))
                done, _ = await asyncio.wait({compute}, timeout=ACK_AFTER_S)
                if not done and ack_task.done() and not ack_task.cancelled() and ack_task.exception() is None:
                    ack = ack_task.result()
                    if ack:
                        latencies["first_audio_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
                        yield {
                            "type": "tts.chunk",
                            "turn_id": turn_id,
                            "seq": -1,
                            "total_chunks": 0,
                            "text": ack[0],
                            "audio_wav_b64": ack[1],
                            "tts_ms": 0.0,
                            "acknowledgement": True,
                        }
            payload = await compute
        finally:
            # The turn was dropped (the caller carried on talking, or hung up) before its reply was ready. Stop
            # working it out, unless it has started changing a record: that finishes, so nothing is half done.
            if not compute.done() and not st.turn_wrote:
                compute.cancel()
        yield {"type": "reply.text", "turn_id": turn_id, **payload}

        if speak and payload["reply_text"]:
            yield {"type": "state", "state": "speaking", "turn_id": turn_id}
            sentences = split_spoken_sentences(payload["reply_text"])
            total_tts_ms = 0.0
            # Sentences are synthesised in parallel (bounded) and sent in order: the first is spoken while the
            # next ones are still being generated.
            sem = asyncio.Semaphore(TTS_PARALLEL)

            async def _synth(text: str) -> tuple[bytes, float]:
                async with sem:
                    return await self.speech.synthesize_wav(text)

            tasks = [asyncio.create_task(_synth(sentence)) for sentence in sentences]
            try:
                for idx, (sentence, task) in enumerate(zip(sentences, tasks)):
                    try:
                        wav_bytes, tts_ms = await task
                    except Exception:
                        break
                    total_tts_ms += tts_ms
                    if idx == 0:
                        latencies["first_answer_audio_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
                        latencies.setdefault("first_audio_ms", latencies["first_answer_audio_ms"])
                    yield {
                        "type": "tts.chunk",
                        "turn_id": turn_id,
                        "seq": idx,
                        "total_chunks": len(sentences),
                        "text": sentence,
                        "audio_wav_b64": base64.b64encode(wav_bytes).decode("ascii"),
                        "tts_ms": tts_ms,
                    }
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
            if total_tts_ms > 0:
                latencies["tts_ms"] = round(total_tts_ms, 2)

        latencies["total_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
        yield {"type": "turn.complete", "turn_id": turn_id, "latencies_ms": latencies}

    async def _ack_audio(self, language: str) -> tuple[str, str] | None:
        """The short acknowledgement for this language, synthesised once and then reused."""
        lang = language if language in ACK_TEXT else "en"
        cache: dict[str, tuple[str, str]] = self.__dict__.setdefault("_ack_cache", {})
        if lang in cache:
            return cache[lang]
        try:
            wav, _ = await self.speech.synthesize_wav(ACK_TEXT[lang])
        except Exception:
            return None
        cache[lang] = (ACK_TEXT[lang], base64.b64encode(wav).decode("ascii"))
        return cache[lang]

    async def process_turn(
        self,
        *,
        api_client: httpx.AsyncClient,
        token: str,
        utterance: str | None = None,
        audio_wav_b64: str | None = None,
        patient_id: str | None = None,
        journey_id: str | None = None,
        session_id: str | None = None,
        language_hint: str | None = None,
        synthesize_audio: bool = True,
    ) -> dict[str, Any]:
        t_start = time.perf_counter()
        latencies: dict[str, float] = {}
        await self._restore_session(api_client, token, session_id)
        st = self.get_or_create_state(
            session_id,
            patient_id=patient_id,
            journey_id=journey_id,
            language=language_hint or "en",
        )

        transcript = (utterance or "").strip()
        if not transcript and audio_wav_b64:
            raw_audio = base64.b64decode(audio_wav_b64)
            stt_res = await self.speech.transcribe_wav(raw_audio, language=language_hint)
            transcript = stt_res["text"]
            latencies["stt_ms"] = stt_res["latency_ms"]

        if not transcript:
            return {
                "session_id": st.session_id,
                "transcript": "",
                "reply_text": "I did not catch that clearly. Could you please repeat?",
                "audio_wav_b64": None,
                "language_detected": st.language,
                "journey_id": st.journey_id,
                "journey_code": st.journey_code,
                "patient_id": st.patient_id,
                "journey_state": "REGISTERED",
                "tool_calls": [],
                "grounded_sources": [],
                "safety_trigger": None,
                "ai_boundary": {
                    "ai_components": [
                        "Smallest Pulse STT",
                        f"OpenAI {settings.OPENAI_CHAT_MODEL}",
                        "text-embedding-3-small RAG",
                        "Smallest Lightning TTS",
                    ],
                    "deterministic_components": ["ClinicalSafetyCircuitBreaker", "18-State Journey Machine", "G1-G4 Guarantees"],
                },
                "latencies_ms": {"total_ms": round((time.perf_counter() - t_start) * 1000, 2)},
            }

        payload = await self._compute_turn_reply(
            transcript,
            api_client=api_client,
            token=token,
            st=st,
            language_hint=language_hint,
            latencies=latencies,
        )

        audio_out_b64: str | None = None
        if synthesize_audio and self.speech.is_configured and payload["reply_text"]:
            try:
                wav_bytes, tts_ms = await self.speech.synthesize_wav(payload["reply_text"])
                audio_out_b64 = base64.b64encode(wav_bytes).decode("ascii")
                latencies["tts_ms"] = tts_ms
            except Exception:
                latencies["tts_ms"] = -1.0

        latencies["total_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
        return {
            **payload,
            "audio_wav_b64": audio_out_b64,
            "latencies_ms": latencies,
        }
