import asyncio
from uuid import uuid4

import pytest

from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_concurrent_bookings_for_one_slot_never_5xx(harness):
    """Several callers racing for the same slot: exactly one wins, the rest get a clean 409."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:

        async def book(key: str):
            return await harness.client.post(
                "/mock-hospital/v1/appointments",
                json={"patient_id": pat_id, "doctor_id": "DOC-200", "slot_id": slot_id},
                headers={"Idempotency-Key": key},
            )

        results = await asyncio.gather(*(book(f"race-{uuid4().hex}") for _ in range(6)))
        codes = sorted(r.status_code for r in results)
        assert codes.count(201) == 1, codes
        assert codes.count(409) == 5, codes
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_concurrent_retries_with_same_key_replay(harness):
    """A retry storm with one idempotency key books once and every other reply is a replay, not a 409."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        key = f"same-{uuid4().hex}"

        async def book():
            return await harness.client.post(
                "/mock-hospital/v1/appointments",
                json={"patient_id": pat_id, "doctor_id": "DOC-200", "slot_id": slot_id},
                headers={"Idempotency-Key": key},
            )

        results = await asyncio.gather(*(book() for _ in range(4)))
        codes = sorted(r.status_code for r in results)
        assert codes.count(201) == 1, codes
        assert set(codes) <= {200, 201}, codes
        assert len({r.json()["appointment_id"] for r in results}) == 1
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)
