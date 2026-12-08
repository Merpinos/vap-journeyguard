import re
from uuid import UUID, uuid4

import asyncpg
import pytest

from app.journeyguard.config import settings
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_sec02_simulation_flag_off_and_non_synthetic_rejected(harness, monkeypatch):
    """SEC-02: Simulation with JG_SIMULATION_ENABLED=false -> 403; non-synthetic journey -> 422 NOT_SYNTHETIC."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": False},
            headers=harness.headers(role="staff"),
        )
        non_synth_jid = jr.json()["journey_id"]

        # Non-synthetic journey -> 422 NOT_SYNTHETIC
        r_non_synth = await harness.client.post(
            "/api/jg/v1/simulation/runs",
            json={"scenario_code": "CALL_DROP", "journey_id": non_synth_jid, "channel": "SCRIPTED"},
            headers=harness.headers(role="judge"),
        )
        assert r_non_synth.status_code == 422
        assert r_non_synth.json()["error"]["code"] == "NOT_SYNTHETIC"

        # Flag off -> 403 SIMULATION_DISABLED
        monkeypatch.setattr(settings, "JG_SIMULATION_ENABLED", False)
        r_disabled = await harness.client.post(
            "/api/jg/v1/simulation/runs",
            json={"scenario_code": "CALL_DROP", "journey_id": non_synth_jid, "channel": "SCRIPTED"},
            headers=harness.headers(role="judge"),
        )
        assert r_disabled.status_code == 403
        assert r_disabled.json()["error"]["code"] == "SIMULATION_DISABLED"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_all_five_simulation_scenarios_assertions_green_and_sec03_no_pii(harness):
    """Runs all 5 scenarios through /simulation/*, checks all assertions pass, reset keeps audit, and SEC-03 scans for PII."""
    judge_hdrs = harness.headers(role="judge")
    staff_hdrs = harness.headers(role="staff")

    # 1. CALL_DROP (after submit)
    pat1, slot1, rep1 = await seed_isolated_patient_and_slot()
    try:
        j1 = (await harness.client.post("/api/jg/v1/journeys", json={"patient_id": pat1, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
        run1 = (await harness.client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "CALL_DROP", "journey_id": j1, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()
        rid1 = run1["run_id"]
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid1}/actions/drop-call", json={"payload": {"drop_point": "after_submit", "slot_id": slot1}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid1}/actions/reconnect", json={"payload": {}}, headers=judge_hdrs)
        check1 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid1}", headers=judge_hdrs)).json()
        assert check1["status"] == "COMPLETED"
        assert all(a["passed"] for a in check1["assertions"]), check1["assertions"]

        # Also test reset keeps old journey_events intact
        snap_before = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid1}/db-snapshot", headers=judge_hdrs)).json()
        assert len(snap_before["events"]) > 0
        reset_res = (await harness.client.post(f"/api/jg/v1/simulation/runs/{rid1}/reset", headers=judge_hdrs)).json()
        assert reset_res["reset"] is True
        assert reset_res["new_journey_id"] != j1

        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            old_events_cnt = await conn.fetchval("SELECT COUNT(*) FROM journeyguard.journey_events WHERE journey_id = $1", UUID(j1))
            assert old_events_cnt >= len(snap_before["events"])
        finally:
            await conn.close()
    finally:
        await cleanup_isolated_patient(pat1, slot1, rep1)

    # 2. DUPLICATE_REQUEST
    pat2, slot2, rep2 = await seed_isolated_patient_and_slot()
    try:
        j2 = (await harness.client.post("/api/jg/v1/journeys", json={"patient_id": pat2, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
        run2 = (await harness.client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "DUPLICATE_REQUEST", "journey_id": j2, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()
        rid2 = run2["run_id"]
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid2}/actions/book", json={"payload": {"slot_id": slot2}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid2}/actions/duplicate", json={"payload": {"slot_id": slot2, "concurrent": True}}, headers=judge_hdrs)
        check2 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid2}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check2["assertions"]), check2["assertions"]
    finally:
        await cleanup_isolated_patient(pat2, slot2, rep2)

    # 3. API_FAILURE (UNAVAILABLE then restore-service)
    pat3, slot3, rep3 = await seed_isolated_patient_and_slot()
    try:
        j3 = (await harness.client.post("/api/jg/v1/journeys", json={"patient_id": pat3, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
        run3 = (await harness.client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "API_FAILURE", "journey_id": j3, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()
        rid3 = run3["run_id"]
        flt = await harness.client.post(f"/api/jg/v1/simulation/runs/{rid3}/faults", json={"fault_type": "HOSPITAL_UNAVAILABLE", "params": {"service": "appointments"}}, headers=judge_hdrs)
        assert flt.status_code == 201
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid3}/actions/book", json={"payload": {"slot_id": slot3}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid3}/actions/restore-service", json={"payload": {}}, headers=judge_hdrs)
        check3 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid3}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check3["assertions"]), check3["assertions"]
    finally:
        await cleanup_isolated_patient(pat3, slot3, rep3)

    # 4. REPORT_DELAY
    pat4, slot4, rep4 = await seed_isolated_patient_and_slot()
    try:
        j4 = (await harness.client.post("/api/jg/v1/journeys", json={"patient_id": pat4, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
        run4 = (await harness.client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "REPORT_DELAY", "journey_id": j4, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()
        rid4 = run4["run_id"]
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid4}/faults", json={"fault_type": "LAB_REPORT_DELAY", "params": {"report_id": rep4}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid4}/actions/book", json={"payload": {"slot_id": slot4}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid4}/actions/mark-visit-completed", json={"payload": {"report_id": rep4}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid4}/actions/request-followup", json={"payload": {"report_id": rep4}}, headers=judge_hdrs)
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid4}/actions/release-report", json={"payload": {"report_id": rep4}}, headers=judge_hdrs)
        check4 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid4}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check4["assertions"]), check4["assertions"]
    finally:
        await cleanup_isolated_patient(pat4, slot4, rep4)

    # 5. EMERGENCY
    pat5, slot5, rep5 = await seed_isolated_patient_and_slot()
    try:
        j5 = (await harness.client.post("/api/jg/v1/journeys", json={"patient_id": pat5, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
        run5 = (await harness.client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "EMERGENCY", "journey_id": j5, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()
        rid5 = run5["run_id"]
        await harness.client.post(f"/api/jg/v1/simulation/runs/{rid5}/actions/emergency", json={"payload": {"concern_summary": "Chest pain call +91 9876543210 or aarav@example.com", "slot_id": slot5}}, headers=judge_hdrs)
        check5 = (await harness.client.get(f"/api/jg/v1/simulation/runs/{rid5}", headers=judge_hdrs)).json()
        assert all(a["passed"] for a in check5["assertions"]), check5["assertions"]

        # SEC-03: scan all journey_events payloads & escalation summaries for raw phone/email/utterance PII
        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            payloads = await conn.fetch("SELECT payload::text AS p FROM journeyguard.journey_events WHERE journey_id = $1", UUID(j5))
            summaries = await conn.fetch("SELECT concern_summary FROM journeyguard.escalation_events WHERE journey_id = $1", UUID(j5))
            combined = " ".join([r["p"] for r in payloads] + [s["concern_summary"] or "" for s in summaries])
            assert "9876543210" not in combined
            assert "aarav@example.com" not in combined
            assert not re.search(r"\b\d{10,12}\b", combined)
        finally:
            await conn.close()
    finally:
        await cleanup_isolated_patient(pat5, slot5, rep5)
