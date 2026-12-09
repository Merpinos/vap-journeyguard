"""Desk phone alerts end to end (ntfy faked): a handoff or emergency raised on a call alerts the desk phone, the
outcome is recorded on the handoff and in the journey timeline, and a number given later alerts the desk again."""

import json

import httpx
import pytest

from app.journeyguard.deps.services import get_desk_alerter
from app.journeyguard.services import desk_alerts
from app.journeyguard.services.desk_alerts import DeskAlerter
from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


class _Ntfy:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.sent: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.content))
        return httpx.Response(self.status, json={})


def _desk_phone(harness, status: int = 200) -> _Ntfy:
    ntfy = _Ntfy(status)
    alerter = DeskAlerter(
        topic="desk-test", server="https://ntfy.example", uow_factory=harness.uow_factory,
        transport=httpx.MockTransport(ntfy), retry_after_s=0,
    )
    harness.app.dependency_overrides[get_desk_alerter] = lambda: alerter
    return ntfy


async def _journey(harness, pat_id: str) -> str:
    r = await harness.client.post(
        "/api/jg/v1/journeys",
        json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
        headers=harness.headers(role="staff"),
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["journey_id"]


async def _events(harness, jid: str, kind: str) -> list[dict]:
    r = await harness.client.get(f"/api/jg/v1/journeys/{jid}/events?type={kind}", headers=harness.headers(role="staff"))
    return r.json()["items"]


@pytest.mark.asyncio
async def test_a_handoff_alerts_the_desk_phone_once_and_a_later_number_alerts_it_again(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    ntfy = _desk_phone(harness)
    try:
        jid = await _journey(harness, pat_id)
        voice, staff = harness.headers(role="voice_agent"), harness.headers(role="staff")
        body = {"reason": "CALLER_REQUEST", "summary": "Wants to talk about a refund", "callback_phone": "98123 45678"}
        first = await harness.client.post(f"/api/jg/v1/journeys/{jid}/handoffs", json=body, headers=voice)
        assert first.status_code == 201, first.text
        hid = first.json()["handoff_id"]
        await desk_alerts.drain()
        (push,) = ntfy.sent
        assert push["priority"] == 4 and push["click"] == "tel:+919812345678"
        assert push["title"] == f"Caller waiting for the desk: Test Patient {pat_id.rsplit('-', 1)[-1]}"  # from the record
        assert "Wants to talk about a refund" in push["message"]

        # The same caller asking again does not ring the desk twice.
        again = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/handoffs", json={**body, "reason": "CALLER_UPSET"}, headers=voice
        )
        assert again.json()["created"] is False
        await desk_alerts.drain()
        assert len(ntfy.sent) == 1

        items = (await harness.client.get("/api/jg/v1/handoffs", headers=staff)).json()["items"]
        mine = next(i for i in items if i["handoff_id"] == hid)
        assert mine["callback_phone"] == "+919812345678" and mine["desk_alert"]["status"] == "SENT"
        assert len(await _events(harness, jid, "DESK_PHONE_ALERTED")) == 1

        # A different number given later is saved and sent to the desk; the same one again changes nothing.
        url = f"/api/jg/v1/handoffs/{hid}/callback"
        added = await harness.client.post(url, json={"callback_phone": "+91 99887 76655"}, headers=voice)
        assert added.json()["callback_saved"] is True and added.json()["desk_alerted"] is True
        await desk_alerts.drain()
        assert len(ntfy.sent) == 2 and ntfy.sent[1]["click"] == "tel:+919988776655"
        same = await harness.client.post(url, json={"callback_phone": "9988776655"}, headers=voice)
        assert same.json()["callback_saved"] is False
        assert (await harness.client.post(url, json={"callback_phone": "12"}, headers=voice)).status_code == 422
        web = harness.headers(role="web_caller")
        assert (await harness.client.post(url, json={"callback_phone": "9988776655"}, headers=web)).status_code == 403
    finally:
        await desk_alerts.drain()
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_an_emergency_alerts_the_desk_phone_at_top_priority(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    ntfy = _desk_phone(harness)
    try:
        jid = await _journey(harness, pat_id)
        body = {
            "risk_source": "CIRCUIT_BREAKER", "urgency": "EMERGENT", "concern_summary": "Chest pain and sweating",
            "callback_phone": "9812345678",
        }
        first = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/escalations", json=body, headers=harness.headers(role="system")
        )
        assert first.status_code == 201, first.text
        repeat = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/escalations", json=body, headers=harness.headers(role="system")
        )
        assert repeat.status_code == 200  # merged into the open emergency
        await desk_alerts.drain()
        (push,) = ntfy.sent
        assert push["priority"] == 5 and push["tags"] == ["rotating_light"]
        assert push["click"] == "tel:+919812345678" and "Chest pain and sweating" in push["message"]
        assert len(await _events(harness, jid, "DESK_PHONE_ALERTED")) == 1
    finally:
        await desk_alerts.drain()
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_a_failed_alert_is_recorded_so_staff_know_to_check(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    ntfy = _desk_phone(harness, status=500)
    try:
        jid = await _journey(harness, pat_id)
        first = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/handoffs",
            json={"reason": "AGENT_CANNOT_HELP", "summary": "Billing question"},
            headers=harness.headers(role="voice_agent"),
        )
        await desk_alerts.drain()
        assert len(ntfy.sent) == 2  # tried twice
        items = (await harness.client.get("/api/jg/v1/handoffs", headers=harness.headers(role="staff"))).json()["items"]
        mine = next(i for i in items if i["handoff_id"] == first.json()["handoff_id"])
        assert mine["desk_alert"]["status"] == "FAILED"
        assert mine["callback_phone"] is None  # no number typed, and the record holds only the placeholder
        assert len(await _events(harness, jid, "DESK_PHONE_ALERT_FAILED")) == 1
    finally:
        await desk_alerts.drain()
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_staff_can_send_a_test_alert(harness):
    staff = harness.headers(role="staff")
    harness.app.dependency_overrides[get_desk_alerter] = lambda: DeskAlerter(topic="")
    off = (await harness.client.post("/api/jg/v1/desk-alerts/test", headers=staff)).json()
    assert off["enabled"] is False and off["sent"] is False

    ntfy = _desk_phone(harness)
    on = (await harness.client.post("/api/jg/v1/desk-alerts/test", headers=staff)).json()
    assert on["enabled"] is True and on["sent"] is True and ntfy.sent[0]["title"] == "Desk phone connected"
    voice = harness.headers(role="voice_agent")
    assert (await harness.client.post("/api/jg/v1/desk-alerts/test", headers=voice)).status_code == 403
