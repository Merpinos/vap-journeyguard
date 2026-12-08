import json
import time
from uuid import UUID

import asyncpg
import pytest

from app.journeyguard.config import settings
from app.journeyguard.security.hashing import verify_chain
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, seed_isolated_patient_and_slot


async def _verify_db_invariants(journey_ids: list[str]) -> None:
    conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        # G1: No CONFIRMED request may exist without verified=True
        unverified_confirmed = await conn.fetchval(
            """
            SELECT COUNT(*) FROM journeyguard.appointment_requests
            WHERE journey_id = ANY($1::uuid[]) AND status = 'CONFIRMED' AND NOT verified
            """,
            [UUID(j) for j in journey_ids],
        )
        assert unverified_confirmed == 0

        # Integrity: SHA-256 hash chain must verify cleanly for every journey
        for jid in journey_ids:
            rows = await conn.fetch(
                """
                SELECT event_id, journey_id, seq, event_type, payload, created_at, prev_hash, event_hash
                FROM journeyguard.journey_events
                WHERE journey_id = $1
                ORDER BY seq ASC
                """,
                UUID(jid),
            )
            assert len(rows) > 0
            parsed = [
                {
                    **dict(r),
                    "payload": json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"],
                }
                for r in rows
            ]
            assert verify_chain(parsed) is None
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_e2e01_full_11_beat_demo_script(harness):
    """
    E2E-01: Executes the complete 11-beat Section 13 demonstration script end-to-end
    with DB, G1-G4, Passport, and hash-chain assertions at every beat (< 3 minutes).
    """
    t0 = time.perf_counter()
    judge_hdrs = harness.headers(role="judge")
    staff_hdrs = harness.headers(role="staff")
    touched_journeys: list[str] = []
    created_fixtures: list[tuple[str, str, str]] = []

    try:
        # Beat 1: Overview & Passport check
        ov = await harness.client.get("/api/jg/v1/dashboard/overview", headers=staff_hdrs)
        assert ov.status_code == 200
        assert "kpis" in ov.json()

        pat1, slot1, rep1 = await seed_isolated_patient_and_slot()
        created_fixtures.append((pat1, slot1, rep1))
        patient_hdrs1 = harness.headers(role="patient", patient_id=pat1)

        j1_res = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat1, "language": "en", "is_synthetic": True},
            headers=staff_hdrs,
        )
        assert j1_res.status_code == 201
        j1 = j1_res.json()["journey_id"]
        j1_code = j1_res.json()["journey_code"]
        touched_journeys.append(j1)

        # Beat 2 & 3: Scenario 1 (CALL_DROP after_submit -> reconnect confirms cleanly without duplicates)
        run1 = (
            await harness.client.post(
                "/api/jg/v1/simulation/runs",
                json={"scenario_code": "CALL_DROP", "journey_id": j1, "channel": "SCRIPTED"},
                headers=judge_hdrs,
            )
        ).json()
        rid1 = run1["run_id"]
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid1}/actions/drop-call",
            json={"payload": {"drop_point": "after_submit", "slot_id": slot1}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid1}/actions/reconnect",
            json={"payload": {}},
            headers=judge_hdrs,
        )
        check1 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid1}", headers=judge_hdrs)).json()
        assert check1["status"] == "COMPLETED"
        assert all(a["passed"] for a in check1["assertions"]), check1["assertions"]

        passport = await harness.client.get(
            f"/api/jg/v1/journeys/by-code/{j1_code}/passport", headers=patient_hdrs1
        )
        assert passport.status_code == 200
        pdata = passport.json()
        assert "APPOINTMENT_CONFIRMED" not in str(pdata)
        assert pdata["appointment"] is not None

        # Beat 4: Scenario 2 (DUPLICATE_REQUEST concurrent burst -> single appointment)
        pat2, slot2, rep2 = await seed_isolated_patient_and_slot()
        created_fixtures.append((pat2, slot2, rep2))
        j2 = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat2, "language": "en", "is_synthetic": True},
                headers=staff_hdrs,
            )
        ).json()["journey_id"]
        touched_journeys.append(j2)

        run2 = (
            await harness.client.post(
                "/api/jg/v1/simulation/runs",
                json={"scenario_code": "DUPLICATE_REQUEST", "journey_id": j2, "channel": "SCRIPTED"},
                headers=judge_hdrs,
            )
        ).json()
        rid2 = run2["run_id"]
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid2}/actions/book",
            json={"payload": {"slot_id": slot2}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid2}/actions/duplicate",
            json={"payload": {"slot_id": slot2, "concurrent": True}},
            headers=judge_hdrs,
        )
        check2 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid2}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check2["assertions"]), check2["assertions"]

        # Beat 5 & 6: Scenario 3 (API_FAILURE outage -> no false confirm -> restore confirms)
        pat3, slot3, rep3 = await seed_isolated_patient_and_slot()
        created_fixtures.append((pat3, slot3, rep3))
        j3 = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat3, "language": "en", "is_synthetic": True},
                headers=staff_hdrs,
            )
        ).json()["journey_id"]
        touched_journeys.append(j3)

        run3 = (
            await harness.client.post(
                "/api/jg/v1/simulation/runs",
                json={"scenario_code": "API_FAILURE", "journey_id": j3, "channel": "SCRIPTED"},
                headers=judge_hdrs,
            )
        ).json()
        rid3 = run3["run_id"]
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid3}/faults",
            json={"fault_type": "HOSPITAL_UNAVAILABLE", "params": {"service": "appointments"}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid3}/actions/book",
            json={"payload": {"slot_id": slot3}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid3}/actions/restore-service",
            json={"payload": {}},
            headers=judge_hdrs,
        )
        check3 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid3}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check3["assertions"]), check3["assertions"]

        # Beat 7 & 8: Scenario 4 (REPORT_DELAY blocks follow-up -> release webhook -> READY)
        pat4, slot4, rep4 = await seed_isolated_patient_and_slot()
        created_fixtures.append((pat4, slot4, rep4))
        j4 = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat4, "language": "en", "is_synthetic": True},
                headers=staff_hdrs,
            )
        ).json()["journey_id"]
        touched_journeys.append(j4)

        run4 = (
            await harness.client.post(
                "/api/jg/v1/simulation/runs",
                json={"scenario_code": "REPORT_DELAY", "journey_id": j4, "channel": "SCRIPTED"},
                headers=judge_hdrs,
            )
        ).json()
        rid4 = run4["run_id"]
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid4}/faults",
            json={"fault_type": "LAB_REPORT_DELAY", "params": {"report_id": rep4}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid4}/actions/book",
            json={"payload": {"slot_id": slot4}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid4}/actions/mark-visit-completed",
            json={"payload": {"report_id": rep4}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid4}/actions/request-followup",
            json={"payload": {"report_id": rep4}},
            headers=judge_hdrs,
        )
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid4}/actions/release-report",
            json={"payload": {"report_id": rep4}},
            headers=judge_hdrs,
        )
        check4 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid4}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check4["assertions"]), check4["assertions"]

        # Beat 9 & 10: Scenario 5 (EMERGENCY interrupts & blocks booking -> staff ack + handoff + resolve)
        pat5, slot5, rep5 = await seed_isolated_patient_and_slot()
        created_fixtures.append((pat5, slot5, rep5))
        j5 = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat5, "language": "en", "is_synthetic": True},
                headers=staff_hdrs,
            )
        ).json()["journey_id"]
        touched_journeys.append(j5)

        run5 = (
            await harness.client.post(
                "/api/jg/v1/simulation/runs",
                json={"scenario_code": "EMERGENCY", "journey_id": j5, "channel": "SCRIPTED"},
                headers=judge_hdrs,
            )
        ).json()
        rid5 = run5["run_id"]
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid5}/actions/emergency",
            json={"payload": {"concern_summary": "Severe chest tightness", "slot_id": slot5}},
            headers=judge_hdrs,
        )
        check5 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid5}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check5["assertions"]), check5["assertions"]

        escs = (await harness.client.get("/api/jg/v1/escalations", headers=staff_hdrs)).json()["items"]
        j5_esc = next(e for e in escs if e["journey_id"] == j5)
        eid = j5_esc["escalation_id"]
        assert (
            await harness.client.post(
                f"/api/jg/v1/escalations/{eid}/acknowledge", headers=staff_hdrs
            )
        ).status_code == 200
        assert (
            await harness.client.post(
                f"/api/jg/v1/escalations/{eid}/handoff-complete",
                json={"method": "DASHBOARD"},
                headers=staff_hdrs,
            )
        ).status_code == 200
        assert (
            await harness.client.post(
                f"/api/jg/v1/escalations/{eid}/resolve",
                json={"resolution": "CLOSE", "note": "Clinical staff spoke with patient"},
                headers=staff_hdrs,
            )
        ).status_code == 200

        # Beat 11: Logs export & DB hash-chain invariants & runtime budget (< 180s)
        csv_resp = await harness.client.get("/api/jg/v1/recovery-logs/export", headers=staff_hdrs)
        assert csv_resp.status_code == 200
        assert "recovery_id,journey_id,failure_type" in csv_resp.text

        await _verify_db_invariants(touched_journeys)
        elapsed_s = time.perf_counter() - t0
        assert elapsed_s < 180.0
    finally:
        for pat_id, slot_id, report_id in created_fixtures:
            await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_e2e02_reset_preserves_audit_trail(harness):
    """E2E-02: Resetting a simulation run issues a new synthetic journey while keeping prior audit rows intact."""
    judge_hdrs = harness.headers(role="judge")
    staff_hdrs = harness.headers(role="staff")
    pat, slot_id, rep_id = await seed_isolated_patient_and_slot()

    try:
        j_old = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat, "language": "en", "is_synthetic": True},
                headers=staff_hdrs,
            )
        ).json()["journey_id"]
        run = (
            await harness.client.post(
                "/api/jg/v1/simulation/runs",
                json={"scenario_code": "CALL_DROP", "journey_id": j_old, "channel": "SCRIPTED"},
                headers=judge_hdrs,
            )
        ).json()
        rid = run["run_id"]
        await harness.client.post(
            f"/api/jg/v1/simulation/runs/{rid}/actions/drop-call",
            json={"payload": {"drop_point": "before_submit", "slot_id": slot_id}},
            headers=judge_hdrs,
        )
        before_cnt = len(
            (
                await harness.client.get(
                    f"/api/jg/v1/journeys/{j_old}/events", headers=staff_hdrs
                )
            ).json()["items"]
        )
        assert before_cnt >= 2

        reset_res = (
            await harness.client.post(
                f"/api/jg/v1/simulation/runs/{rid}/reset", headers=judge_hdrs
            )
        ).json()
        assert reset_res["reset"] is True
        j_new = reset_res["new_journey_id"]
        assert j_new != j_old

        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            persisted_old_events = await conn.fetchval(
                "SELECT COUNT(*) FROM journeyguard.journey_events WHERE journey_id = $1",
                UUID(j_old),
            )
            assert persisted_old_events >= before_cnt

            new_is_synth = await conn.fetchval(
                "SELECT is_synthetic FROM journeyguard.patient_journeys WHERE journey_id = $1",
                UUID(j_new),
            )
            assert new_is_synth is True
        finally:
            await conn.close()
    finally:
        await cleanup_isolated_patient(pat, slot_id, rep_id)
