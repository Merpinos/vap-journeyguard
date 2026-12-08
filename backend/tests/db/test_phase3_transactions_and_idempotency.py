import asyncio
from datetime import datetime, timezone
from uuid import UUID, uuid4

import asyncpg
import pytest

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor
from app.journeyguard.gateways.hospital_gateway import Confirmed
from app.journeyguard.services.booking_service import BookCommand
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_it01_happy_path_booking(harness):
    """IT-01: happy-path booking confirms 1 request, 1 hospital appt, state APPOINTMENT_CONFIRMED, VERIFIED ckpt."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]

        res = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert res.status_code == 201
        body = res.json()
        assert body["status"] == "CONFIRMED"
        assert body["verified"] is True
        assert body["duplicate"] is False
        assert body["journey_state"] == "APPOINTMENT_CONFIRMED"
        assert body["voice"]["template_id"] == "T-CONFIRMED"

        ckpt = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}/checkpoints/latest?kind=VERIFIED",
            headers=harness.headers(role="staff"),
        )
        assert ckpt.status_code == 200
        assert ckpt.json()["verified"] is True
        assert ckpt.json()["state"] == "APPOINTMENT_CONFIRMED"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_db01_10_concurrent_identical_booking_requests(harness):
    """DB-01: 10 concurrent identical booking requests produce 1 request row, 1 hospital appt, 9 duplicates."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]
        hdrs = harness.headers(role="patient", patient_id=pat_id, identity_verified=True)

        async def _call():
            return await harness.client.post(
                f"/api/jg/v1/journeys/{jid}/appointments",
                json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
                headers=hdrs,
            )

        responses = await asyncio.gather(*[_call() for _ in range(10)])
        statuses = [r.status_code for r in responses]
        dups = [r.json()["duplicate"] for r in responses]
        assert statuses.count(201) == 1
        assert statuses.count(200) == 9
        assert dups.count(False) == 1
        assert dups.count(True) == 9

        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            req_cnt = await conn.fetchval(
                "SELECT COUNT(*) FROM journeyguard.appointment_requests WHERE journey_id = $1",
                UUID(jid),
            )
            hosp_cnt = await conn.fetchval(
                "SELECT COUNT(*) FROM mock_hospital.appointments WHERE patient_id = $1",
                pat_id,
            )
            assert req_cnt == 1
            assert hosp_cnt == 1
        finally:
            await conn.close()
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_db02_same_patient_and_slot_different_key_blocked_by_l2(harness):
    """DB-02: Same patient and slot under a different idempotency key triggers L2 partial unique index."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = UUID(jr.json()["journey_id"])
        actor = Actor(sub=pat_id, role="patient", patient_id=pat_id, identity_verified=True)
        res1 = await harness.booking_svc.request_booking(
            jid, actor, BookCommand(doctor_id="DOC-200", slot_id=slot_id, kind="INITIAL")
        )
        assert res1.duplicate is False

        # Directly exercise L2 unique index (uq_active_slot_per_patient) with a different key
        async with harness.uow_factory() as uow:
            with pytest.raises(Exception):
                async with uow.nested():
                    await uow.requests.insert_if_absent(
                        journey_id=jid,
                        patient_id=pat_id,
                        kind="INITIAL",
                        doctor_id="DOC-200",
                        slot_id=slot_id,
                        slot_start=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                        idempotency_key=f"different-key-{uuid4().hex}",
                    )
            existing = await uow.requests.active_for_slot(pat_id, slot_id)
            assert existing is not None
            assert existing.request_id == res1.request_id
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_db03_exception_inside_tx2_rolls_back_and_sweeper_completes(harness):
    """DB-03: Forced exception inside TX2 leaves request SUBMITTING; sweeper reconciles and confirms once."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = UUID(jr.json()["journey_id"])
        actor = Actor(sub=pat_id, role="patient", patient_id=pat_id, identity_verified=True)

        # Simulate TX1 + hospital commit + crash inside TX2
        orig_apply = harness.booking_svc.apply_outcome

        async def _boom(*args, **kwargs):
            raise RuntimeError("Simulated TX2 crash")

        harness.booking_svc.apply_outcome = _boom  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="Simulated TX2 crash"):
            await harness.booking_svc.request_booking(
                jid, actor, BookCommand(doctor_id="DOC-200", slot_id=slot_id, kind="INITIAL")
            )
        harness.booking_svc.apply_outcome = orig_apply  # type: ignore[method-assign]

        async with harness.uow_factory() as uow:
            open_reqs = await uow.requests.open_for_journey(jid)
            assert len(open_reqs) == 1
            assert open_reqs[0].status == "SUBMITTING"

        repaired = await harness.booking_svc.sweep_stuck_requests(older_than_s=0)
        assert repaired == 1

        async with harness.uow_factory() as uow:
            j = await uow.journeys.get(jid)
            req = await uow.requests.latest_confirmed_for_journey(jid)
            assert j is not None and j.state == "APPOINTMENT_CONFIRMED"
            assert req is not None and req.verified is True
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_db04_process_stop_after_hospital_commit_before_tx2(harness):
    """DB-04: Hospital commit succeeded while request remains SUBMITTING; sweeper confirms via lookup exactly once."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = UUID(jr.json()["journey_id"])

        async with harness.uow_factory() as uow:
            j = await uow.journeys.lock(jid)
            assert j is not None
            j.state = "APPOINTMENT_PROCESSING"
            req, _ = await uow.requests.insert_if_absent(
                journey_id=jid,
                patient_id=pat_id,
                kind="INITIAL",
                doctor_id="DOC-200",
                slot_id=slot_id,
                slot_start=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                idempotency_key=f"crash-key-{uuid4().hex}",
                status="SUBMITTING",
            )
            key = req.idempotency_key
            rid = req.request_id

        # Hospital actually committed before TX2 ran
        out = await harness.gateway.create_appointment(key, pat_id, "DOC-200", slot_id)
        assert isinstance(out, Confirmed)

        repaired = await harness.booking_svc.sweep_stuck_requests(older_than_s=0)
        assert repaired == 1

        async with harness.uow_factory() as uow:
            req_after = await uow.requests.get(rid)
            assert req_after is not None
            assert req_after.status == "CONFIRMED"
            assert req_after.hospital_appointment_id == out.appointment_id
            assert req_after.verification_source == "RECONCILIATION"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_id01_same_booking_request_20_times_sequential(harness):
    """ID-01: Same booking request sent 20 times in sequence -> 1 appointment, 19 duplicates logged."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]
        hdrs = harness.headers(role="patient", patient_id=pat_id, identity_verified=True)

        r0 = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=hdrs,
        )
        assert r0.status_code == 201
        assert r0.json()["duplicate"] is False

        for _ in range(19):
            rn = await harness.client.post(
                f"/api/jg/v1/journeys/{jid}/appointments",
                json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
                headers=hdrs,
            )
            assert rn.status_code == 200
            assert rn.json()["duplicate"] is True
            assert rn.json()["voice"]["template_id"] == "T-ALREADY-BOOKED"

        evs = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}/events?type=DUPLICATE_REQUEST_BLOCKED",
            headers=harness.headers(role="staff"),
        )
        assert len(evs.json()["items"]) == 19
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_id03_cancel_then_rebook_same_slot_increments_epoch(harness):
    """ID-03: Cancelling a confirmed request and rebooking the same slot produces a new epoch key and succeeds."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]
        hdrs = harness.headers(role="patient", patient_id=pat_id, identity_verified=True)

        r1 = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=hdrs,
        )
        assert r1.status_code == 201
        rid1 = r1.json()["request_id"]
        appt1 = r1.json()["appointment"]["reference"]

        c1 = await harness.client.post(
            f"/api/jg/v1/appointment-requests/{rid1}/cancel",
            headers=hdrs,
        )
        assert c1.status_code == 200
        assert c1.json()["status"] == "CANCELLED"

        # Rebook the same slot -> new epoch -> new key -> new hospital appointment
        r2 = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=hdrs,
        )
        assert r2.status_code == 201
        assert r2.json()["duplicate"] is False
        assert r2.json()["request_id"] != rid1
        assert r2.json()["appointment"]["reference"] != appt1
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)
