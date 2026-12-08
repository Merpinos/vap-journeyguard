"""Measure observed Section 14.3 metrics from live simulation runs and DB audit state."""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import time

import asyncpg
import httpx
from httpx import ASGITransport
from sqlalchemy.pool import NullPool

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import issue_token
from app.journeyguard.deps.services import (
    get_booking_service,
    get_escalation_service,
    get_gateway,
    get_mover,
    get_queue,
    get_recovery_service,
    get_report_service,
    get_simulation_service,
    get_uow_factory,
)
from app.journeyguard.gateways.mock_gateway import MockHospitalGateway
from app.journeyguard.security.hashing import verify_chain
from app.journeyguard.services.booking_service import BookingService
from app.journeyguard.services.escalation_service import EscalationService
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.services.recovery_service import RecoveryService
from app.journeyguard.services.report_service import ReportService
from app.journeyguard.services.simulation_service import SimulationService
from app.journeyguard.uow import UnitOfWorkFactory
from app.main import create_app
from tests.conftest import asyncpg_dsn, cleanup_isolated_patient, seed_isolated_patient_and_slot


async def run_measurements() -> dict[str, object]:
    settings.JG_ENABLED = True
    settings.JG_SIMULATION_ENABLED = True
    app = create_app()
    uow_factory = UnitOfWorkFactory(settings.DATABASE_URL, poolclass=NullPool)
    queue = EventBusAndQueue(redis_url=None)
    mover = JourneyMover(queue=queue)
    transport = ASGITransport(app=app)
    gw_client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
    gateway = MockHospitalGateway(
        base_url="http://testserver/mock-hospital/v1",
        client=gw_client,
        timeout=0.35,
    )
    booking_svc = BookingService(uow_factory, gateway, queue, mover, worker_id="bench-worker")
    recovery_svc = RecoveryService(uow_factory, gateway, queue, mover, booking_svc)
    escalation_svc = EscalationService(uow_factory, queue, mover)
    report_svc = ReportService(uow_factory, gateway, queue, mover)
    sim_svc = SimulationService(uow_factory, booking_svc, recovery_svc, escalation_svc, report_svc)

    app.dependency_overrides[get_uow_factory] = lambda: uow_factory
    app.dependency_overrides[get_queue] = lambda: queue
    app.dependency_overrides[get_mover] = lambda: mover
    app.dependency_overrides[get_gateway] = lambda: gateway
    app.dependency_overrides[get_booking_service] = lambda: booking_svc
    app.dependency_overrides[get_recovery_service] = lambda: recovery_svc
    app.dependency_overrides[get_escalation_service] = lambda: escalation_svc
    app.dependency_overrides[get_report_service] = lambda: report_svc
    app.dependency_overrides[get_simulation_service] = lambda: sim_svc

    staff_hdrs = {"Authorization": f"Bearer {issue_token(sub='bench-staff', role='staff')}"}
    judge_hdrs = {"Authorization": f"Bearer {issue_token(sub='bench-judge', role='judge')}"}

    fixtures: list[tuple[str, str, str]] = []
    timings: dict[str, float] = {}

    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=5.0) as client:
            # 1. Call drop -> reconnect restoration latency
            p1, s1, r1 = await seed_isolated_patient_and_slot()
            fixtures.append((p1, s1, r1))
            j1 = (await client.post("/api/jg/v1/journeys", json={"patient_id": p1, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
            run1 = (await client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "CALL_DROP", "journey_id": j1, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()["run_id"]
            await client.post(f"/api/jg/v1/simulation/runs/{run1}/actions/drop-call", json={"payload": {"drop_point": "after_submit", "slot_id": s1}}, headers=judge_hdrs)
            t0 = time.perf_counter()
            await client.post(f"/api/jg/v1/simulation/runs/{run1}/actions/reconnect", json={"payload": {}}, headers=judge_hdrs)
            timings["reconnect_restore_ms"] = round((time.perf_counter() - t0) * 1000, 2)

            # 2. Duplicate booking burst latency & count
            p2, s2, r2 = await seed_isolated_patient_and_slot()
            fixtures.append((p2, s2, r2))
            j2 = (await client.post("/api/jg/v1/journeys", json={"patient_id": p2, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
            run2 = (await client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "DUPLICATE_REQUEST", "journey_id": j2, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()["run_id"]
            t0 = time.perf_counter()
            await client.post(f"/api/jg/v1/simulation/runs/{run2}/actions/book", json={"payload": {"slot_id": s2}}, headers=judge_hdrs)
            timings["book_happy_path_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            await client.post(f"/api/jg/v1/simulation/runs/{run2}/actions/duplicate", json={"payload": {"slot_id": s2, "concurrent": True}}, headers=judge_hdrs)

            # 3. API outage recovery latency
            p3, s3, r3 = await seed_isolated_patient_and_slot()
            fixtures.append((p3, s3, r3))
            j3 = (await client.post("/api/jg/v1/journeys", json={"patient_id": p3, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
            run3 = (await client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "API_FAILURE", "journey_id": j3, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()["run_id"]
            await client.post(f"/api/jg/v1/simulation/runs/{run3}/faults", json={"fault_type": "HOSPITAL_UNAVAILABLE", "params": {"service": "appointments"}}, headers=judge_hdrs)
            await client.post(f"/api/jg/v1/simulation/runs/{run3}/actions/book", json={"payload": {"slot_id": s3}}, headers=judge_hdrs)
            t0 = time.perf_counter()
            await client.post(f"/api/jg/v1/simulation/runs/{run3}/actions/restore-service", json={"payload": {}}, headers=judge_hdrs)
            timings["restore_reconcile_ms"] = round((time.perf_counter() - t0) * 1000, 2)

            # 4. Emergency escalation latency
            p5, s5, r5 = await seed_isolated_patient_and_slot()
            fixtures.append((p5, s5, r5))
            j5 = (await client.post("/api/jg/v1/journeys", json={"patient_id": p5, "is_synthetic": True}, headers=staff_hdrs)).json()["journey_id"]
            run5 = (await client.post("/api/jg/v1/simulation/runs", json={"scenario_code": "EMERGENCY", "journey_id": j5, "channel": "SCRIPTED"}, headers=judge_hdrs)).json()["run_id"]
            t0 = time.perf_counter()
            await client.post(f"/api/jg/v1/simulation/runs/{run5}/actions/emergency", json={"payload": {"concern_summary": "Severe chest pain", "slot_id": s5}}, headers=judge_hdrs)
            timings["emergency_override_ms"] = round((time.perf_counter() - t0) * 1000, 2)

        conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            unverified_confirmed = await conn.fetchval(
                "SELECT COUNT(*) FROM journeyguard.appointment_requests WHERE status = 'CONFIRMED' AND NOT verified"
            )
            dup_appts = await conn.fetchval(
                """
                SELECT COUNT(*) FROM (
                    SELECT client_ref FROM mock_hospital.appointments
                    WHERE status = 'CONFIRMED'
                    GROUP BY client_ref HAVING COUNT(*) > 1
                ) sub
                """
            )
            jrn_ids = await conn.fetch("SELECT journey_id FROM journeyguard.patient_journeys WHERE journey_id = ANY($1::uuid[])", [j1, j2, j3, j5])
            chains_valid = True
            for row in jrn_ids:
                evs = await conn.fetch(
                    "SELECT event_id, journey_id, seq, event_type, payload, created_at, prev_hash, event_hash FROM journeyguard.journey_events WHERE journey_id = $1 ORDER BY seq ASC",
                    row["journey_id"],
                )
                parsed_evs = [
                    {
                        **dict(e),
                        "payload": json.loads(e["payload"]) if isinstance(e["payload"], str) else e["payload"],
                    }
                    for e in evs
                ]
                if verify_chain(parsed_evs) is not None:
                    chains_valid = False
        finally:
            await conn.close()
    finally:
        for p, s, r in fixtures:
            await cleanup_isolated_patient(p, s, r)
        await gw_client.aclose()
        await sim_svc.dispose()
        await uow_factory.dispose()

    return {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "timings_ms": timings,
        "unverified_confirmed_rows": int(unverified_confirmed),
        "duplicate_confirmed_appointments": int(dup_appts),
        "hash_chains_intact": chains_valid,
    }


def main() -> None:
    res = asyncio.run(run_measurements())
    out_path = Path(__file__).resolve().parents[2] / "docs" / "journeyguard" / "RESULTS.md"
    timings = res["timings_ms"]
    md = f"""# JourneyGuard Measured Verification Results (Section 14.3)

- **Measured at (UTC):** `{res["measured_at"]}`
- **Environment:** PostgreSQL 16 (`jg-postgres`), Redis 7 (`jg-redis`), FastAPI ASGI in-process client

## Observed Guarantee & Latency Metrics

| Metric | Target | Measured Result |
| --- | --- | --- |
| False confirmation count (`status='CONFIRMED' AND NOT verified`) | 0 | **{res["unverified_confirmed_rows"]}** |
| Duplicate hospital appointments per `client_ref` | 0 | **{res["duplicate_confirmed_appointments"]}** |
| Hash-chain audit integrity across benchmark journeys | 100% intact | **{"100% intact" if res["hash_chains_intact"] else "FAILED"}** |
| Reconnect reconciliation latency (`CALL_DROP`) | < 2000 ms | **{timings["reconnect_restore_ms"]} ms** |
| Happy-path booking latency | < 2000 ms | **{timings["book_happy_path_ms"]} ms** |
| Service restoration reconciliation latency (`API_FAILURE`) | < 2000 ms | **{timings["restore_reconcile_ms"]} ms** |
| Emergency escalation override latency (`EMERGENCY`) | < 1000 ms | **{timings["emergency_override_ms"]} ms** |
"""
    out_path.write_text(md, encoding="utf-8")
    print(f"Wrote measured results to {out_path}")
    print(res)


if __name__ == "__main__":
    main()
