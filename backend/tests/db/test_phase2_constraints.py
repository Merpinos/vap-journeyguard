from datetime import datetime, timezone
from uuid import uuid4

import asyncpg
import pytest

from app.journeyguard.config import settings


def _asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://")


@pytest.mark.asyncio
async def test_it02_raw_sql_confirmed_without_verified_rejected():
    """IT-02: raw SQL setting request CONFIRMED with verified=false is rejected by ck_confirmed_is_verified."""
    conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    j_id = uuid4()
    req_id = uuid4()
    pat_id = f"PAT-IT02-{uuid4().hex[:6]}"
    try:
        await conn.execute(
            "INSERT INTO public.patients (patient_id, full_name) VALUES ($1, $2)",
            pat_id,
            "Test Patient IT02",
        )
        await conn.execute(
            """
            INSERT INTO journeyguard.patient_journeys (journey_id, journey_code, patient_id, state, last_verified_state, is_synthetic)
            VALUES ($1, $2, $3, 'APPOINTMENT_PROCESSING', 'REGISTERED', TRUE)
            """,
            j_id,
            f"JRN-IT02-{uuid4().hex[:6]}",
            pat_id,
        )
        with pytest.raises(asyncpg.CheckViolationError) as exc_info:
            await conn.execute(
                """
                INSERT INTO journeyguard.appointment_requests
                  (request_id, journey_id, patient_id, doctor_id, slot_id, slot_start, idempotency_key, status, verified)
                VALUES ($1, $2, $3, 'DOC-200', 'SLOT-200-A', $4, $5, 'CONFIRMED', FALSE)
                """,
                req_id,
                j_id,
                pat_id,
                datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                f"key-{uuid4()}",
            )
        assert "ck_confirmed_is_verified" in str(exc_info.value)

        # Also rejected if verified=true but hospital_appointment_id or verified_at is NULL
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                """
                INSERT INTO journeyguard.appointment_requests
                  (request_id, journey_id, patient_id, doctor_id, slot_id, slot_start, idempotency_key, status, verified, hospital_appointment_id)
                VALUES ($1, $2, $3, 'DOC-200', 'SLOT-200-A', $4, $5, 'CONFIRMED', TRUE, 'APT-999')
                """,
                uuid4(),
                j_id,
                pat_id,
                datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                f"key-{uuid4()}",
            )
    finally:
        await conn.execute("DELETE FROM journeyguard.appointment_requests WHERE journey_id = $1", j_id)
        await conn.execute("DELETE FROM journeyguard.patient_journeys WHERE journey_id = $1", j_id)
        await conn.execute("DELETE FROM public.patients WHERE patient_id = $1", pat_id)
        await conn.close()


@pytest.mark.asyncio
async def test_it03_journey_events_append_only_trigger_and_role_privilege():
    """IT-03: UPDATE or DELETE on journey_events raises exception (trigger + least-privilege role)."""
    admin_conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    app_conn = await asyncpg.connect(_asyncpg_dsn(settings.DATABASE_URL))
    j_id = uuid4()
    pat_id = f"PAT-IT03-{uuid4().hex[:6]}"
    try:
        await admin_conn.execute(
            "INSERT INTO public.patients (patient_id, full_name) VALUES ($1, $2)",
            pat_id,
            "Test Patient IT03",
        )
        await admin_conn.execute(
            """
            INSERT INTO journeyguard.patient_journeys (journey_id, journey_code, patient_id, state, last_verified_state, is_synthetic)
            VALUES ($1, $2, $3, 'REGISTERED', 'REGISTERED', TRUE)
            """,
            j_id,
            f"JRN-IT03-{uuid4().hex[:6]}",
            pat_id,
        )
        ev_id = await app_conn.fetchval(
            """
            INSERT INTO journeyguard.journey_events
              (journey_id, seq, event_type, actor_type, source, event_hash)
            VALUES ($1, 1, 'JOURNEY_CREATED', 'SYSTEM', 'DB', 'hash_1')
            RETURNING event_id
            """,
            j_id,
        )
        assert ev_id is not None

        # Role jg_app lacks UPDATE and DELETE privileges
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_conn.execute(
                "UPDATE journeyguard.journey_events SET event_type = 'TAMPER' WHERE event_id = $1",
                ev_id,
            )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_conn.execute(
                "DELETE FROM journeyguard.journey_events WHERE event_id = $1",
                ev_id,
            )

        # Even admin / superuser is blocked by trg_events_immutable
        with pytest.raises(asyncpg.RaiseError) as exc_upd:
            await admin_conn.execute(
                "UPDATE journeyguard.journey_events SET event_type = 'TAMPER' WHERE event_id = $1",
                ev_id,
            )
        assert "append-only" in str(exc_upd.value)

        with pytest.raises(asyncpg.RaiseError) as exc_del:
            await admin_conn.execute(
                "DELETE FROM journeyguard.journey_events WHERE event_id = $1",
                ev_id,
            )
        assert "append-only" in str(exc_del.value)
    finally:
        # Clean up test rows only by disabling user trigger in this test cleanup transaction
        await admin_conn.execute("ALTER TABLE journeyguard.journey_events DISABLE TRIGGER trg_events_immutable")
        await admin_conn.execute("DELETE FROM journeyguard.journey_events WHERE journey_id = $1", j_id)
        await admin_conn.execute("ALTER TABLE journeyguard.journey_events ENABLE TRIGGER trg_events_immutable")
        await admin_conn.execute("DELETE FROM journeyguard.patient_journeys WHERE journey_id = $1", j_id)
        await admin_conn.execute("DELETE FROM public.patients WHERE patient_id = $1", pat_id)
        await app_conn.close()
        await admin_conn.close()


