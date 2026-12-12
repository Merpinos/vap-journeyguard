from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest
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
from app.journeyguard.services.booking_service import BookingService
from app.journeyguard.services.escalation_service import EscalationService
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.services.recovery_service import RecoveryService
from app.journeyguard.services.report_service import ReportService
from app.journeyguard.services.simulation_service import SimulationService
from app.journeyguard.simulation.lab_records import lab_slot_start
from app.journeyguard.uow import UnitOfWorkFactory
from app.main import create_app

# Tests never alert a real desk phone, whatever backend/.env says.
settings.DESK_ALERT_NTFY_TOPIC = ""


def asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://")


@dataclass
class TestHarness:
    app: Any
    client: httpx.AsyncClient
    uow_factory: UnitOfWorkFactory
    gateway: MockHospitalGateway
    booking_svc: BookingService
    recovery_svc: RecoveryService
    escalation_svc: EscalationService
    report_svc: ReportService

    def token(
        self,
        *,
        role: str = "staff",
        sub: str = "test-user",
        patient_id: str | None = None,
        identity_verified: bool = True,
        consent_id: str | None = None,
        scopes: list[str] | None = None,
    ) -> str:
        return issue_token(
            sub=sub,
            role=role,
            patient_id=patient_id,
            identity_verified=identity_verified,
            consent_id=consent_id,
            scopes=scopes or [],
        )

    def headers(self, **token_kwargs: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(**token_kwargs)}"}


@pytest.fixture
async def harness():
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
    booking_svc = BookingService(uow_factory, gateway, queue, mover, worker_id="test-worker")
    recovery_svc = RecoveryService(uow_factory, gateway, queue, mover, booking_svc)
    escalation_svc = EscalationService(uow_factory, queue, mover)
    report_svc = ReportService(uow_factory, gateway, queue, mover)
    simulation_svc = SimulationService(uow_factory, booking_svc, recovery_svc, escalation_svc, report_svc)

    app.dependency_overrides[get_uow_factory] = lambda: uow_factory
    app.dependency_overrides[get_queue] = lambda: queue
    app.dependency_overrides[get_mover] = lambda: mover
    app.dependency_overrides[get_gateway] = lambda: gateway
    app.dependency_overrides[get_booking_service] = lambda: booking_svc
    app.dependency_overrides[get_recovery_service] = lambda: recovery_svc
    app.dependency_overrides[get_escalation_service] = lambda: escalation_svc
    app.dependency_overrides[get_report_service] = lambda: report_svc
    app.dependency_overrides[get_simulation_service] = lambda: simulation_svc

    api_client = httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=5.0)
    # Reset mock hospital state before test
    await api_client.post("/mock-hospital/v1/admin/reset", json={"patient_id": "PAT-1001"})

    h = TestHarness(
        app=app,
        client=api_client,
        uow_factory=uow_factory,
        gateway=gateway,
        booking_svc=booking_svc,
        recovery_svc=recovery_svc,
        escalation_svc=escalation_svc,
        report_svc=report_svc,
    )
    try:
        yield h
    finally:
        await api_client.post("/mock-hospital/v1/admin/reset", json={"patient_id": "PAT-1001"})
        await api_client.aclose()
        await gw_client.aclose()
        await simulation_svc.dispose()
        await uow_factory.dispose()


async def insert_lab_slot(conn: asyncpg.Connection, slot_id: str, doctor_id: str = "DOC-200") -> None:
    """An OPEN test slot at its own far-future time (one slot per doctor per time is enforced)."""
    for attempt in range(5):
        try:
            await conn.execute(
                "INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at, status) VALUES ($1, $2, $3, 'OPEN')",
                slot_id,
                doctor_id,
                lab_slot_start(),
            )
            return
        except asyncpg.UniqueViolationError:
            if attempt == 4:
                raise


async def seed_isolated_patient_and_slot() -> tuple[str, str, str]:
    """Create an isolated patient, slot, and lab report for concurrent/destructive tests."""
    suffix = uuid4().hex[:8].upper()
    pat_id = f"PAT-T-{suffix}"
    slot_id = f"SLOT-T-{suffix}"
    report_id = f"LAB-T-{suffix}"
    conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        await conn.execute(
            "INSERT INTO public.patients (patient_id, full_name, phone, language) VALUES ($1, $2, '0000000000', 'en')",
            pat_id,
            f"Test Patient {suffix}",
        )
        await insert_lab_slot(conn, slot_id)
        await conn.execute(
            "INSERT INTO mock_hospital.lab_reports (report_id, patient_id, test_name, status, ready_at) VALUES ($1, $2, 'CBC', 'PENDING', NULL)",
            report_id,
            pat_id,
        )
    finally:
        await conn.close()
    return pat_id, slot_id, report_id


async def cleanup_isolated_patient(pat_id: str, slot_id: str, report_id: str) -> None:
    conn = await asyncpg.connect(asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        jids = [
            r["journey_id"]
            for r in await conn.fetch(
                "SELECT journey_id FROM journeyguard.patient_journeys WHERE patient_id = $1",
                pat_id,
            )
        ]
        if jids:
            await conn.execute("ALTER TABLE journeyguard.journey_events DISABLE TRIGGER trg_events_immutable")
            await conn.execute("DELETE FROM journeyguard.escalation_events WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.recovery_logs WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.pending_tasks WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.lab_report_links WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.appointment_requests WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.journey_checkpoints WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.journey_events WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.voice_calls WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.call_sessions WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.simulation_runs WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("DELETE FROM journeyguard.patient_journeys WHERE journey_id = ANY($1::uuid[])", jids)
            await conn.execute("ALTER TABLE journeyguard.journey_events ENABLE TRIGGER trg_events_immutable")
        await conn.execute("DELETE FROM mock_hospital.appointments WHERE patient_id = $1", pat_id)
        await conn.execute("DELETE FROM mock_hospital.slots WHERE slot_id = $1", slot_id)
        await conn.execute("DELETE FROM mock_hospital.lab_reports WHERE report_id = $1", report_id)
        await conn.execute("DELETE FROM public.patients WHERE patient_id = $1", pat_id)
    finally:
        await conn.close()
