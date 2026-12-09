import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from app.journeyguard.config import settings
from app.journeyguard.security.redaction import redact_text
from app.journeyguard.services.templates import CONFIRMATION_TEMPLATES, TEMPLATES

# Prototype-only emergency phrase backstop (NEVER presented as clinical detection).
# Real clinical risk detection belongs to the main project's safety circuit breaker (I8).
KEYWORD_FALLBACK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(chest\s+pain|chest\s+tightness|heart\s+attack|stroke)\b", re.IGNORECASE),
    re.compile(r"\b(can'?t\s+breathe|difficulty\s+breathing|shortness\s+of\s+breath)\b", re.IGNORECASE),
    re.compile(r"\b(severe\s+bleeding|unconscious|suicid(?:e|al)|fainted|emergency)\b", re.IGNORECASE),
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_I18N_DIR = _REPO_ROOT / "frontend" / "i18n"


def detect_emergency_signal(utterance: str) -> dict[str, str] | None:
    """
    Prototype-only demonstration backstop (risk_source='KEYWORD_FALLBACK').
    Not a clinical triage classifier.
    """
    if not utterance:
        return None
    for pat in KEYWORD_FALLBACK_PATTERNS:
        m = pat.search(utterance)
        if m:
            summary = redact_text(utterance.strip())[:500]
            return {
                "risk_source": "KEYWORD_FALLBACK",
                "urgency": "EMERGENT",
                "concern_summary": summary,
            }
    return None


class VoiceTemplateRenderer:
    """Loads shared EN/HI templates from frontend/i18n and enforces G1 before rendering."""

    def __init__(self, i18n_dir: Path | None = None) -> None:
        self._dir = i18n_dir or _I18N_DIR
        self._dicts: dict[str, dict[str, str]] = {}
        for lang in ("en", "hi"):
            path = self._dir / f"{lang}.json"
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                self._dicts[lang] = dict(data.get("templates") or {})
            elif lang == "en":
                self._dicts[lang] = dict(TEMPLATES)

    def render(
        self,
        template_id: str,
        facts: dict[str, Any] | None = None,
        *,
        verified: bool = False,
        language: str = "en",
        strict: bool = True,
    ) -> tuple[str, str]:
        """
        Render `(spoken_text, effective_template_id)` enforcing G1:
        Confirmation templates cannot be emitted unless `verified is True`.
        """
        effective_id = template_id
        if effective_id in CONFIRMATION_TEMPLATES and not verified:
            if strict:
                raise PermissionError(
                    f"Confirmation template {effective_id!r} blocked without verified=True (G1)"
                )
            effective_id = "T-PENDING-VERIFY"

        lang_key = "hi" if language == "hi" and "hi" in self._dicts else "en"
        catalog = self._dicts.get(lang_key) or TEMPLATES
        raw = catalog.get(effective_id) or TEMPLATES.get(effective_id, "")
        safe_facts = {
            "doctor": "your doctor",
            "date": "the selected date",
            "time": "the selected time",
            "ref": "",
            "name": "there",
            "test": "lab",
            **(facts or {}),
        }
        return raw.format(**safe_facts), effective_id


