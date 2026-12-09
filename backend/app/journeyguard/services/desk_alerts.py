"""Desk phone alerts: when the receptionist hands a caller to a person, or raises an emergency, the front-desk phone
gets a push notification with a one-tap call-back button.

It uses ntfy (https://ntfy.sh): free, no account, open source (a hospital can run its own server). The desk phone
installs the ntfy app and subscribes to the topic in DESK_ALERT_NTFY_TOPIC; nothing is sent while that is empty.

Alerts go out in the background once the handoff or escalation is saved, so a call never waits on them. Each
outcome is recorded: the handoff row shows whether the desk phone was alerted, and the journey timeline gets a
DESK_PHONE_ALERTED (or DESK_PHONE_ALERT_FAILED) event.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

import httpx
from sqlalchemy import select

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import SYSTEM_ACTOR
from app.journeyguard.models import Patient, PatientJourney, PendingTask
from app.journeyguard.security.redaction import redact_text
from app.journeyguard.services.phone_numbers import normalize_phone, pretty_phone

logger = logging.getLogger(__name__)

# The record opened for a caller who never verified who they are (see the orchestrator's escalation journey).
_PLACEHOLDER_NAME = "unidentified caller"
_PLACEHOLDER_PHONE = "0000000000"

HANDOFF_LABELS = {
    "CALLER_REQUEST": "Asked for a person",
    "CALLER_UPSET": "Caller upset",
    "CALLER_CONFUSED": "Caller confused",
    "AGENT_CANNOT_HELP": "AI could not help",
    "VERIFICATION_FAILED": "Could not verify identity",
}

# Alerts still being sent. asyncio keeps only weak references to tasks, so they are held here until done.
_IN_FLIGHT: set[asyncio.Task[Any]] = set()


@dataclass(frozen=True)
class DeskAlert:
    kind: Literal["handoff", "emergency", "test"]
    caller_name: str | None = None
    callback_phone: str | None = None
    reason: str | None = None
    summary: str = ""
    journey_code: str | None = None


def ntfy_message(alert: DeskAlert, *, topic: str, dashboard_url: str = "") -> dict[str, Any]:
    """The JSON ntfy publishes: title, text, priority, and a call-back button when there is a number to call."""
    phone = normalize_phone(alert.callback_phone)
    who = (alert.caller_name or "").strip() or "Unidentified caller"
    summary = redact_text(" ".join(alert.summary.split()))[:280]
    ref = f"Journey {alert.journey_code}" if alert.journey_code else ""

    if alert.kind == "emergency":
        title, priority, tags = f"EMERGENCY: {who} needs help now", 5, ["rotating_light"]
        lines = [summary or "Urgent symptoms reported on a call.", ref]
    elif alert.kind == "handoff":
        title, priority, tags = f"Caller waiting for the desk: {who}", 4, ["telephone_receiver"]
        label = HANDOFF_LABELS.get(alert.reason or "", alert.reason or "Asked for a person")
        lines = [" · ".join(p for p in (label, ref) if p), summary]
    else:
        title, priority, tags = "Desk phone connected", 3, ["white_check_mark"]
        lines = ["Test from the AI receptionist. Callers handed to the desk, and emergencies, will alert this phone."]

    if phone:
        lines.append(f"Call back: {pretty_phone(phone)}")
    elif alert.kind != "test":
        lines.append("No call-back number: open the staff dashboard.")

    body: dict[str, Any] = {
        "topic": topic,
        "title": title[:150],
        "message": "\n".join(line for line in lines if line)[:1500],
        "priority": priority,
        "tags": tags,
    }
    actions: list[dict[str, Any]] = []
    if phone:
        body["click"] = f"tel:{phone}"
        actions.append({"action": "view", "label": "Call back", "url": f"tel:{phone}", "clear": True})
    if dashboard_url and alert.kind != "test":
        actions.append({"action": "view", "label": "Dashboard", "url": dashboard_url})
    if actions:
        body["actions"] = actions
    return body


class DeskAlerter:
    def __init__(
        self,
        *,
        topic: str,
        server: str = "https://ntfy.sh",
        token: str = "",
        dashboard_url: str = "",
        uow_factory: Any = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 6.0,
        retry_after_s: float = 1.0,
    ) -> None:
        self.topic = topic.strip().strip("/")
        self.server = (server or "https://ntfy.sh").rstrip("/")
        self.token = token
        self.dashboard_url = dashboard_url
        self.uow_factory = uow_factory
        self.transport = transport
        self.timeout_s = timeout_s
        self.retry_after_s = retry_after_s

    @classmethod
    def from_settings(cls, uow_factory: Any = None) -> DeskAlerter:
        return cls(
            topic=settings.DESK_ALERT_NTFY_TOPIC,
            server=settings.DESK_ALERT_NTFY_SERVER,
            token=settings.DESK_ALERT_NTFY_TOKEN,
            dashboard_url=settings.DESK_ALERT_DASHBOARD_URL,
            uow_factory=uow_factory,
        )

    @property
    def enabled(self) -> bool:
        return bool(self.topic)

    async def send(self, alert: DeskAlert) -> bool:
        """Publish one alert. Never raises: a failure is logged and returned as False."""
        if not self.enabled:
            return False
        body = ntfy_message(alert, topic=self.topic, dashboard_url=self.dashboard_url)
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_s, transport=self.transport) as client:
                    r = await client.post(self.server + "/", json=body, headers=headers)
                if r.status_code < 300:
                    return True
                if r.status_code < 500 and r.status_code != 429:
                    logger.warning("desk alert refused by ntfy (HTTP %s): check the topic and token", r.status_code)
                    return False
            except httpx.HTTPError as exc:
                logger.warning("desk alert not sent (%s)", type(exc).__name__)
            if attempt == 0:
                await asyncio.sleep(self.retry_after_s)
        return False

    def notify_handoff(
        self,
        *,
        task_id: str,
        journey_id: str,
        journey_code: str | None,
        reason: str,
        summary: str,
        caller_name: str | None,
        callback_phone: str | None,
    ) -> None:
        """Alert the desk about a caller waiting for a person (sent in the background)."""
        if not self.enabled:
            return
        alert = DeskAlert(
            kind="handoff", caller_name=caller_name, callback_phone=callback_phone,
            reason=reason, summary=summary, journey_code=journey_code,
        )
        _spawn(self._deliver(alert, journey_id=journey_id, task_id=task_id))

    def notify_emergency(
        self,
        *,
        journey_id: str,
        journey_code: str | None,
        summary: str,
        callback_phone: str | None,
        escalation_id: str | None = None,
    ) -> None:
        """Alert the desk about an emergency raised on a call (sent in the background, highest priority)."""
        if not self.enabled:
            return
        alert = DeskAlert(kind="emergency", callback_phone=callback_phone, summary=summary, journey_code=journey_code)
        _spawn(self._deliver(alert, journey_id=journey_id, escalation_id=escalation_id))

    async def _deliver(
        self,
        alert: DeskAlert,
        *,
        journey_id: str,
        task_id: str | None = None,
        escalation_id: str | None = None,
    ) -> None:
        try:
            name, phone = await self._contact_on_file(journey_id)
            alert = DeskAlert(
                kind=alert.kind,
                caller_name=alert.caller_name or name,
                callback_phone=normalize_phone(alert.callback_phone) or phone,
                reason=alert.reason,
                summary=alert.summary,
                journey_code=alert.journey_code,
            )
            ok = await self.send(alert)
            await self._record(alert, ok, journey_id=journey_id, task_id=task_id, escalation_id=escalation_id)
        except Exception:
            logger.exception("desk alert failed")

    async def _contact_on_file(self, journey_id: str) -> tuple[str | None, str | None]:
        """The patient's name and phone from the journey, unless it is the unidentified-caller placeholder."""
        if self.uow_factory is None:
            return None, None
        async with self.uow_factory() as uow:
            row = (
                await uow.session.execute(
                    select(Patient.full_name, Patient.phone)
                    .join(PatientJourney, PatientJourney.patient_id == Patient.patient_id)
                    .where(PatientJourney.journey_id == UUID(str(journey_id)))
                )
            ).first()
        if row is None:
            return None, None
        full_name, phone = row
        name = None if (full_name or "").strip().lower() == _PLACEHOLDER_NAME else full_name
        on_file = None if (phone or "").strip() in ("", _PLACEHOLDER_PHONE) else normalize_phone(phone)
        return name, on_file

    async def _record(
        self,
        alert: DeskAlert,
        ok: bool,
        *,
        journey_id: str,
        task_id: str | None,
        escalation_id: str | None,
    ) -> None:
        if self.uow_factory is None:
            return
        status = "SENT" if ok else "FAILED"
        async with self.uow_factory() as uow:
            # Lock the journey first, like every other writer: its events are numbered and hash-chained in order,
            # and the handoff payload is updated under the same lock.
            journey = await uow.journeys.lock(UUID(str(journey_id)))
            if task_id:
                task = await uow.session.get(PendingTask, UUID(str(task_id)))
                if task is not None:
                    task.payload = {
                        **(task.payload or {}),
                        "desk_alert": {
                            "status": status,
                            "at": datetime.now(timezone.utc).isoformat(),
                            "callback_phone": normalize_phone(alert.callback_phone),
                        },
                    }
            if journey is not None:
                await uow.events.append(
                    journey,
                    "DESK_PHONE_ALERTED" if ok else "DESK_PHONE_ALERT_FAILED",
                    actor=SYSTEM_ACTOR,
                    source="DESK_PHONE",
                    payload={
                        "kind": alert.kind,
                        "task_id": task_id,
                        "escalation_id": escalation_id,
                        "has_callback_number": bool(alert.callback_phone),
                    },
                )


def _spawn(coro: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _IN_FLIGHT.add(task)
    task.add_done_callback(_IN_FLIGHT.discard)


async def drain() -> None:
    """Wait for alerts still being sent (tests, and a clean shutdown)."""
    while _IN_FLIGHT:
        await asyncio.gather(*list(_IN_FLIGHT), return_exceptions=True)
