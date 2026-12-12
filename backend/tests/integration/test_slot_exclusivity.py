"""No two patients can hold the same appointment, however many call at once.

Several callers asking for the same doctor at the same time: exactly one is booked, everyone else is told the
slot is taken and offered the nearest free times, and nothing is ever double-booked at the hospital. A slot
whose booking is still pending is not handed to anyone else, a retried booking that loses its slot goes to
staff, a doctor cannot have two slots at one time, and Simulation Lab records stay out of staff views.
"""
import asyncio
from datetime import timedelta, timezone
from uuid import UUID, uuid4

import asyncpg
import pytest

from app.journeyguard.config import settings
from app.journeyguard.simulation.lab_records import lab_slot_start
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, insert_lab_slot

INFLIGHT = ("SUBMITTING", "PENDING_RETRY", "UNKNOWN_OUTCOME")
IST = timezone(timedelta(hours=5, minutes=30))


async def _admin() -> asyncpg.Connection:
    return await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))


async def _patients_and_slot(n: int, doctor_id: str = "DOC-200") -> tuple[list[str], str]:
    suffix = uuid4().hex[:8].upper()
    pats = [f"PAT-T-{suffix}{i}" for i in range(n)]
    slot_id = f"SLOT-T-{suffix}"
    conn = await _admin()
    try:
        for i, pat in enumerate(pats):
            await conn.execute(
                "INSERT INTO public.patients (patient_id, full_name, phone, language) VALUES ($1, $2, '0000000000', 'en')",
                pat,
                f"Race Patient {suffix}{i}",
            )
        await insert_lab_slot(conn, slot_id, doctor_id)
    finally:
        await conn.close()
    return pats, slot_id


async def _cleanup(pats: list[str], slot_id: str) -> None:
    for pat in pats:
        await cleanup_isolated_patient(pat, "SLOT-T-NONE", "LAB-T-NONE")
    conn = await _admin()
    try:
        await conn.execute("DELETE FROM mock_hospital.appointments WHERE slot_id = $1", slot_id)
        await conn.execute("DELETE FROM mock_hospital.slots WHERE slot_id = $1", slot_id)
    finally:
        await conn.close()


async def _journey(harness, pat: str) -> str:
    r = await harness.client.post(
        "/api/jg/v1/journeys",
        json={"patient_id": pat, "language": "en", "is_synthetic": True},
        headers=harness.headers(role="staff"),
    )
    assert r.status_code == 201, r.text
    return r.json()["journey_id"]


async def _book(harness, jid: str, pat: str, slot_id: str, doctor_id: str = "DOC-200"):
    return await harness.client.post(
        f"/api/jg/v1/journeys/{jid}/appointments",
        json={"doctor_id": doctor_id, "slot_id": slot_id, "kind": "INITIAL"},
        headers=harness.headers(role="patient", patient_id=pat, identity_verified=True),
    )


async def _hospital_fault(harness, mode: str) -> None:
    r = await harness.client.post("/mock-hospital/v1/admin/faults", json={"service": "appointments", "mode": mode})
    assert r.status_code < 300, r.text


def _assert_good_alternatives(alts: list[dict], refused_slot: str) -> None:
    assert isinstance(alts, list)
    for a in alts:
        assert a["slot_id"] != refused_slot
        assert not a["slot_id"].startswith("SLOT-SIM-")
        assert a["date"] and a["time"].endswith("IST")


@pytest.mark.asyncio
async def test_callers_racing_for_one_slot_get_exactly_one_booking(harness):
    pats, slot_id = await _patients_and_slot(6)
    try:
        jids = [await _journey(harness, p) for p in pats]
        results = await asyncio.gather(*(_book(harness, j, p, slot_id) for j, p in zip(jids, pats)))

        winners = [r for r in results if r.status_code == 201]
        assert len(winners) == 1, [(r.status_code, r.text[:120]) for r in results]
        assert winners[0].json()["verified"] is True
        for r in results:
            if r is winners[0]:
                continue
            body = r.json()
            if r.status_code == 409:  # refused by JourneyGuard: the winner's booking was still in flight
                assert body["error"]["code"] == "SLOT_TAKEN"
                _assert_good_alternatives(body["error"]["details"]["alternatives"], slot_id)
            else:  # reached the hospital second
                assert r.status_code == 202, r.text
                assert body["status"] == "REJECTED" and body["verified"] is False
                assert body["reason"] == "SLOT_TAKEN"
                assert body["voice"]["template_id"] == "T-SLOT-TAKEN"
                assert body["appointment"] is None
                _assert_good_alternatives(body["alternatives"], slot_id)

        conn = await _admin()
        try:
            hospital = await conn.fetchval(
                "SELECT count(*) FROM mock_hospital.appointments WHERE slot_id = $1 AND status = 'CONFIRMED'", slot_id
            )
            confirmed = await conn.fetchval(
                "SELECT count(*) FROM journeyguard.appointment_requests WHERE slot_id = $1 AND status = 'CONFIRMED'",
                slot_id,
            )
            pending = await conn.fetchval(
                "SELECT count(*) FROM journeyguard.appointment_requests WHERE slot_id = $1 AND status = ANY($2::text[])",
                slot_id,
                list(INFLIGHT),
            )
        finally:
            await conn.close()
        assert (hospital, confirmed, pending) == (1, 1, 0)
    finally:
        await _cleanup(pats, slot_id)