@pytest.mark.asyncio
async def test_it04_one_open_journey_per_patient_and_synthetic_guard():
    """IT-04: unique partial index blocks a second open journey per patient; synthetic trigger blocks non-synthetic simulation."""
    admin_conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    app_conn = await asyncpg.connect(_asyncpg_dsn(settings.DATABASE_URL))
    sim_conn = await asyncpg.connect(_asyncpg_dsn(settings.SIM_DATABASE_URL))

    pat_id = f"PAT-IT04-{uuid4().hex[:6]}"
    j1 = uuid4()
    j2 = uuid4()
    try:
        await admin_conn.execute(
            "INSERT INTO public.patients (patient_id, full_name) VALUES ($1, $2)",
            pat_id,
            "Test Patient IT04",
        )
        await app_conn.execute(
            """
            INSERT INTO journeyguard.patient_journeys (journey_id, journey_code, patient_id, state, last_verified_state, is_synthetic)
            VALUES ($1, $2, $3, 'REGISTERED', 'REGISTERED', FALSE)
            """,
            j1,
            f"JRN-IT04-A-{uuid4().hex[:6]}",
            pat_id,
        )

        # Second open journey for same patient fails on uq_one_open_journey
        with pytest.raises(asyncpg.UniqueViolationError) as exc_info:
            await app_conn.execute(
                """
                INSERT INTO journeyguard.patient_journeys (journey_id, journey_code, patient_id, state, last_verified_state, is_synthetic)
                VALUES ($1, $2, $3, 'NEW', 'NEW', FALSE)
                """,
                j2,
                f"JRN-IT04-B-{uuid4().hex[:6]}",
                pat_id,
            )
        assert "uq_one_open_journey" in str(exc_info.value)

        # Simulator role cannot target a non-synthetic journey (trg_sim_synthetic)
        with pytest.raises(asyncpg.RaiseError) as exc_sim:
            await sim_conn.execute(
                """
                INSERT INTO journeyguard.simulation_runs (scenario_code, journey_id, started_by, is_synthetic)
                VALUES ('CALL_DROP', $1, 'pytest', TRUE)
                """,
                j1,
            )
        assert "synthetic" in str(exc_sim.value)

        # Closing j1 allows opening j2
        await app_conn.execute(
            "UPDATE journeyguard.patient_journeys SET closed_at = now(), state = 'CANCELLED' WHERE journey_id = $1",
            j1,
        )
        await app_conn.execute(
            """
            INSERT INTO journeyguard.patient_journeys (journey_id, journey_code, patient_id, state, last_verified_state, is_synthetic)
            VALUES ($1, $2, $3, 'NEW', 'NEW', TRUE)
            """,
            j2,
            f"JRN-IT04-B-{uuid4().hex[:6]}",
            pat_id,
        )
    finally:
        await admin_conn.execute("DELETE FROM journeyguard.simulation_runs WHERE journey_id IN ($1, $2)", j1, j2)
        await admin_conn.execute("DELETE FROM journeyguard.patient_journeys WHERE journey_id IN ($1, $2)", j1, j2)
        await admin_conn.execute("DELETE FROM public.patients WHERE patient_id = $1", pat_id)
        await sim_conn.close()
        await app_conn.close()
        await admin_conn.close()
