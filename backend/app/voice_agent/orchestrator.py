import asyncio
import base64
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx

from app.journeyguard.config import settings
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
                    "phone": {"type": "string", "description": "10-digit contact number or 0000000000"},
                    "language": {"type": "string", "enum": ["en", "hi", "hinglish"]},
                },
                "required": ["full_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_patient_context",
            "description": "Load the returning patient's active care journey, confirmed appointment, and deterministic next actions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patient_id": {"type": "string", "description": "Hospital patient ID such as PAT-1001"},
                },
                "required": ["patient_id"],
            },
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
            "description": "Check open doctor appointment slots and departments.",
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {"type": "string"},
                    "department": {"type": "string"},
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
            "description": "Cancel an existing confirmed appointment request and book a new open slot atomically without duplicates.",
            "parameters": {
                "type": "object",
                "properties": {
                    "journey_id": {"type": "string"},
                    "cancel_request_id": {"type": "string"},
                    "new_doctor_id": {"type": "string"},
                    "doctor_name": {"type": "string"},
                    "department": {"type": "string"},
                    "new_slot_id": {"type": "string"},
                    "preferred_time": {"type": "string"},
                },
                "required": ["journey_id", "cancel_request_id"],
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


def detect_spoken_language(text: str, hint: str | None = None) -> str:
    if _DEVANAGARI_RE.search(text or ""):
        return "hi"
    tokens = set(re.findall(r"[a-z]+", (text or "").lower()))
    if len(tokens & _HINGLISH_MARKERS) >= 2:
        return "hinglish"
    if hint in ("en", "hi", "hinglish"):
        return hint
    return "en"


@dataclass
class ConversationState:
    session_id: str
    patient_id: str | None = "PAT-1001"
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
        sid = session_id or f"voice-{uuid4().hex[:10]}"
        st = self._sessions.get(sid)
        if st is None:
            st = ConversationState(
                session_id=sid,
                patient_id=patient_id or "PAT-1001",
                journey_id=journey_id,
                language=language,
            )
            self._sessions[sid] = st
        else:
            if patient_id:
                st.patient_id = patient_id
            if journey_id:
                st.journey_id = journey_id
        return st

    def _build_system_prompt(self, st: ConversationState) -> str:
        return (
            "You are Vaani, the warm, capable AI hospital front-desk receptionist for Team VAP Hospital, protected by JourneyGuard.\n"
            f"Current context: session_id={st.session_id}, patient_id={st.patient_id or 'UNKNOWN'}, "
            f"journey_id={st.journey_id or 'NONE'}, journey_code={st.journey_code or 'NONE'}.\n"
            "STRICT RULES:\n"
            "1. Speak concisely in 1-3 natural conversational sentences suitable for voice playback.\n"
            "2. Match the caller's language naturally: reply in English if spoken in English, Hindi if spoken in Hindi, or natural Hinglish if spoken in Hinglish.\n"
            "3. NEVER diagnose, prescribe medication, or give clinical advice. If asked, decline gently and offer a doctor consultation or nurse handoff.\n"
            "4. NEVER claim an appointment is confirmed unless `book_appointment` or `reschedule_appointment` explicitly returned `verified: true`.\n"
            "5. Use `search_hospital_knowledge` for policies, preparation steps, timings, doctors, or insurance — do not invent hospital policies.\n"
            "6. If a new patient asks to register or book without having an ID, collect/register via `register_new_patient` or inspect returning patient state via `get_patient_context`.\n"
            "7. Always call `list_available_slots` (with `only_open=true`) before quoting times or pass `doctor_name`, `department`, and `preferred_time` into `book_appointment` so JourneyGuard books a real OPEN IST slot.\n"
            "8. Our 10 OPD departments and Indian doctors are: Cardiology (Dr. Arjun Patel, DOC-200), General Medicine (Dr. Priya Sharma, DOC-201), Orthopedics (Dr. Rajesh Nair, DOC-202), Pediatrics (Dr. Meera Iyer, DOC-203), Dermatology (Dr. Vikram Deshmukh, DOC-204), ENT (Dr. Ananya Kulkarni, DOC-205), Neurology (Dr. Siddharth Verma, DOC-206), Gynecology (Dr. Kavita Joshi, DOC-207), Ophthalmology (Dr. Rohan Chatterjee, DOC-208), Gastroenterology (Dr. Deepika Menon, DOC-209)."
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

        open_slots = [s for s in all_slots if s.get("status") == "OPEN"] or all_slots
        candidates = list(open_slots)

        if doctor_id:
            by_doc = [s for s in candidates if s.get("doctor_id") == doctor_id]
            if by_doc:
                candidates = by_doc

        dept_aliases = {
            "cardio": "cardiology",
            "heart": "cardiology",
            "general": "general medicine",
            "physician": "general medicine",
            "fever": "general medicine",
            "ortho": "orthopedics",
            "bone": "orthopedics",
            "joint": "orthopedics",
            "pediatric": "pediatrics",
            "child": "pediatrics",
            "kid": "pediatrics",
            "derma": "dermatology",
            "skin": "dermatology",
            "ent": "ent",
            "ear": "ent",
            "throat": "ent",
            "nose": "ent",
            "neuro": "neurology",
            "brain": "neurology",
            "gynec": "gynecology",
            "women": "gynecology",
            "eye": "ophthalmology",
            "ophthalm": "ophthalmology",
            "vision": "ophthalmology",
            "gastro": "gastroenterology",
            "stomach": "gastroenterology",
        }
        target_dept = (department or "").strip().lower()
        if not target_dept and hint_text:
            for kw, dept_name in dept_aliases.items():
                if kw in hint_text:
                    target_dept = dept_name
                    break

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
                s for s in candidates if target_dept in str(s.get("department", "")).lower()
            ]
            if dept_matched:
                candidates = dept_matched

        time_query = " ".join(p for p in [preferred_time or "", utterance_hint or ""] if p).strip()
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

        chosen = candidates[0]
        return (chosen["doctor_id"], chosen["slot_id"], chosen)

    async def _ensure_journey(
        self,
        api_client: httpx.AsyncClient,
        headers: dict[str, str],
        st: ConversationState,
    ) -> tuple[str | None, str]:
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

        if name == "register_new_patient":
            r = await api_client.post(
                "/api/jg/v1/patients/register",
                json={
                    "full_name": args.get("full_name", "Demo Patient"),
                    "phone": args.get("phone", "0000000000"),
                    "language": args.get("language", st.language if st.language in ("en", "hi", "hinglish") else "en"),
                    "is_synthetic": True,
                },
                headers=headers,
            )
            data = r.json()
            if r.status_code < 400:
                st.patient_id = data.get("patient_id")
                st.journey_id = data.get("journey_id")
                st.journey_code = data.get("journey_code")
            return data

        if name == "get_patient_context":
            pid = str(args.get("patient_id") or st.patient_id or "PAT-1001")
            try:
                data = await bridge.get_patient_context(pid)
                st.patient_id = pid
                st.journey_id = data.get("journey_id")
                st.journey_code = data.get("journey_code")
                return data
            except httpx.HTTPStatusError as exc:
                return {"error": True, "status_code": exc.response.status_code, "detail": exc.response.text}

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
            if args.get("department"):
                params["department"] = args["department"]
            if args.get("only_open"):
                params["only_open"] = "true"
            r = await api_client.get("/api/jg/v1/slots", params=params, headers=headers)
            return r.json()

        if name == "book_appointment":
            jid = str(args.get("journey_id") or st.journey_id or "")
            if not jid:
                jid, _ = await self._ensure_journey(api_client, headers, st)
                jid = jid or ""
            resolved_doc, resolved_slot, resolved_meta = await self._resolve_doctor_and_slot(
                api_client,
                headers,
                doctor_id=args.get("doctor_id"),
                doctor_name=args.get("doctor_name"),
                department=args.get("department"),
                slot_id=args.get("slot_id"),
                preferred_time=args.get("preferred_time"),
            )
            res = await bridge.book_appointment(
                jid,
                doctor_id=resolved_doc,
                slot_id=resolved_slot,
                kind=str(args.get("kind") or "INITIAL"),
                report_id=args.get("report_id"),
                session_id=st.jg_session_id,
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
            jid = str(args.get("journey_id") or st.journey_id or "")
            cancel_req = str(args.get("cancel_request_id") or "")
            cancel_r = await api_client.post(
                f"/api/jg/v1/appointment-requests/{cancel_req}/cancel",
                headers=headers,
            )
            if cancel_r.status_code >= 400:
                return {"error": True, "status_code": cancel_r.status_code, "detail": cancel_r.json()}
            resolved_doc, resolved_slot, resolved_meta = await self._resolve_doctor_and_slot(
                api_client,
                headers,
                doctor_id=args.get("new_doctor_id"),
                doctor_name=args.get("doctor_name"),
                department=args.get("department"),
                slot_id=args.get("new_slot_id"),
                preferred_time=args.get("preferred_time"),
            )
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
            jid = str(args.get("journey_id") or st.journey_id or "")
            return await bridge.request_human_help(
                jid,
                concern_summary=str(args.get("concern_summary") or "Urgent symptom reported"),
                risk_source="CIRCUIT_BREAKER",
                urgency=str(args.get("urgency") or "EMERGENT"),
                session_id=st.jg_session_id,
            )

        return {"error": True, "message": f"Unknown tool {name}"}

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

        ctx = await self._execute_tool(
            "get_patient_context",
            {"patient_id": st.patient_id or "PAT-1001"},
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

        current_jid, current_state = await self._ensure_journey(api_client, headers, st)

        safety_eval = self.safety.evaluate(transcript)
        tool_calls_log: list[dict[str, Any]] = []
        grounded_sources: list[dict[str, Any]] = []

        if safety_eval.must_escalate:
            if not current_jid and st.patient_id:
                current_jid, current_state = await self._ensure_journey(api_client, headers, st)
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
                {"role": "system", "content": self._build_system_prompt(st)},
                *trimmed_history,
            ]

            t_llm = time.perf_counter()
            unverified_booking_in_turn = False
            g1_safe_fallback_text: str | None = None
            final_reply = ""

            oa_client = self._get_openai_client()
            for _round in range(4):
                oa_resp = await oa_client.post(
                    f"{settings.OPENAI_BASE_URL.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": settings.OPENAI_CHAT_MODEL,
                        "reasoning_effort": "minimal",
                        "max_completion_tokens": 1024,
                        "messages": llm_messages,
                        "tools": OPENAI_TOOLS_SCHEMA,
                        "tool_choice": "auto",
                    },
                )
                oa_resp.raise_for_status()
                choice_msg = (oa_resp.json().get("choices") or [{}])[0].get("message") or {}
                tcalls = choice_msg.get("tool_calls") or []
                llm_messages.append(choice_msg)

                if not tcalls:
                    final_reply = str(choice_msg.get("content") or "").strip()
                    break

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

            latencies["llm_ms"] = round((time.perf_counter() - t_llm) * 1000, 2)
            reply_text = final_reply or "I have updated your care journey. How else can I assist you?"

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

        return {
            "session_id": st.session_id,
            "transcript": redact_text(transcript),
            "reply_text": reply_text,
            "language_detected": detected_lang,
            "journey_id": st.journey_id,
            "journey_code": st.journey_code,
            "patient_id": st.patient_id,
            "journey_state": current_state,
            "tool_calls": tool_calls_log,
            "grounded_sources": [
                {"doc_id": g["doc_id"], "title": g["title"], "score": g.get("score")}
                for g in grounded_sources
            ],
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
