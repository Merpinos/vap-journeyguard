import asyncio
import base64
import difflib
import logging
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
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
from app.voice_agent.safety import ClinicalSafetyCircuitBreaker
from app.voice_agent.speech import SmallestSpeechClient, split_spoken_sentences
from app.voice_agent.tools import VoiceAgentBridge, VoiceTemplateRenderer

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
            "name": "save_intake_progress",
            "description": "Save an INTENT checkpoint preserving patient slot/doctor intake details before external calls.",
            "parameters": {
                "type": "object",
                "properties": {
                    "journey_id": {"type": "string"},
                    "doctor_id": {"type": "string"},
                    "slot_id": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["journey_id"],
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
                "slot is found). By default changes their current confirmed appointment; pass preferred_time with day and time."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cancel_request_id": {"type": "string", "description": "Optional; defaults to the caller's confirmed appointment"},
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
            "description": "Check lab report status on the patient's journey.",
            "parameters": {
                "type": "object",
                "properties": {"journey_id": {"type": "string"}},
                "required": ["journey_id"],
            },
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
            "description": "Request a follow-up linked to a lab report (gates until report is READY).",
            "parameters": {
                "type": "object",
                "properties": {
                    "journey_id": {"type": "string"},
                    "report_id": {"type": "string"},
                    "doctor_id": {"type": "string"},
                    "test_name": {"type": "string"},
                },
                "required": ["journey_id", "report_id", "doctor_id"],
            },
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
    """Indian mobile: 10 digits starting 6-9 (rejects placeholders like 0000000000)."""
    return bool(re.fullmatch(r"[6-9][0-9]{9}", digits or "")) and len(set(digits)) > 2


def caller_said_name(st: "ConversationState", full_name: str) -> bool:
    """A name is only usable if the caller actually said it in this call (the model must not invent one)."""
    tokens = re.sub(r"[^a-z ]", " ", (full_name or "").lower()).split()
    if not tokens:
        return False
    said = " ".join(str(m.get("content") or "") for m in st.messages if m.get("role") == "user").lower()
    said_tokens = set(re.sub(r"[^a-z ]", " ", said).split())
    return any(t in said_tokens for t in tokens if len(t) >= 2)


_UNVERIFIED_TOOLS = frozenset({
    "verify_caller", "register_new_patient", "search_hospital_knowledge", "list_available_slots", "escalate_to_human_staff",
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
    "save_intake_progress",
    "book_appointment",
    "reschedule_appointment",
    "check_report_status",
    "request_follow_up",
})
MAX_VERIFY_ATTEMPTS = 3
MAX_LLM_ROUNDS = 5
KB_PROMPT_MIN_SCORE = 0.35
_DIGITS_RE = re.compile(r"\D+")
# A spoken Indian mobile number: optional +91/0 prefix, then 10 digits possibly split by spaces/hyphens.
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
    r"\b(i('|’)ve|i have|we('|’)ve|we have)\s+(now\s+)?(registered|booked|moved|rescheduled|cancelled|canceled|created)\b|"
    r"\byou('|’)re (now )?registered\b|\byou are (now )?registered\b",
    re.IGNORECASE,
)
_NEW_CALLER_RE = re.compile(
    r"\b(new (here|patient|caller)|(i'?m|i am|im) new|first time|never (been|visited)|register me|want to register|"
    r"naya (patient|hoon|hun))\b"
    r"|पहली बार|नया",
    re.IGNORECASE,
)
_SPOKEN_PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?((?:\d[\s-]?){9}\d)(?!\d)")


def extract_spoken_phone(text: str) -> str | None:
    m = _SPOKEN_PHONE_RE.search(text or "")
    if not m:
        return None
    digits = _DIGITS_RE.sub("", m.group(1))
    return digits if len(digits) == 10 else None


@dataclass
class ConversationState:
    session_id: str
    patient_id: str | None = None
    identity_verified: bool = False
    verify_attempts: int = 0
    # Last phone number heard on this call. Held in memory only: transcripts sent to the model,
    # stored, or logged keep it redacted, so tools read it from here.
    spoken_phone: str | None = None
    last_utterance: str | None = None
    journey_state: str | None = None
    time_preference: str | None = None
    escalation_journey_id: str | None = None
    journey_id: str | None = None
    journey_code: str | None = None
    jg_session_id: str | None = None
    language: str = "en"
    messages: list[dict[str, Any]] = field(default_factory=list)


class VoiceReceptionistOrchestrator:
    """
    Real-time voice-first AI hospital receptionist combining:
    - Smallest AI Pulse STT & Lightning v3.1 TTS
    - OpenAI gpt-5-nano conversation + tool orchestration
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
        else:
            identity_line = (
                "Caller identity: NOT VERIFIED. Do not reveal, look up, or change any patient's records. "
                "A returning caller must first give their registered phone number and full name for `verify_caller`; "
                "a new caller can be registered with `register_new_patient` (full name + phone). "
                "For privacy, phone numbers appear to you as [REDACTED_PHONE]; the system captured the spoken number securely, "
                "so pass phone=\"[REDACTED_PHONE]\" to the tool rather than asking the caller to repeat it. "
                "General hospital questions can be answered without verification.\n"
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
        if r.status_code >= 400:
            return (doctor_id or "DOC-200", slot_id or "SLOT-200-A", None)
        all_slots: list[dict[str, Any]] = r.json().get("slots") or []
        if not all_slots:
            return (doctor_id or "DOC-200", slot_id or "SLOT-200-A", None)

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
            return await self._verify_caller(api_client, args, st)

        if name == "register_new_patient":
            if st.identity_verified and st.patient_id:
                return {
                    "already_registered": True,
                    "message": "This caller already has a patient record for this call; do not register again. Continue with their request.",
                }
            full_name = str(args.get("full_name") or "").strip()
            if not caller_said_name(st, full_name):
                return {
                    "error": True,
                    "code": "NAME_REQUIRED",
                    "message": "Ask the caller for their full name; register only with the name they actually said.",
                }
            phone = self._normalize_phone(str(args.get("phone") or ""))
            if not is_valid_mobile(phone):
                phone = st.spoken_phone or ""
            if not is_valid_mobile(phone):
                return {
                    "error": True,
                    "code": "PHONE_REQUIRED",
                    "message": "Ask the caller for their 10-digit mobile number before registering.",
                }
            r = await api_client.post(
                "/api/jg/v1/patients/register",
                json={
                    "full_name": full_name,
                    "phone": phone,
                    "language": args.get("language", st.language if st.language in ("en", "hi", "hinglish") else "en"),
                    "is_synthetic": True,
                },
                headers=headers,
            )
            data = r.json()
            if r.status_code < 400:
                st.patient_id = data.get("patient_id")
                st.identity_verified = True
                st.journey_id = data.get("journey_id")
                st.journey_code = data.get("journey_code")
            return data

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

        if name == "save_intake_progress":
            jid = str(args.get("journey_id") or st.journey_id or "")
            if not jid:
                jid, _ = await self._ensure_journey(api_client, headers, st)
                jid = jid or ""
            payload = {
                k: args[k]
                for k in ("doctor_id", "slot_id", "note")
                if args.get(k)
            }
            return await bridge.save_progress(jid, payload, session_id=st.jg_session_id)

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
            jid = str(args.get("journey_id") or st.journey_id or "")
            if not jid:
                jid, _ = await self._ensure_journey(api_client, headers, st)
                jid = jid or ""
            # "First available" means any day/time: drop an earlier preference instead of refusing.
            first_available = bool(_FIRST_AVAILABLE_RE.search(st.last_utterance or "")) and not args.get("slot_id")
            if first_available:
                args = {**args, "preferred_time": ""}
            elif not args.get("preferred_time") and st.time_preference:
                args = {**args, "preferred_time": st.time_preference}
            resolved_doc, resolved_slot, resolved_meta = await self._resolve_doctor_and_slot(
                api_client,
                headers,
                doctor_id=args.get("doctor_id"),
                doctor_name=args.get("doctor_name"),
                department=args.get("department"),
                slot_id=args.get("slot_id"),
                preferred_time=args.get("preferred_time"),
            )
            mismatch = None if first_available else await self._preference_mismatch(api_client, headers, st, args, resolved_meta)
            if mismatch:
                return mismatch
            res = await bridge.book_appointment(
                jid,
                doctor_id=resolved_doc,
                slot_id=resolved_slot,
                kind=str(args.get("kind") or "INITIAL"),
                report_id=args.get("report_id"),
                session_id=st.jg_session_id,
            )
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
            return res

        if name == "reschedule_appointment":
            jid = str(st.journey_id or "")
            if not jid:
                jid = (await self._ensure_journey(api_client, headers, st))[0] or ""
            cancel_req = str(args.get("cancel_request_id") or "")
            if not cancel_req:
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
                kind="INITIAL",
                session_id=st.jg_session_id,
            )
            return {
                "cancelled_request_id": cancel_req,
                "new_booking": booked,
                "resolved_slot": resolved_meta,
            }

        if name == "check_report_status":
            jid = str(args.get("journey_id") or st.journey_id or "")
            return await bridge.check_report_status(jid)

        if name == "request_follow_up":
            jid = str(args.get("journey_id") or st.journey_id or "")
            return await bridge.request_follow_up(
                jid,
                report_id=str(args.get("report_id") or "LAB-3001"),
                doctor_id=str(args.get("doctor_id") or "DOC-200"),
                test_name=str(args.get("test_name") or "CBC"),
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
            )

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

    @staticmethod
    def _names_match(spoken: str, registered: str) -> bool:
        a = re.sub(r"[^a-z ]", "", (spoken or "").lower()).split()
        b = re.sub(r"[^a-z ]", "", (registered or "").lower()).split()
        if not a or not b:
            return False
        if a[0] == b[0]:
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
        phone = self._normalize_phone(str(args.get("phone") or ""))
        if len(phone) != 10 and st.spoken_phone:
            phone = st.spoken_phone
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
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"}
        detected_lang = detect_spoken_language(transcript, hint=language_hint)
        st.language = detected_lang
        bridge_lang = "hi" if detected_lang == "hi" else "en"
        bridge = VoiceAgentBridge(api_client, token, enabled=True, language=bridge_lang)

        spoken_phone = extract_spoken_phone(transcript)
        if spoken_phone:
            st.spoken_phone = spoken_phone
        st.last_utterance = redact_text(transcript)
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
            self._safe_kb_search(transcript) if needs_kb else _empty_hits(),
        )
        latencies["context_ms"] = round((time.perf_counter() - t_ctx) * 1000, 2)
        st.journey_state = current_state
        kb_hits = [h for h in kb_raw if float(h.get("score") or 0) >= KB_PROMPT_MIN_SCORE]

        if safety_eval.must_escalate:
            if not current_jid:
                current_jid = await self._ensure_escalation_journey(api_client, headers, st)
            if current_jid:
                esc_res = await bridge.request_human_help(
                    current_jid,
                    concern_summary=safety_eval.redacted_summary or "Urgent red flag symptom",
                    risk_source="CIRCUIT_BREAKER",
                    urgency="EMERGENT",
                    session_id=st.jg_session_id,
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
        elif settings.OPENAI_API_KEY:
            st.messages.append({"role": "user", "content": redact_text(transcript)})
            trimmed_history = st.messages[-10:]
            llm_messages: list[dict[str, Any]] = [
                {"role": "system", "content": self._build_system_prompt(st, kb_hits)},
                *trimmed_history,
            ]
            grounded_sources.extend(kb_hits)

            t_llm = time.perf_counter()
            unverified_booking_in_turn = False
            g1_safe_fallback_text: str | None = None
            final_reply = ""

            oa_client = self._get_openai_client()
            # An unverified caller who just said a phone number is identifying themselves: make the
            # first round verify them instead of letting the model reply "one moment" and do nothing.
            says_new = bool(_NEW_CALLER_RE.search(transcript))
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
            force_register = says_new and bool(st.spoken_phone) and not st.identity_verified
            forced_action = False
            nudges = 0
            for _round in range(MAX_LLM_ROUNDS):
                tool_choice: Any = "auto"
                verified_now = st.identity_verified and bool(st.patient_id)
                if _round == MAX_LLM_ROUNDS - 1:
                    # Last round: the caller must hear a real answer, not a generic fallback.
                    tool_choice = "none"
                elif force_verify and _round == 0:
                    tool_choice = {"type": "function", "function": {"name": "verify_caller"}}
                elif force_register and _round == 0:
                    tool_choice = {"type": "function", "function": {"name": "register_new_patient"}}
                elif verified_now and not forced_action and (wants_move or wants_book):
                    forced_action = True
                    action = "reschedule_appointment" if wants_move else "book_appointment"
                    tool_choice = {"type": "function", "function": {"name": action}}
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
                    claims_unbacked_action = bool(_ACTION_CLAIM_RE.search(draft)) and not tool_calls_log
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
                        "content": json.dumps(result, default=str)[:4000],
                    })

                # verify_caller / register_new_patient may have changed who the caller is mid-turn.
                llm_messages[0] = {"role": "system", "content": self._build_system_prompt(st, kb_hits)}

            latencies["llm_ms"] = round((time.perf_counter() - t_llm) * 1000, 2)
            reply_text = scrub_internal_ids(final_reply) or (
                "Sorry, I could not complete that just now. Could you say it once more, or shall I connect you to the front desk?"
            )

            if unverified_booking_in_turn and _FALSE_CONFIRM_RE.search(reply_text):
                reply_text = g1_safe_fallback_text or self.renderer.render(
                    "T-PENDING-VERIFY", {}, verified=False, language=bridge_lang, strict=False
                )[0]

            st.messages.append({"role": "assistant", "content": reply_text})
        else:
            reply_text, tool_calls_log, grounded_sources = await self._deterministic_fallback_turn(
                transcript,
                api_client=api_client,
                token=token,
                bridge=bridge,
                st=st,
            )

        if st.journey_id:
            _, current_state = await self._ensure_journey(api_client, headers, st)

        payload = {
            "session_id": st.session_id,
            "transcript": redact_text(transcript),
            "reply_text": reply_text,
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
        await self._publish_live_call(payload, latencies)
        return payload

    async def _publish_live_call(self, payload: dict[str, Any], latencies: dict[str, float]) -> None:
        """Show this turn on the staff dashboard's Live Calls panel. Never affects the caller."""
        try:
            call = live_calls.record_turn(payload=payload, latencies=latencies)
            await get_queue().publish_staff(LiveCallBoard.event(call))
        except Exception:
            logger.debug("live call publish failed", exc_info=True)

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
    ) -> AsyncIterator[dict[str, Any]]:
        t_start = time.perf_counter()
        latencies: dict[str, float] = {}
        st = self.get_or_create_state(
            session_id,
            patient_id=patient_id,
            journey_id=journey_id,
            language=language_hint or "en",
        )

        transcript = (utterance or "").strip()
        if not transcript and audio_wav_b64:
            yield {"type": "state", "state": "transcribing", "turn_id": turn_id}
            raw_audio = base64.b64decode(audio_wav_b64)
            stt_res = await self.speech.transcribe_wav(raw_audio, language=language_hint)
            transcript = stt_res["text"]
            latencies["stt_ms"] = stt_res["latency_ms"]

            # Ignore background noise / clicks with fewer than 2 word characters
            if len(re.findall(r"[A-Za-z0-9\u0900-\u097F]", transcript)) < 2:
                yield {"type": "turn.ignored", "turn_id": turn_id, "reason": "noise_or_silence"}
                return

        if not transcript:
            yield {"type": "turn.ignored", "turn_id": turn_id, "reason": "empty"}
            return

        detected_lang = detect_spoken_language(transcript, hint=language_hint)
        yield {
            "type": "stt.final",
            "turn_id": turn_id,
            "session_id": st.session_id,
            "transcript": redact_text(transcript),
            "language_detected": detected_lang,
        }
        yield {"type": "state", "state": "thinking", "turn_id": turn_id}

        payload = await self._compute_turn_reply(
            transcript,
            api_client=api_client,
            token=token,
            st=st,
            language_hint=language_hint,
            latencies=latencies,
        )
        yield {"type": "reply.text", "turn_id": turn_id, **payload}

        if synthesize_audio and self.speech.is_configured and payload["reply_text"]:
            yield {"type": "state", "state": "speaking", "turn_id": turn_id}
            sentences = split_spoken_sentences(payload["reply_text"])
            total_tts_ms = 0.0
            for idx, sentence in enumerate(sentences):
                try:
                    wav_bytes, tts_ms = await self.speech.synthesize_wav(sentence)
                    total_tts_ms += tts_ms
                    b64_chunk = base64.b64encode(wav_bytes).decode("ascii")
                    yield {
                        "type": "tts.chunk",
                        "turn_id": turn_id,
                        "seq": idx,
                        "total_chunks": len(sentences),
                        "text": sentence,
                        "audio_wav_b64": b64_chunk,
                        "tts_ms": tts_ms,
                    }
                except Exception:
                    break
            if total_tts_ms > 0:
                latencies["tts_ms"] = round(total_tts_ms, 2)

        latencies["total_ms"] = round((time.perf_counter() - t_start) * 1000, 2)
        yield {"type": "turn.complete", "turn_id": turn_id, "latencies_ms": latencies}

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
                    "ai_components": ["Smallest Pulse STT", "OpenAI gpt-5-nano", "text-embedding-3-small RAG", "Smallest Lightning TTS"],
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
