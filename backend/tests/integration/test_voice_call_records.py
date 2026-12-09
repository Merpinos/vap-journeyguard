"""Calls are saved to Postgres after every turn: the staff Live Calls panel and a call in progress survive an
API restart, and the caller's spoken phone number is never stored."""

import asyncpg
import pytest

from app.journeyguard.config import settings
from app.journeyguard.routes.voice import _ORCHESTRATOR
from app.voice_agent.live_calls import live_calls
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, seed_isolated_patient_and_slot


async def _turn(harness, sid: str, utterance: str, **extra):
    r = await harness.client.post(
        "/api/jg/v1/voice/turn",
        json={"utterance": utterance, "session_id": sid, "synthesize_audio": False, **extra},
        headers=harness.headers(role="staff"),
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_call_is_saved_and_carries_on_after_restart(harness, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "SMALLEST_API_KEY", "")
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    staff = harness.headers(role="staff")
    sid = f"persist-{pat_id}"
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys", json={"patient_id": pat_id, "language": "en", "is_synthetic": True}, headers=staff
        )
        jid = jr.json()["journey_id"]
        first = await _turn(
            harness, sid, "Do I need fasting before my lipid profile? My number is 98765 43210.",
            patient_id=pat_id, journey_id=jid,
        )
        assert first["identity_verified"] is True

        listed = (await harness.client.get("/api/jg/v1/voice/calls", headers=staff)).json()["items"]
        card = next(c for c in listed if c["session_id"] == sid)
        assert card["turn_count"] == 1 and card["journey_id"] == jid

        # The API restarts: this process forgets the call.
        _ORCHESTRATOR._sessions.pop(sid, None)
        live_calls._calls.pop(sid, None)

        # Same call, next turn, without the console re-identifying the caller.
        second = await _turn(harness, sid, "What are your OPD timings?")
        assert second["identity_verified"] is True
        assert second["patient_id"] == pat_id

        one = (await harness.client.get(f"/api/jg/v1/voice/calls/{sid}", headers=staff)).json()
        assert one["call"]["turn_count"] == 2
        assert "state" not in one  # conversation state is for the receptionist only

        saved = (
            await harness.client.get(f"/api/jg/v1/voice/calls/{sid}", headers=harness.headers(role="voice_agent"))
        ).json()["state"]
        assert saved["patient_id"] == pat_id
        assert "spoken_phone" not in saved
        assert "98765" not in str(saved) and "98765" not in str(one)
    finally:
        _ORCHESTRATOR._sessions.pop(sid, None)
        live_calls._calls.pop(sid, None)
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_unknown_call_is_404_and_needs_staff_or_agent(harness):
    r = await harness.client.get("/api/jg/v1/voice/calls/no-such-call", headers=harness.headers(role="staff"))
    assert r.status_code == 404
    r = await harness.client.get("/api/jg/v1/voice/calls/no-such-call", headers=harness.headers(role="patient"))
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_a_hung_up_call_stays_ended_after_a_reload_or_restart(harness, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "SMALLEST_API_KEY", "")
    staff = harness.headers(role="staff")
    sid = "hangup-saved-1"
    try:
        live_calls.line_opened(sid)
        await _turn(harness, sid, "What are your OPD timings?")
        await _ORCHESTRATOR.end_call(
            api_client=harness.client, token=harness.token(role="voice_agent"), session_id=sid
        )

        # The API restarts: this process forgets the call, and the panel reads it back from Postgres.
        live_calls._calls.pop(sid, None)
        listed = (await harness.client.get("/api/jg/v1/voice/calls", headers=staff)).json()["items"]
        card = next(c for c in listed if c["session_id"] == sid)
        assert card["status"] == "ENDED" and card["ended_at"]
    finally:
        _ORCHESTRATOR._sessions.pop(sid, None)
        live_calls._calls.pop(sid, None)
        live_calls.line_closed(sid)
        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))  # the app may not delete calls
        try:
            await conn.execute("DELETE FROM journeyguard.voice_calls WHERE session_key = $1", sid)
        finally:
            await conn.close()
