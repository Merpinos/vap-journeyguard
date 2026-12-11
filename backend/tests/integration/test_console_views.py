"""Front-desk console views: the patient directory, appointment book, OPD queue, escalation centre and call
analytics are staff-only, mask phone numbers, and count only what the hospital has verified as booked."""
import pytest

from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_console_views_are_for_staff_only(harness):
    patient = harness.headers(role="patient")
    for path in ("patients", "appointments", "queue", "escalations", "analytics"):
        r = await harness.client.get(f"/api/jg/v1/console/{path}", headers=patient)
        assert r.status_code == 403, (path, r.status_code)


@pytest.mark.asyncio
async def test_directory_finds_a_patient_and_masks_their_number(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    staff = harness.headers(role="staff")
    try:
        await harness.client.post(
            "/api/jg/v1/journeys", json={"patient_id": pat_id, "language": "en", "is_synthetic": True}, headers=staff
        )
        r = await harness.client.get("/api/jg/v1/console/patients", params={"q": pat_id}, headers=staff)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert [i["patient_id"] for i in items] == [pat_id]
        masked = items[0]["phone_masked"]
        assert masked is None or ("•" in masked and masked.startswith("+91"))
        assert "phone" not in items[0]
        calls = await harness.client.get(f"/api/jg/v1/console/patients/{pat_id}/calls", headers=staff)
        assert calls.status_code == 200 and calls.json() == {"items": []}
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_book_queue_escalations_and_analytics_have_their_shape(harness):
    staff = harness.headers(role="staff")
    book = (await harness.client.get("/api/jg/v1/console/appointments", params={"days": 7}, headers=staff)).json()
    assert {"doctors", "slots", "appointments", "hospital_reachable"} <= set(book)
    assert all(a["status"] in ("CONFIRMED", "PENDING", "CANCELLED") for a in book["appointments"])
    queue = (await harness.client.get("/api/jg/v1/console/queue", headers=staff)).json()
    assert all(i["stage"] in ("SEEN", "IN_CONSULTATION", "DUE", "WAITING") for q in queue["queues"] for i in q["items"])
    assert all(i["status"] == "CONFIRMED" for q in queue["queues"] for i in q["items"])
    esc = (await harness.client.get("/api/jg/v1/console/escalations", params={"status": "all", "limit": 5}, headers=staff)).json()
    assert len(esc["items"]) <= 5 and isinstance(esc["counts"], dict)
    for rng in ("today", "7d", "30d"):
        a = (await harness.client.get("/api/jg/v1/console/analytics", params={"range": rng}, headers=staff)).json()
        assert a["range"] == rng and len(a["hourly"]) == 24
        assert sum(a["outcomes"].values()) == a["total_calls"]
        assert len(a["series"]) == {"today": 24, "7d": 7, "30d": 30}[rng]
