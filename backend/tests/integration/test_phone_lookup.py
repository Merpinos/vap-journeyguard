import asyncio
import random

import pytest


@pytest.mark.asyncio
async def test_phone_lookup_returns_newest_record_first(harness):
    """Re-registration with the same phone: caller verification must land on the current record."""
    staff = harness.headers(role="staff")
    phone = "9" + "".join(random.choice("0123456789") for _ in range(9))
    ids = []
    for _ in range(3):
        r = await harness.client.post(
            "/api/jg/v1/patients/register",
            json={"full_name": "Lookup Tester", "phone": phone, "language": "en", "is_synthetic": True},
            headers=staff,
        )
        assert r.status_code == 201
        ids.append(r.json()["patient_id"])
        await asyncio.sleep(0.01)

    res = await harness.client.get("/api/jg/v1/patients", params={"phone": phone, "limit": 2}, headers=staff)
    assert res.status_code == 200
    items = res.json()["items"]
    assert [it["patient_id"] for it in items] == [ids[2], ids[1]]