@pytest.mark.asyncio
async def test_a_slot_already_booked_is_refused_by_the_hospital_with_alternatives(harness):
    """Second line of defence: once a booking is confirmed it no longer blocks in JourneyGuard (the hospital is
    the authority), so a later caller reaches the hospital, which refuses; they hear the truth and new times."""
    pats, slot_id = await _patients_and_slot(2)
    try:
        ja, jb = await _journey(harness, pats[0]), await _journey(harness, pats[1])
        first = await _book(harness, ja, pats[0], slot_id)
        assert first.status_code == 201 and first.json()["verified"] is True, first.text

        second = await _book(harness, jb, pats[1], slot_id)
        body = second.json()
        assert second.status_code == 202, second.text
        assert (body["status"], body["reason"], body["verified"]) == ("REJECTED", "SLOT_TAKEN", False)
        assert body["voice"]["template_id"] == "T-SLOT-TAKEN"
        assert "keep trying" not in str(body)
        _assert_good_alternatives(body["alternatives"], slot_id)
        assert body["alternatives"], "the hospital has other open DOC-200 slots to offer"
        assert body["alternatives"][0]["doctor_id"] == "DOC-200"
    finally:
        await _cleanup(pats, slot_id)


@pytest.mark.asyncio
async def test_slot_is_held_while_another_patients_booking_is_pending(harness):
    """Hospital down: the first caller's request is parked for retry and keeps the slot; a second caller is told
    at once that it is taken instead of both being promised the same time."""
    pats, slot_id = await _patients_and_slot(2)
    try:
        ja, jb = await _journey(harness, pats[0]), await _journey(harness, pats[1])
        await _hospital_fault(harness, "UNAVAILABLE")
        first = await _book(harness, ja, pats[0], slot_id)
        assert first.status_code == 202 and first.json()["status"] == "PENDING_RETRY", first.text
        assert first.json()["voice"]["template_id"] == "T-SERVICE-DOWN"

        second = await _book(harness, jb, pats[1], slot_id)
        assert second.status_code == 409, second.text
        assert second.json()["error"]["code"] == "SLOT_TAKEN"

        staff = harness.headers(role="staff")
        listed = (await harness.client.get("/api/jg/v1/slots", params={"doctor_id": "DOC-200"}, headers=staff)).json()
        assert next(s for s in listed["slots"] if s["slot_id"] == slot_id)["status"] == "HELD"
        open_only = (
            await harness.client.get(
                "/api/jg/v1/slots", params={"doctor_id": "DOC-200", "only_open": True}, headers=staff
            )
        ).json()
        assert slot_id not in {s["slot_id"] for s in open_only["slots"]}
    finally:
        await _hospital_fault(harness, "NONE")
        await _cleanup(pats, slot_id)


@pytest.mark.asyncio
async def test_a_retried_booking_that_loses_its_slot_goes_to_staff(harness):
    """The caller was told "we will keep trying"; the desk then gave the slot to a walk-in. The retry must not
    end silently: the request is refused and the journey goes to staff to call the patient back."""
    pats, slot_id = await _patients_and_slot(2)
    try:
        jid = await _journey(harness, pats[0])
        await _hospital_fault(harness, "UNAVAILABLE")
        parked = await _book(harness, jid, pats[0], slot_id)
        assert parked.json()["status"] == "PENDING_RETRY", parked.text
        request_id = parked.json()["request_id"]
        await _hospital_fault(harness, "NONE")

        walk_in = await harness.client.post(
            "/mock-hospital/v1/appointments",
            json={"patient_id": pats[1], "doctor_id": "DOC-200", "slot_id": slot_id},
            headers={"Idempotency-Key": f"desk-{uuid4().hex}"},
        )
        assert walk_in.status_code == 201, walk_in.text

        staff = harness.headers(role="staff")
        tasks = (await harness.client.get(f"/api/jg/v1/journeys/{jid}/tasks", headers=staff)).json()["items"]
        retry = next(t for t in tasks if t["task_type"] == "RETRY_BOOKING")
        await harness.booking_svc.run_task(UUID(retry["task_id"]))

        conn = await _admin()
        try:
            req = await conn.fetchrow(
                "SELECT status, last_error_code FROM journeyguard.appointment_requests WHERE request_id = $1",
                UUID(request_id),
            )
            journey = await conn.fetchrow(
                "SELECT state, needs_human FROM journeyguard.patient_journeys WHERE journey_id = $1", UUID(jid)
            )
        finally:
            await conn.close()
        assert (req["status"], req["last_error_code"]) == ("REJECTED", "SLOT_TAKEN")
        assert journey["state"] == "HUMAN_REVIEW_REQUIRED" and journey["needs_human"] is True
        tasks = (await harness.client.get(f"/api/jg/v1/journeys/{jid}/tasks", headers=staff)).json()["items"]
        assert any(t["task_type"] == "STAFF_REVIEW" and t["status"] == "NEEDS_HUMAN" for t in tasks), tasks
    finally:
        await _cleanup(pats, slot_id)