class VoiceAgentBridge:
    """Reference Section 16.4 voice-agent tool wrapper behind `JG_ENABLED`."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        *,
        enabled: bool | None = None,
        language: str = "en",
        renderer: VoiceTemplateRenderer | None = None,
    ) -> None:
        self.client = client
        self.token = token
        self.enabled = settings.JG_ENABLED if enabled is None else enabled
        self.language = language
        self.renderer = renderer or VoiceTemplateRenderer()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def report_template_delivered(
        self,
        journey_id: UUID | str,
        template_id: str,
        *,
        verified: bool = False,
        request_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "template_id": template_id,
            "verified": verified,
        }
        if request_id:
            payload["request_id"] = request_id
        if session_id:
            payload["session_id"] = session_id
        resp = await self.client.post(
            f"/api/jg/v1/journeys/{journey_id}/template-delivered",
            json=payload,
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # Tool 1: get_patient_context
    async def get_patient_context(self, patient_id: str) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False, "next_actions": []}
        resp = await self.client.get(
            f"/api/jg/v1/patients/{patient_id}/journey/active",
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # Tool 2: save_progress
    async def save_progress(
        self,
        journey_id: UUID | str,
        data: dict[str, Any],
        *,
        state: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False, "saved": True}
        payload: dict[str, Any] = {"kind": "INTENT", "data": data}
        if state:
            payload["state"] = state
        if session_id:
            payload["session_id"] = session_id
        resp = await self.client.post(
            f"/api/jg/v1/journeys/{journey_id}/checkpoints",
            json=payload,
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()

    # Tool 3: book_appointment
    async def book_appointment(
        self,
        journey_id: UUID | str,
        *,
        doctor_id: str,
        slot_id: str,
        slot_start: str | None = None,
        kind: str = "INITIAL",
        report_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False, "verified": False, "status": "DISABLED"}
        payload: dict[str, Any] = {
            "doctor_id": doctor_id,
            "slot_id": slot_id,
            "kind": kind,
        }
        if slot_start:
            payload["slot_start"] = slot_start
        if report_id:
            payload["report_id"] = report_id

        resp = await self.client.post(
            f"/api/jg/v1/journeys/{journey_id}/appointments",
            json=payload,
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            return {
                "error": True,
                "status_code": resp.status_code,
                "detail": resp.json(),
            }
        data = resp.json()
        verified = bool(data.get("verified", False))
        voice = data.get("voice") or {"template_id": "T-PENDING-VERIFY", "facts": {}}
        spoken_text, eff_tpl = self.renderer.render(
            voice.get("template_id", "T-PENDING-VERIFY"),
            voice.get("facts") or {},
            verified=verified,
            language=self.language,
            strict=False,
        )
        await self.report_template_delivered(
            journey_id,
            eff_tpl,
            verified=verified,
            request_id=data.get("request_id"),
            session_id=session_id,
        )
        data["spoken_text"] = spoken_text
        data["delivered_template_id"] = eff_tpl
        return data

    # Tool 4: check_report_status
    async def check_report_status(
        self,
        journey_id: UUID | str,
        *,
        doctor_name: str = "your doctor",
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False, "reports": []}
        resp = await self.client.get(
            f"/api/jg/v1/journeys/{journey_id}/reports",
            headers=self._headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        reports = data.get("items") or data.get("reports") or []
        if reports:
            rep = reports[0]
            tpl_id = "T-REPORT-READY" if rep.get("status") == "READY" else "T-REPORT-STATUS-PENDING"
            facts = {"test": rep.get("test_name") or "lab", "doctor": doctor_name}
        else:
            tpl_id = "T-REPORT-STATUS-PENDING"
            facts = {"test": "lab", "doctor": doctor_name}
        spoken_text, eff_tpl = self.renderer.render(
            tpl_id, facts, verified=True, language=self.language, strict=False
        )
        data["spoken_text"] = spoken_text
        data["template_id"] = eff_tpl
        return data

    # Tool 5: request_follow_up
    async def request_follow_up(
        self,
        journey_id: UUID | str,
        *,
        report_id: str,
        doctor_id: str,
        test_name: str = "CBC",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False, "status": "DISABLED"}
        resp = await self.client.post(
            f"/api/jg/v1/journeys/{journey_id}/follow-ups",
            json={"report_id": report_id, "doctor_id": doctor_id, "test_name": test_name},
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            body = resp.json()
            tpl_id = (body.get("voice") or {}).get("template_id") or "T-REPORT-PENDING"
            spoken_text, eff_tpl = self.renderer.render(
                tpl_id,
                {"test": test_name},
                verified=False,
                language=self.language,
                strict=False,
            )
            return {
                "error": True,
                "status_code": resp.status_code,
                "detail": body,
                "spoken_text": spoken_text,
                "delivered_template_id": eff_tpl,
            }
        data = resp.json()
        voice = data.get("voice") or {"template_id": "T-REPORT-READY", "facts": {"test": test_name}}
        spoken_text, eff_tpl = self.renderer.render(
            voice.get("template_id", "T-REPORT-READY"),
            voice.get("facts") or {"test": test_name},
            verified=True,
            language=self.language,
            strict=False,
        )
        await self.report_template_delivered(
            journey_id, eff_tpl, verified=False, session_id=session_id
        )
        data["spoken_text"] = spoken_text
        data["delivered_template_id"] = eff_tpl
        return data

    # Tool 6: request_human_help
    async def request_human_help(
        self,
        journey_id: UUID | str,
        *,
        concern_summary: str,
        risk_source: str = "CIRCUIT_BREAKER",
        urgency: str = "IMMEDIATE",
        unfinished_request: dict[str, Any] | None = None,
        session_id: str | None = None,
        callback_phone: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False, "escalated": False}
        mapped_urgency = "EMERGENT" if urgency in ("IMMEDIATE", "EMERGENT") else urgency
        payload: dict[str, Any] = {
            "risk_source": risk_source,
            "urgency": mapped_urgency,
            "concern_summary": redact_text(concern_summary)[:500],
        }
        if unfinished_request is not None:
            payload["unfinished_request"] = unfinished_request
        if session_id:
            payload["session_id"] = session_id
        if callback_phone:
            payload["callback_phone"] = callback_phone

        resp = await self.client.post(
            f"/api/jg/v1/journeys/{journey_id}/escalations",
            json=payload,
            headers=self._headers(),
        )
        resp.raise_for_status()
        data = resp.json()
        spoken_text, eff_tpl = self.renderer.render(
            "T-ESCALATION", {}, verified=False, language=self.language, strict=False
        )
        await self.report_template_delivered(
            journey_id, eff_tpl, verified=False, session_id=session_id
        )
        data["spoken_text"] = spoken_text
        data["delivered_template_id"] = eff_tpl
        return data

    async def handle_utterance_safety_check(
        self,
        journey_id: UUID | str,
        utterance: str,
        *,
        unfinished_request: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Run prototype KEYWORD_FALLBACK detector before routine tools; escalates immediately if matched."""
        signal = detect_emergency_signal(utterance)
        if not signal:
            return None
        return await self.request_human_help(
            journey_id,
            concern_summary=signal["concern_summary"],
            risk_source=signal["risk_source"],
            urgency=signal["urgency"],
            unfinished_request=unfinished_request,
            session_id=session_id,
        )

    async def recover_journey(
        self,
        journey_id: UUID | str,
        *,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return {"jg_enabled": False}
        resp = await self.client.post(
            f"/api/jg/v1/journeys/{journey_id}/recover",
            json={"session_id": session_id},
            headers=self._headers(),
        )
        if resp.status_code == 403:
            spoken_text, eff_tpl = self.renderer.render(
                "T-ACCESS-DENIED", {}, verified=False, language=self.language, strict=False
            )
            return {
                "error": True,
                "status_code": 403,
                "spoken_text": spoken_text,
                "delivered_template_id": eff_tpl,
            }
        resp.raise_for_status()
        data = resp.json()
        voice = data.get("voice") or {"template_id": "T-RECOVERED-RESUME", "facts": {}}
        tpl_id = voice.get("template_id") or "T-RECOVERED-RESUME"
        verified = tpl_id in CONFIRMATION_TEMPLATES
        spoken_text, eff_tpl = self.renderer.render(
            tpl_id,
            voice.get("facts") or {},
            verified=verified,
            language=self.language,
            strict=False,
        )
        data["spoken_text"] = spoken_text
        data["delivered_template_id"] = eff_tpl
        return data
