"""Create JourneyGuard and Mock Hospital schemas, tables, constraints, triggers, and role grants.

Revision ID: jg_0001
Revises:
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op

revision: str = "jg_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


STATEMENTS: list[str] = [
    # Schemas
    "CREATE SCHEMA IF NOT EXISTS journeyguard",
    "CREATE SCHEMA IF NOT EXISTS mock_hospital",
    # DEV ONLY stub for public.patients (never overwrites existing main table)
    """
    CREATE TABLE IF NOT EXISTS public.patients (
      patient_id TEXT PRIMARY KEY,
      full_name  TEXT NOT NULL,
      phone      TEXT,
      language   TEXT NOT NULL DEFAULT 'en'
    )
    """,
    # ======================= journeyguard.* =======================
    """
    CREATE TABLE journeyguard.patient_journeys (
      journey_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_code        TEXT NOT NULL UNIQUE,
      patient_id          TEXT NOT NULL REFERENCES public.patients(patient_id),
      state               TEXT NOT NULL DEFAULT 'NEW',
      last_verified_state TEXT NOT NULL DEFAULT 'NEW',
      resume_state        TEXT,
      version             INTEGER NOT NULL DEFAULT 0,
      language            TEXT NOT NULL DEFAULT 'en',
      is_synthetic        BOOLEAN NOT NULL DEFAULT FALSE,
      needs_human         BOOLEAN NOT NULL DEFAULT FALSE,
      opened_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
      closed_at           TIMESTAMPTZ,
      CONSTRAINT ck_state CHECK (state IN (
        'NEW','REGISTERED','APPOINTMENT_REQUESTED','APPOINTMENT_PROCESSING',
        'APPOINTMENT_CONFIRMED','VISIT_COMPLETED','REPORT_PENDING','REPORT_READY','FOLLOW_UP_PENDING',
        'FOLLOW_UP_SCHEDULED','INTERRUPTED','PENDING_VERIFICATION','RECOVERY_IN_PROGRESS','RECOVERED',
        'SERVICE_UNAVAILABLE','ESCALATED','HUMAN_REVIEW_REQUIRED','CANCELLED'
      )),
      CONSTRAINT ck_last_verified CHECK (last_verified_state IN (
        'NEW','REGISTERED','APPOINTMENT_REQUESTED',
        'APPOINTMENT_PROCESSING','APPOINTMENT_CONFIRMED','VISIT_COMPLETED','REPORT_PENDING','REPORT_READY',
        'FOLLOW_UP_PENDING','FOLLOW_UP_SCHEDULED'
      ))
    )
    """,
    "CREATE UNIQUE INDEX uq_one_open_journey ON journeyguard.patient_journeys(patient_id) WHERE closed_at IS NULL",
    "CREATE INDEX ix_journeys_state ON journeyguard.patient_journeys(state) WHERE closed_at IS NULL",
    "CREATE INDEX ix_journeys_human ON journeyguard.patient_journeys(needs_human) WHERE needs_human",
    """
    CREATE TABLE journeyguard.call_sessions (
      session_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id           UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      livekit_room         TEXT NOT NULL UNIQUE,
      channel              TEXT NOT NULL DEFAULT 'VOICE' CHECK (channel IN ('VOICE','SCRIPTED','WEB')),
      identity_verified_at TIMESTAMPTZ,
      started_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
      ended_at             TIMESTAMPTZ,
      end_reason           TEXT CHECK (end_reason IN ('NORMAL','DROPPED','SIMULATED_DROP','TRANSFERRED_TO_STAFF')),
      last_heartbeat_at    TIMESTAMPTZ
    )
    """,
    "CREATE INDEX ix_sessions_journey ON journeyguard.call_sessions(journey_id, started_at DESC)",
    """
    CREATE TABLE journeyguard.journey_events (
      event_id          BIGSERIAL PRIMARY KEY,
      journey_id        UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      seq               INTEGER NOT NULL,
      event_type        TEXT NOT NULL,
      from_state        TEXT,
      to_state          TEXT,
      actor_type        TEXT NOT NULL CHECK (actor_type IN ('PATIENT','CAREGIVER','VOICE_AGENT','ENGINE','WORKER','STAFF','SYSTEM','SIMULATOR')),
      actor_id          TEXT,
      source            TEXT NOT NULL,
      correlation_id    UUID,
      payload           JSONB NOT NULL DEFAULT '{}'::jsonb,
      simulation_run_id UUID,
      prev_hash         TEXT,
      event_hash        TEXT NOT NULL,
      created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
      UNIQUE (journey_id, seq)
    )
    """,
    "CREATE INDEX ix_events_journey_time ON journeyguard.journey_events(journey_id, created_at)",
    "CREATE INDEX ix_events_type_time ON journeyguard.journey_events(event_type, created_at DESC)",
    "CREATE INDEX ix_events_corr ON journeyguard.journey_events(correlation_id)",
    """
    CREATE FUNCTION journeyguard.forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$
    """,
    """
    CREATE TRIGGER trg_events_immutable BEFORE UPDATE OR DELETE ON journeyguard.journey_events
      FOR EACH ROW EXECUTE FUNCTION journeyguard.forbid_mutation()
    """,
    """
    CREATE TABLE journeyguard.external_events (
      event_id    TEXT PRIMARY KEY,
      source      TEXT NOT NULL,
      received_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE journeyguard.journey_checkpoints (
      checkpoint_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id          UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      seq                 INTEGER NOT NULL,
      kind                TEXT NOT NULL CHECK (kind IN ('INTENT','VERIFIED')),
      state               TEXT NOT NULL,
      data                JSONB NOT NULL DEFAULT '{}'::jsonb,
      verified            BOOLEAN NOT NULL,
      verification_source TEXT CHECK (verification_source IN ('HOSPITAL_API','RECONCILIATION','LAB_API','STAFF','NONE')),
      session_id          UUID REFERENCES journeyguard.call_sessions(session_id),
      created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
      UNIQUE (journey_id, seq),
      CONSTRAINT ck_verified_kind CHECK ((kind = 'VERIFIED') = verified),
      CONSTRAINT ck_verified_source CHECK (NOT verified OR verification_source <> 'NONE')
    )
    """,
    "CREATE INDEX ix_ckpt_latest ON journeyguard.journey_checkpoints(journey_id, kind, seq DESC)",
    """
    CREATE TABLE journeyguard.appointment_requests (
      request_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id              UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      patient_id              TEXT NOT NULL REFERENCES public.patients(patient_id),
      kind                    TEXT NOT NULL DEFAULT 'INITIAL' CHECK (kind IN ('INITIAL','FOLLOW_UP')),
      doctor_id               TEXT NOT NULL,
      slot_id                 TEXT NOT NULL,
      slot_start              TIMESTAMPTZ NOT NULL,
      idempotency_key         TEXT NOT NULL,
      status                  TEXT NOT NULL DEFAULT 'RECEIVED' CHECK (status IN (
                                'RECEIVED','SUBMITTING','CONFIRMED',
                                'REJECTED','PENDING_RETRY','UNKNOWN_OUTCOME','CANCELLED','NEEDS_HUMAN'
                              )),
      hospital_appointment_id TEXT,
      verified                BOOLEAN NOT NULL DEFAULT FALSE,
      verification_source     TEXT CHECK (verification_source IN ('HOSPITAL_API','RECONCILIATION','STAFF')),
      attempt_count           INTEGER NOT NULL DEFAULT 0,
      last_error_code         TEXT,
      response_snapshot       JSONB,
      created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
      verified_at             TIMESTAMPTZ,
      CONSTRAINT uq_idempotency UNIQUE (idempotency_key),
      CONSTRAINT ck_confirmed_is_verified CHECK (
        status <> 'CONFIRMED'
        OR (verified AND hospital_appointment_id IS NOT NULL AND verified_at IS NOT NULL)
      )
    )
    """,
    """
    CREATE UNIQUE INDEX uq_active_slot_per_patient ON journeyguard.appointment_requests(patient_id, slot_id)
      WHERE status IN ('RECEIVED','SUBMITTING','CONFIRMED','PENDING_RETRY','UNKNOWN_OUTCOME')
    """,
    """
    CREATE UNIQUE INDEX uq_hospital_appt ON journeyguard.appointment_requests(hospital_appointment_id)
      WHERE hospital_appointment_id IS NOT NULL
    """,
    """
    CREATE INDEX ix_req_open ON journeyguard.appointment_requests(status, updated_at)
      WHERE status IN ('SUBMITTING','PENDING_RETRY','UNKNOWN_OUTCOME')
    """,
    """
    CREATE TABLE journeyguard.lab_report_links (
      link_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id         UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      hospital_report_id TEXT NOT NULL,
      test_name          TEXT,
      last_known_status  TEXT NOT NULL CHECK (last_known_status IN ('ORDERED','PENDING','READY','UNAVAILABLE')),
      last_checked_at    TIMESTAMPTZ,
      ready_at           TIMESTAMPTZ,
      UNIQUE (journey_id, hospital_report_id)
    )
    """,
    """
    CREATE TABLE journeyguard.pending_tasks (
      task_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id      UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      task_type       TEXT NOT NULL CHECK (task_type IN (
                        'RETRY_BOOKING','VERIFY_BOOKING','FOLLOW_UP_AFTER_REPORT',
                        'PREPARATION_INSTRUCTIONS','NOTIFY_PATIENT','STAFF_REVIEW'
                      )),
      status          TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN (
                        'WAITING_DEPENDENCY','READY','PENDING','RETRY_SCHEDULED',
                        'IN_PROGRESS','DONE','FAILED','NEEDS_HUMAN','SUSPENDED','CANCELLED'
                      )),
      depends_on_type TEXT NOT NULL DEFAULT 'NONE' CHECK (depends_on_type IN ('NONE','LAB_REPORT','APPOINTMENT_REQUEST','VISIT')),
      depends_on_ref  TEXT,
      request_id      UUID REFERENCES journeyguard.appointment_requests(request_id),
      dedupe_key      TEXT NOT NULL UNIQUE,
      payload         JSONB NOT NULL DEFAULT '{}'::jsonb,
      attempts        INTEGER NOT NULL DEFAULT 0,
      max_attempts    INTEGER NOT NULL DEFAULT 5,
      next_attempt_at TIMESTAMPTZ,
      locked_by       TEXT,
      locked_until    TIMESTAMPTZ,
      last_error      TEXT,
      created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
      completed_at    TIMESTAMPTZ
    )
    """,
    "CREATE INDEX ix_tasks_due ON journeyguard.pending_tasks(next_attempt_at) WHERE status IN ('PENDING','RETRY_SCHEDULED','READY')",
    "CREATE INDEX ix_tasks_dep ON journeyguard.pending_tasks(depends_on_type, depends_on_ref) WHERE status = 'WAITING_DEPENDENCY'",
    "CREATE INDEX ix_tasks_journey ON journeyguard.pending_tasks(journey_id, status)",
    """
    CREATE TABLE journeyguard.recovery_logs (
      recovery_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id         UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      failure_type       TEXT NOT NULL CHECK (failure_type IN (
                           'CALL_DROP','DUPLICATE_REQUEST','API_UNAVAILABLE',
                           'RESPONSE_LOST','REPORT_DELAY','EMERGENCY','ENGINE_CRASH'
                         )),
      trigger_event_id   BIGINT REFERENCES journeyguard.journey_events(event_id),
      detected_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
      detected_by        TEXT NOT NULL,
      recovery_action    TEXT NOT NULL,
      outcome            TEXT NOT NULL DEFAULT 'IN_PROGRESS' CHECK (outcome IN ('IN_PROGRESS','RECOVERED','UNRESOLVED_HUMAN','FAILED')),
      resolved_at        TIMESTAMPTZ,
      staff_intervention BOOLEAN NOT NULL DEFAULT FALSE,
      staff_user_id      TEXT,
      details            JSONB NOT NULL DEFAULT '{}'::jsonb,
      simulation_run_id  UUID
    )
    """,
    "CREATE INDEX ix_recovery_journey ON journeyguard.recovery_logs(journey_id, detected_at DESC)",
    "CREATE INDEX ix_recovery_open ON journeyguard.recovery_logs(outcome) WHERE outcome IN ('IN_PROGRESS','UNRESOLVED_HUMAN')",
    """
    CREATE TABLE journeyguard.escalation_events (
      escalation_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      journey_id            UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      session_id            UUID REFERENCES journeyguard.call_sessions(session_id),
      risk_source           TEXT NOT NULL CHECK (risk_source IN ('CIRCUIT_BREAKER','KEYWORD_FALLBACK','STAFF','SIMULATOR')),
      urgency               TEXT NOT NULL CHECK (urgency IN ('URGENT','EMERGENT','UNCERTAIN')),
      status                TEXT NOT NULL DEFAULT 'CREATED' CHECK (status IN (
                              'CREATED','NOTIFIED','ACKNOWLEDGED',
                              'HANDOFF_COMPLETED','FALLBACK_TRIGGERED','UNRESOLVED_ALERT','RESOLVED'
                            )),
      concern_summary       TEXT,
      unfinished_request    JSONB,
      context               JSONB NOT NULL DEFAULT '{}'::jsonb,
      triggered_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
      notified_at           TIMESTAMPTZ,
      ack_deadline_at       TIMESTAMPTZ,
      acknowledged_at       TIMESTAMPTZ,
      acknowledged_by       TEXT,
      handoff_completed_at  TIMESTAMPTZ,
      fallback_triggered_at TIMESTAMPTZ,
      resolution_note       TEXT,
      simulation_run_id     UUID
    )
    """,
    "CREATE UNIQUE INDEX uq_open_escalation ON journeyguard.escalation_events(journey_id) WHERE status <> 'RESOLVED'",
    "CREATE INDEX ix_escalation_open ON journeyguard.escalation_events(status, triggered_at) WHERE status <> 'RESOLVED'",
    """
    CREATE TABLE journeyguard.simulation_runs (
      run_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      scenario_code TEXT NOT NULL CHECK (scenario_code IN ('CALL_DROP','DUPLICATE_REQUEST','API_FAILURE','REPORT_DELAY','EMERGENCY')),
      journey_id    UUID NOT NULL REFERENCES journeyguard.patient_journeys(journey_id),
      status        TEXT NOT NULL DEFAULT 'CREATED' CHECK (status IN ('CREATED','RUNNING','AWAITING_JUDGE','COMPLETED','FAILED','RESET')),
      faults_active JSONB NOT NULL DEFAULT '[]'::jsonb,
      assertions    JSONB NOT NULL DEFAULT '[]'::jsonb,
      outcome       TEXT,
      started_by    TEXT NOT NULL,
      started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
      finished_at   TIMESTAMPTZ,
      is_synthetic  BOOLEAN NOT NULL CHECK (is_synthetic)
    )
    """,
    """
    CREATE FUNCTION journeyguard.require_synthetic() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER AS $$
    BEGIN
      IF NOT COALESCE((SELECT is_synthetic FROM journeyguard.patient_journeys WHERE journey_id = NEW.journey_id), FALSE) THEN
        RAISE EXCEPTION 'simulations may only target synthetic journeys';
      END IF;
      RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER trg_sim_synthetic BEFORE INSERT ON journeyguard.simulation_runs
      FOR EACH ROW EXECUTE FUNCTION journeyguard.require_synthetic()
    """,
    # ======================= mock_hospital.* =======================
    "CREATE TABLE mock_hospital.doctors (doctor_id TEXT PRIMARY KEY, name TEXT NOT NULL, department TEXT NOT NULL)",
    """
    CREATE TABLE mock_hospital.slots (
      slot_id   TEXT PRIMARY KEY,
      doctor_id TEXT NOT NULL REFERENCES mock_hospital.doctors(doctor_id),
      starts_at TIMESTAMPTZ NOT NULL,
      status    TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','BOOKED'))
    )
    """,
    """
    CREATE TABLE mock_hospital.appointments (
      appointment_id TEXT PRIMARY KEY,
      client_ref     TEXT NOT NULL UNIQUE,
      patient_id     TEXT NOT NULL,
      doctor_id      TEXT NOT NULL REFERENCES mock_hospital.doctors(doctor_id),
      slot_id        TEXT NOT NULL REFERENCES mock_hospital.slots(slot_id),
      status         TEXT NOT NULL DEFAULT 'CONFIRMED' CHECK (status IN ('CONFIRMED','CANCELLED')),
      created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE UNIQUE INDEX uq_mock_slot_confirmed ON mock_hospital.appointments(slot_id) WHERE status = 'CONFIRMED'",
    """
    CREATE TABLE mock_hospital.lab_reports (
      report_id  TEXT PRIMARY KEY,
      patient_id TEXT NOT NULL,
      test_name  TEXT NOT NULL,
      status     TEXT NOT NULL CHECK (status IN ('ORDERED','PENDING','READY')),
      ready_at   TIMESTAMPTZ
    )
    """,
    """
    CREATE TABLE mock_hospital.fault_config (
      service    TEXT PRIMARY KEY CHECK (service IN ('appointments','lab')),
      mode       TEXT NOT NULL DEFAULT 'NONE' CHECK (mode IN ('NONE','UNAVAILABLE','RESPONSE_LOST','SLOW')),
      delay_ms   INTEGER NOT NULL DEFAULT 0,
      run_id     UUID,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE mock_hospital.request_log (
      id          BIGSERIAL PRIMARY KEY,
      service     TEXT NOT NULL,
      method      TEXT NOT NULL,
      client_ref  TEXT,
      http_status INTEGER,
      outcome     TEXT NOT NULL,
      received_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    # ======================= Least-privilege roles & grants =======================
    """
    DO $$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jg_app') THEN
        CREATE ROLE jg_app LOGIN PASSWORD 'change_me';
      END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jg_sim') THEN
        CREATE ROLE jg_sim LOGIN PASSWORD 'change_me';
      END IF;
    END $$
    """,
    "GRANT USAGE ON SCHEMA journeyguard TO jg_app",
    "GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA journeyguard TO jg_app",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA journeyguard TO jg_app",
    "REVOKE UPDATE, DELETE ON journeyguard.journey_events FROM jg_app",
    "REVOKE UPDATE, DELETE ON journeyguard.external_events FROM jg_app",
    "GRANT SELECT ON public.patients TO jg_app",
    "GRANT USAGE ON SCHEMA journeyguard, mock_hospital TO jg_sim",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA mock_hospital TO jg_sim",
    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA mock_hospital TO jg_sim",
    "GRANT SELECT ON ALL TABLES IN SCHEMA journeyguard TO jg_sim",
    "GRANT SELECT, INSERT, UPDATE ON journeyguard.simulation_runs TO jg_sim",
    "GRANT INSERT ON journeyguard.journey_events TO jg_sim",
    "GRANT USAGE, SELECT ON SEQUENCE journeyguard.journey_events_event_id_seq TO jg_sim",
]


def upgrade() -> None:
    for stmt in STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS mock_hospital CASCADE")
    op.execute("DROP SCHEMA IF EXISTS journeyguard CASCADE")
