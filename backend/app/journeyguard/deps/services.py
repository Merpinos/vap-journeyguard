from functools import lru_cache

import httpx

from app.journeyguard.config import settings
from app.journeyguard.gateways.mock_gateway import MockHospitalGateway
from app.journeyguard.services.booking_service import BookingService
from app.journeyguard.services.escalation_service import EscalationService
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.services.recovery_service import RecoveryService
from app.journeyguard.services.report_service import ReportService
from app.journeyguard.services.simulation_service import SimulationService
from app.journeyguard.uow import UnitOfWorkFactory


@lru_cache(maxsize=1)
def get_uow_factory() -> UnitOfWorkFactory:
    return UnitOfWorkFactory(settings.DATABASE_URL)


@lru_cache(maxsize=1)
def get_queue() -> EventBusAndQueue:
    return EventBusAndQueue(redis_url=settings.REDIS_URL)


@lru_cache(maxsize=1)
def get_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.JG_HOSPITAL_TIMEOUT_S)


@lru_cache(maxsize=1)
def get_gateway() -> MockHospitalGateway:
    return MockHospitalGateway(
        base_url=settings.MOCK_HOSPITAL_BASE_URL,
        client=get_http_client(),
        timeout=settings.JG_HOSPITAL_TIMEOUT_S,
    )


@lru_cache(maxsize=1)
def get_mover() -> JourneyMover:
    return JourneyMover(queue=get_queue())


@lru_cache(maxsize=1)
def get_booking_service() -> BookingService:
    return BookingService(
        uow_factory=get_uow_factory(),
        gateway=get_gateway(),
        queue=get_queue(),
        mover=get_mover(),
    )


@lru_cache(maxsize=1)
def get_recovery_service() -> RecoveryService:
    return RecoveryService(
        uow_factory=get_uow_factory(),
        gateway=get_gateway(),
        queue=get_queue(),
        mover=get_mover(),
        bookings=get_booking_service(),
    )


@lru_cache(maxsize=1)
def get_escalation_service() -> EscalationService:
    return EscalationService(
        uow_factory=get_uow_factory(),
        queue=get_queue(),
        mover=get_mover(),
    )


@lru_cache(maxsize=1)
def get_report_service() -> ReportService:
    return ReportService(
        uow_factory=get_uow_factory(),
        gateway=get_gateway(),
        queue=get_queue(),
        mover=get_mover(),
    )


@lru_cache(maxsize=1)
def get_simulation_service() -> SimulationService:
    return SimulationService(
        uow_factory=get_uow_factory(),
        booking_svc=get_booking_service(),
        recovery_svc=get_recovery_service(),
        escalation_svc=get_escalation_service(),
        report_svc=get_report_service(),
    )