@pytest.mark.asyncio
async def test_a_doctor_cannot_have_two_slots_at_the_same_time():
    suffix = uuid4().hex[:8].upper()
    at = lab_slot_start()
    conn = await _admin()
    try:
        await conn.execute(
            "INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at) VALUES ($1, 'DOC-200', $2)",
            f"SLOT-T-{suffix}A",
            at,
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at) VALUES ($1, 'DOC-200', $2)",
                f"SLOT-T-{suffix}B",
                at,
            )
        # Another doctor at the same time is fine.
        await conn.execute(
            "INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at) VALUES ($1, 'DOC-201', $2)",
            f"SLOT-T-{suffix}C",
            at,
        )
    finally:
        await conn.execute("DELETE FROM mock_hospital.slots WHERE slot_id LIKE $1", f"SLOT-T-{suffix}%")
        await conn.close()


@pytest.mark.asyncio
async def test_a_slot_cannot_be_booked_under_another_doctor(harness):
    pats, slot_id = await _patients_and_slot(1, doctor_id="DOC-200")
    try:
        direct = await harness.client.post(
            "/mock-hospital/v1/appointments",
            json={"patient_id": pats[0], "doctor_id": "DOC-201", "slot_id": slot_id},
            headers={"Idempotency-Key": f"mismatch-{uuid4().hex}"},
        )
        assert direct.status_code == 422 and direct.json()["code"] == "SLOT_DOCTOR_MISMATCH"

        jid = await _journey(harness, pats[0])
        r = await _book(harness, jid, pats[0], slot_id, doctor_id="DOC-201")
        body = r.json()
        assert r.status_code == 202, r.text
        assert (body["status"], body["reason"], body["verified"]) == ("REJECTED", "SLOT_DOCTOR_MISMATCH", False)
        assert body["voice"]["template_id"] == "T-SLOT-UNAVAILABLE"

        conn = await _admin()
        try:
            booked = await conn.fetchval("SELECT count(*) FROM mock_hospital.appointments WHERE slot_id = $1", slot_id)
        finally:
            await conn.close()
        assert booked == 0
    finally:
        await _cleanup(pats, slot_id)


@pytest.mark.asyncio
async def test_simulation_lab_records_stay_out_of_staff_views(harness):
    run = await harness.client.post(
        "/api/jg/v1/simulation/auto-run",
        json={"scenario_code": "DUPLICATE_REQUEST"},
        headers=harness.headers(role="judge"),
    )
    assert run.status_code == 201, run.text
    conn = await _admin()
    try:
        row = await conn.fetchrow(
            """
            SELECT j.patient_id, ar.slot_id, ar.slot_start, s.starts_at AS hospital_start
            FROM journeyguard.patient_journeys j
            JOIN journeyguard.appointment_requests ar ON ar.journey_id = j.journey_id AND ar.status = 'CONFIRMED'
            JOIN mock_hospital.slots s ON s.slot_id = ar.slot_id
            WHERE j.journey_code = $1
            """,
            run.json()["journey_code"],
        )
    finally:
        await conn.close()
    assert row is not None and row["patient_id"].startswith("PAT-SIM-")
    pat_id, slot_id = row["patient_id"], row["slot_id"]
    try:
        # The lab slot never takes a real OPD time, and the booking carries the hospital's time.
        assert row["hospital_start"].year >= 2099
        assert row["slot_start"] == row["hospital_start"]

        staff = harness.headers(role="staff")
        day = row["slot_start"].astimezone(IST).date()
        queue = (await harness.client.get("/api/jg/v1/console/queue", params={"day": day.isoformat()}, headers=staff)).json()
        assert all(not i["patient_id"].startswith("PAT-SIM-") for q in queue["queues"] for i in q["items"])
        directory = (await harness.client.get("/api/jg/v1/console/patients", params={"q": pat_id}, headers=staff)).json()
        assert directory["items"] == []
        slots = (await harness.client.get("/api/jg/v1/slots", headers=staff)).json()["slots"]
        assert all(not s["slot_id"].startswith("SLOT-SIM-") for s in slots)
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, "LAB-SIM-" + slot_id.removeprefix("SLOT-SIM-"))
