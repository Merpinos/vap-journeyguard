from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base declarative class for JourneyGuard and Mock Hospital models."""


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = {"schema": "public"}

    patient_id: Mapped[str] = mapped_column(Text, primary_key=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'"))


class PatientJourney(Base):
    __tablename__ = "patient_journeys"
    __table_args__ = {"schema": "journeyguard"}

    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    patient_id: Mapped[str] = mapped_column(Text, ForeignKey("public.patients.patient_id"), nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'NEW'"))
    last_verified_state: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'NEW'"))
    resume_state: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'en'"))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    needs_human: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CallSession(Base):
    __tablename__ = "call_sessions"
    __table_args__ = {"schema": "journeyguard"}

    session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    livekit_room: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    channel: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'VOICE'"))
    identity_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JourneyEvent(Base):
    __tablename__ = "journey_events"
    __table_args__ = (
        UniqueConstraint("journey_id", "seq"),
        {"schema": "journeyguard"},
    )

    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    from_state: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_state: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    simulation_run_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class ExternalEvent(Base):
    __tablename__ = "external_events"
    __table_args__ = {"schema": "journeyguard"}

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class JourneyCheckpoint(Base):
    __tablename__ = "journey_checkpoints"
    __table_args__ = (
        UniqueConstraint("journey_id", "seq"),
        {"schema": "journeyguard"},
    )

    checkpoint_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    verification_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.call_sessions.session_id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class AppointmentRequest(Base):
    __tablename__ = "appointment_requests"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_idempotency"),
        CheckConstraint(
            "status <> 'CONFIRMED' OR (verified AND hospital_appointment_id IS NOT NULL AND verified_at IS NOT NULL)",
            name="ck_confirmed_is_verified",
        ),
        {"schema": "journeyguard"},
    )

    request_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    patient_id: Mapped[str] = mapped_column(Text, ForeignKey("public.patients.patient_id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'INITIAL'"))
    doctor_id: Mapped[str] = mapped_column(Text, nullable=False)
    slot_id: Mapped[str] = mapped_column(Text, nullable=False)
    slot_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'RECEIVED'"))
    hospital_appointment_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verification_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def mark_confirmed(
        self,
        appointment_id: str,
        source: str,
        snapshot: dict[str, Any] | None = None,
    ) -> None:
        """Record authoritative verification evidence and mark the request CONFIRMED (G1)."""
        now = datetime.now(timezone.utc)
        self.status = "CONFIRMED"
        self.hospital_appointment_id = appointment_id
        self.verified = True
        self.verification_source = source
        self.verified_at = now
        self.updated_at = now
        if snapshot is not None:
            self.response_snapshot = snapshot
            # The hospital's confirmed slot time is authoritative: callers often book without sending a time,
            # and the queue, calendar and "upcoming appointment" all filter on slot_start.
            confirmed_start = _parse_starts_at(snapshot.get("starts_at"))
            if confirmed_start is not None:
                self.slot_start = confirmed_start


def _parse_starts_at(value: Any) -> datetime | None:
    """A timezone-aware datetime from the hospital's ISO `starts_at`, or None if it is missing or unusable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


class LabReportLink(Base):
    __tablename__ = "lab_report_links"
    __table_args__ = (
        UniqueConstraint("journey_id", "hospital_report_id"),
        {"schema": "journeyguard"},
    )

    link_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    hospital_report_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_known_status: Mapped[str] = mapped_column(Text, nullable=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PendingTask(Base):
    __tablename__ = "pending_tasks"
    __table_args__ = {"schema": "journeyguard"}

    task_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    task_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'PENDING'"))
    depends_on_type: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'NONE'"))
    depends_on_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.appointment_requests.request_id"), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("5"))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RecoveryLog(Base):
    __tablename__ = "recovery_logs"
    __table_args__ = {"schema": "journeyguard"}

    recovery_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    failure_type: Mapped[str] = mapped_column(Text, nullable=False)
    trigger_event_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("journeyguard.journey_events.event_id"), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    detected_by: Mapped[str] = mapped_column(Text, nullable=False)
    recovery_action: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'IN_PROGRESS'"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    staff_intervention: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    staff_user_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    simulation_run_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class EscalationEvent(Base):
    __tablename__ = "escalation_events"
    __table_args__ = {"schema": "journeyguard"}

    escalation_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.call_sessions.session_id"), nullable=True)
    risk_source: Mapped[str] = mapped_column(Text, nullable=False)
    urgency: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'CREATED'"))
    concern_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    unfinished_request: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ack_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    handoff_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fallback_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    simulation_run_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    __table_args__ = {"schema": "journeyguard"}

    run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    scenario_code: Mapped[str] = mapped_column(Text, nullable=False)
    journey_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("journeyguard.patient_journeys.journey_id"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'CREATED'"))
    faults_active: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    assertions: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False)


class MockDoctor(Base):
    __tablename__ = "doctors"
    __table_args__ = {"schema": "mock_hospital"}

    doctor_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    department: Mapped[str] = mapped_column(Text, nullable=False)


class MockSlot(Base):
    __tablename__ = "slots"
    __table_args__ = {"schema": "mock_hospital"}

    slot_id: Mapped[str] = mapped_column(Text, primary_key=True)
    doctor_id: Mapped[str] = mapped_column(Text, ForeignKey("mock_hospital.doctors.doctor_id"), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'OPEN'"))


class MockAppointment(Base):
    __tablename__ = "appointments"
    __table_args__ = {"schema": "mock_hospital"}

    appointment_id: Mapped[str] = mapped_column(Text, primary_key=True)
    client_ref: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    patient_id: Mapped[str] = mapped_column(Text, nullable=False)
    doctor_id: Mapped[str] = mapped_column(Text, ForeignKey("mock_hospital.doctors.doctor_id"), nullable=False)
    slot_id: Mapped[str] = mapped_column(Text, ForeignKey("mock_hospital.slots.slot_id"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'CONFIRMED'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class MockLabReport(Base):
    __tablename__ = "lab_reports"
    __table_args__ = {"schema": "mock_hospital"}

    report_id: Mapped[str] = mapped_column(Text, primary_key=True)
    patient_id: Mapped[str] = mapped_column(Text, nullable=False)
    test_name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MockFaultConfig(Base):
    __tablename__ = "fault_config"
    __table_args__ = {"schema": "mock_hospital"}

    service: Mapped[str] = mapped_column(Text, primary_key=True)
    mode: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'NONE'"))
    delay_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    run_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))


class MockRequestLog(Base):
    __tablename__ = "request_log"
    __table_args__ = {"schema": "mock_hospital"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    service: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    client_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
