"""Pre-visit intake, cross-call memory, staff handoffs and the post-visit report path (workflow stages 03/05/07/08)."""

import pytest

from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


async def _journey(harness, pat_id: str) -> str:
    r = await harness.client.post(
        "/api/jg/v1/journeys",
        json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
        headers=harness.headers(role="staff"),
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["journey_id"]


@pytest.mark.asyncio
async def test_intake_merges_and_shows_on_patient_record(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jid = await _journey(harness, pat_id)
        voice = harness.headers(role="voice_agent")
        r1 = await harness.client.put(
            f"/api/jg/v1/journeys/{jid}/intake",
            json={"visit_reason": "Routine BP check, call me on 9876543210", "allergies": "penicillin"},
            headers=voice,
        )
        assert r1.status_code == 200, r1.text
        assert "current_medications" in r1.json()["still_missing"]
        r2 = await harness.client.put(
            f"/api/jg/v1/journeys/{jid}/intake", json={"current_medications": "thyroid tablets"}, headers=voice
        )
        fields = r2.json()["intake"]["fields"]
        assert fields["allergies"] == "penicillin" and fields["current_medications"] == "thyroid tablets"
        assert "9876543210" not in fields["visit_reason"]  # phone numbers are redacted from free text

        rec = await harness.client.get(f"/api/jg/v1/patients/{pat_id}/record", headers=harness.headers(role="staff"))
        assert rec.json()["intake"]["fields"]["allergies"] == "penicillin"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_call_memory_round_trip(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jid = await _journey(harness, pat_id)
        voice = harness.headers(role="voice_agent")
        saved = await harness.client.put(
            f"/api/jg/v1/journeys/{jid}/call-memory",
            json={"pending": {"intent": "booking", "department": "Cardiology", "junk": "x"}, "call_ref": "call-1"},
            headers=voice,
        )
        assert saved.json()["pending"] == {"intent": "booking", "department": "Cardiology"}
        got = (await harness.client.get(f"/api/jg/v1/journeys/{jid}/call-memory", headers=voice)).json()
        assert got["pending"]["department"] == "Cardiology" and got["call_ref"] == "call-1" and got["saved_at"]

        await harness.client.put(f"/api/jg/v1/journeys/{jid}/call-memory", json={"pending": None, "call_ref": "call-2"}, headers=voice)
        assert (await harness.client.get(f"/api/jg/v1/journeys/{jid}/call-memory", headers=voice)).json()["pending"] is None
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_handoff_is_queued_listed_and_resolved_without_blocking_the_journey(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jid = await _journey(harness, pat_id)
        voice, staff = harness.headers(role="voice_agent"), harness.headers(role="staff")
        body = {"reason": "CALLER_REQUEST", "summary": "Wants to discuss a bill", "caller_name": "Test Caller"}
        first = await harness.client.post(f"/api/jg/v1/journeys/{jid}/handoffs", json=body, headers=voice)
        assert first.status_code == 201, first.text
        again = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/handoffs", json={**body, "reason": "CALLER_UPSET"}, headers=voice
        )
        assert again.json()["handoff_id"] == first.json()["handoff_id"] and again.json()["created"] is False

        # The journey is not escalated: booking still works while the caller waits for a person.
        book = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments", json={"doctor_id": "DOC-200", "slot_id": slot_id}, headers=staff
        )
        assert book.json().get("verified") is True, book.text

        items = (await harness.client.get("/api/jg/v1/handoffs", headers=staff)).json()["items"]
        mine = next(i for i in items if i["handoff_id"] == first.json()["handoff_id"])
        assert mine["reason"] == "CALLER_UPSET" and mine["caller_name"] == "Test Caller"

        done = await harness.client.patch(
            f"/api/jg/v1/tasks/{mine['handoff_id']}", json={"action": "RESOLVE", "note": "Called back"}, headers=staff
        )
        assert done.status_code == 200 and done.json()["status"] == "DONE"
        items = (await harness.client.get("/api/jg/v1/handoffs", headers=staff)).json()["items"]
        assert all(i["handoff_id"] != mine["handoff_id"] for i in items)
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_report_status_is_checked_live_with_the_lab(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jid = await _journey(harness, pat_id)
        staff, voice = harness.headers(role="staff"), harness.headers(role="voice_agent")
        book = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments", json={"doctor_id": "DOC-200", "slot_id": slot_id}, headers=staff
        )
        assert book.json().get("verified") is True, book.text
        visit = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/visit-completed", json={"report_id": report_id, "test_name": "CBC"}, headers=staff
        )
        assert visit.json()["state"] == "REPORT_PENDING", visit.text

        pending = (await harness.client.get(f"/api/jg/v1/journeys/{jid}/reports", headers=voice)).json()
        assert pending["reports"][0]["status"] == "PENDING"

        # The lab releases the report; no webhook is sent. The next status question still sees it.
        rel = await harness.client.post("/mock-hospital/v1/admin/release-report", json={"report_id": report_id})
        assert rel.status_code == 200
        ready = (await harness.client.get(f"/api/jg/v1/journeys/{jid}/reports", headers=voice)).json()
        assert ready["reports"][0]["status"] == "READY"
        j = (await harness.client.get(f"/api/jg/v1/journeys/{jid}", headers=staff)).json()
        assert j["state"] == "REPORT_READY"  # no follow-up was requested yet

        offer = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/follow-ups", json={"report_id": report_id, "doctor_id": "DOC-200"}, headers=voice
        )
        assert offer.json()["status"] == "OFFER_ISSUED", offer.text
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)
