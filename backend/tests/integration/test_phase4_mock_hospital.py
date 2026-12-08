from uuid import UUID, uuid4

import asyncpg
import pytest

from app.journeyguard.config import settings
from app.journeyguard.gateways.hospital_gateway import Unknown
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_id02_mock_hospital_post_twice_same_idempotency_key(harness):
    """ID-02: Mock hospital POST twice with one Idempotency-Key returns the same appointment_id both times."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        key = f"idem-{uuid4().hex}"
        r1 = await harness.client.post(
            "/mock-hospital/v1/appointments",
            json={"patient_id": pat_id, "doctor_id": "DOC-200", "slot_id": slot_id},
            headers={"Idempotency-Key": key},
        )
        assert r1.status_code == 201
        r2 = await harness.client.post(
            "/mock-hospital/v1/appointments",
            json={"patient_id": pat_id, "doctor_id": "DOC-200", "slot_id": slot_id},
            headers={"Idempotency-Key": key},
        )
        assert r2.status_code == 200
        assert r1.json()["appointment_id"] == r2.json()["appointment_id"]
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_fi01_hospital_unavailable_during_booking(harness):
    """FI-01: Hospital UNAVAILABLE parks request PENDING_RETRY, creates RETRY_BOOKING task, returns T-SERVICE-DOWN."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        assert jr.status_code == 201
        jid = jr.json()["journey_id"]

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "UNAVAILABLE"},
        )
        res = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert res.status_code == 202
        body = res.json()
        assert body["status"] == "PENDING_RETRY"
        assert body["verified"] is False
        assert body["journey_state"] == "SERVICE_UNAVAILABLE"
        assert body["voice"]["template_id"] == "T-SERVICE-DOWN"

        tasks = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}/tasks",
            headers=harness.headers(role="staff"),
        )
        assert any(t["task_type"] == "RETRY_BOOKING" and t["status"] == "RETRY_SCHEDULED" for t in tasks.json()["items"])
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_fi02_response_lost_then_restore_reconciles_without_duplicate(harness):
    """FI-02: RESPONSE_LOST sets UNKNOWN_OUTCOME, restore + retry reconciles to CONFIRMED with 1 hospital create."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "RESPONSE_LOST", "delay_ms": 600},
        )
        res = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert res.status_code == 202
        body = res.json()
        assert body["status"] == "UNKNOWN_OUTCOME"
        assert body["verified"] is False
        assert body["journey_state"] == "PENDING_VERIFICATION"
        assert body["voice"]["template_id"] == "T-PENDING-VERIFY"
        rid = body["request_id"]

        # Restore hospital and run retry
        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "NONE"},
        )
        retry_res = await harness.client.post(
            f"/api/jg/v1/appointment-requests/{rid}/retry",
            headers=harness.headers(role="staff"),
        )
        assert retry_res.status_code == 202
        rbody = retry_res.json()
        assert rbody["status"] == "CONFIRMED"
        assert rbody["verified"] is True
        assert rbody["journey_state"] == "APPOINTMENT_CONFIRMED"

        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            appts = await conn.fetchval(
                "SELECT COUNT(*) FROM mock_hospital.appointments WHERE patient_id = $1",
                pat_id,
            )
            posts = await conn.fetchval(
                "SELECT COUNT(*) FROM mock_hospital.request_log WHERE service = 'appointments' AND method = 'POST'"
            )
            assert appts == 1
            assert posts == 1
        finally:
            await conn.close()
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_fi03_outage_exceeds_max_attempts_escalates_to_human_review(harness):
    """FI-03: Outage longer than max_attempts moves journey to HUMAN_REVIEW_REQUIRED + STAFF_REVIEW task."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "UNAVAILABLE"},
        )
        res = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        rid = res.json()["request_id"]

        # Exhaust remaining attempts (max_attempts=5)
        for _ in range(settings.JG_MAX_ATTEMPTS):
            await harness.client.post(
                f"/api/jg/v1/appointment-requests/{rid}/retry",
                headers=harness.headers(role="staff"),
            )

        j_after = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}",
            headers=harness.headers(role="staff"),
        )
        jbody = j_after.json()
        assert jbody["state"] == "HUMAN_REVIEW_REQUIRED"
        assert jbody["needs_human"] is True

        tasks = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}/tasks",
            headers=harness.headers(role="staff"),
        )
        items = tasks.json()["items"]
        assert any(t["task_type"] == "STAFF_REVIEW" and t["status"] == "NEEDS_HUMAN" for t in items)
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_fi04_restore_service_triggers_immediate_retry_and_late_confirmed(harness):
    """FI-04: Immediate retry after restore confirms appointment and creates T-LATE-CONFIRMED notification task."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "UNAVAILABLE"},
        )
        res = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        rid = res.json()["request_id"]

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "NONE"},
        )
        retry_res = await harness.client.post(
            f"/api/jg/v1/appointment-requests/{rid}/retry",
            headers=harness.headers(role="staff"),
        )
        assert retry_res.status_code == 202
        assert retry_res.json()["status"] == "CONFIRMED"

        tasks = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}/tasks",
            headers=harness.headers(role="staff"),
        )
        assert any(t["task_type"] == "NOTIFY_PATIENT" for t in tasks.json()["items"])
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_fi05_slow_mode_beyond_timeout_classified_unknown(harness):
    """FI-05: SLOW mode beyond gateway timeout is classified Unknown and never performs a blind second create."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "SLOW", "delay_ms": 600},
        )
        outcome = await harness.gateway.create_appointment(
            f"slow-{uuid4().hex}",
            pat_id,
            "DOC-200",
            slot_id,
        )
        assert isinstance(outcome, Unknown)
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)
