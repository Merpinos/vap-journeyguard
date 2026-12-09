"""Desk phone alerts (ntfy): what the push says, the call-back button, delivery and its failures (no network)."""

import json

import httpx
import pytest

from app.journeyguard.services import desk_alerts
from app.journeyguard.services.desk_alerts import DeskAlert, DeskAlerter, ntfy_message
from app.journeyguard.services.phone_numbers import normalize_phone, pretty_phone


def test_call_back_numbers_are_normalised():
    for raw in ("98123 45678", "+91 98123-45678", "098123 45678", "919812345678", "(981) 234-5678"):
        assert normalize_phone(raw) == "+919812345678", raw
    assert normalize_phone("+1 415 555 0123") == "+14155550123"
    for bad in ("", None, "12345", "0000000000", "5812345678", "call me", "+91+9812345678", "98123+45678", "9" * 30):
        assert normalize_phone(bad) is None, bad
    for bad in ("+91 00000 00000", "+91 58123 45678", "+91 98123 4567", "+91 98123 456789"):
        assert normalize_phone(bad) is None, bad  # +91 numbers follow the same mobile rules
    assert pretty_phone("+919812345678") == "+91 98123 45678"
    assert pretty_phone("+14155550123") == "+14155550123"


def test_handoff_alert_has_a_call_back_button_and_masks_numbers_in_the_summary():
    alert = DeskAlert(
        kind="handoff", caller_name="Priya Sharma", callback_phone="98123 45678", reason="CALLER_UPSET",
        summary="Upset about a bill. Her husband's number is 9988776655.", journey_code="JG-2041",
    )
    body = ntfy_message(alert, topic="desk-abc", dashboard_url="https://desk.example/staff")
    assert body["topic"] == "desk-abc" and body["priority"] == 4 and body["tags"] == ["telephone_receiver"]
    assert body["title"] == "Caller waiting for the desk: Priya Sharma"
    assert body["click"] == "tel:+919812345678"
    assert body["actions"][0] == {"action": "view", "label": "Call back", "url": "tel:+919812345678", "clear": True}
    assert body["actions"][1]["url"] == "https://desk.example/staff"
    assert "Caller upset · Journey JG-2041" in body["message"]
    assert "Call back: +91 98123 45678" in body["message"]
    assert "9988776655" not in body["message"]  # only the call-back number is shown, other numbers stay masked


def test_emergency_alert_is_urgent_and_says_when_there_is_no_number():
    body = ntfy_message(DeskAlert(kind="emergency", summary="Chest pain and sweating"), topic="t")
    assert body["priority"] == 5 and body["tags"] == ["rotating_light"]
    assert body["title"] == "EMERGENCY: Unidentified caller needs help now"
    assert "Chest pain and sweating" in body["message"]
    assert "No call-back number" in body["message"]
    assert "click" not in body and "actions" not in body


def test_test_alert_is_plain():
    body = ntfy_message(DeskAlert(kind="test"), topic="t", dashboard_url="https://desk.example")
    assert body["priority"] == 3 and "actions" not in body and "No call-back" not in body["message"]


class _Ntfy:
    def __init__(self, *statuses: int, fail: bool = False) -> None:
        self.statuses = list(statuses) or [200]
        self.fail = fail
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0], json={})


def _alerter(ntfy: _Ntfy, **kw) -> DeskAlerter:
    return DeskAlerter(
        topic="desk-abc", server="https://ntfy.example/", transport=httpx.MockTransport(ntfy), retry_after_s=0, **kw
    )


@pytest.mark.asyncio
async def test_send_posts_json_to_the_server_with_the_token():
    ntfy = _Ntfy(200)
    assert await _alerter(ntfy, token="tk_secret").send(DeskAlert(kind="test")) is True
    (req,) = ntfy.requests
    assert str(req.url) == "https://ntfy.example/" and req.method == "POST"
    assert req.headers["authorization"] == "Bearer tk_secret"
    assert json.loads(req.content)["topic"] == "desk-abc"


@pytest.mark.asyncio
async def test_send_retries_once_on_a_server_error_and_never_raises():
    refused, flaky, down, offline = _Ntfy(403), _Ntfy(502, 200), _Ntfy(500), _Ntfy(fail=True)
    assert await _alerter(refused).send(DeskAlert(kind="test")) is False and len(refused.requests) == 1
    assert await _alerter(flaky).send(DeskAlert(kind="test")) is True and len(flaky.requests) == 2
    assert await _alerter(down).send(DeskAlert(kind="test")) is False and len(down.requests) == 2
    assert await _alerter(offline).send(DeskAlert(kind="test")) is False and len(offline.requests) == 2


@pytest.mark.asyncio
async def test_alerts_are_off_without_a_topic_and_sent_in_the_background_with_one():
    off = DeskAlerter(topic="", transport=httpx.MockTransport(_Ntfy(200)))
    assert not off.enabled and await off.send(DeskAlert(kind="test")) is False
    off.notify_emergency(journey_id="00000000-0000-0000-0000-000000000000", journey_code=None, summary="x", callback_phone=None)
    assert not desk_alerts._IN_FLIGHT

    ntfy = _Ntfy(200)
    _alerter(ntfy).notify_handoff(
        task_id="00000000-0000-0000-0000-000000000001", journey_id="00000000-0000-0000-0000-000000000002",
        journey_code="JG-1", reason="CALLER_REQUEST", summary="Wants a person", caller_name=None,
        callback_phone="+919812345678",
    )
    await desk_alerts.drain()
    (req,) = ntfy.requests
    assert json.loads(req.content)["click"] == "tel:+919812345678"
