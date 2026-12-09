from functools import lru_cache

import httpx
from fastapi import Depends

from app.journeyguard.config import settings
from app.journeyguard.gateways.mock_gateway import MockHospitalGateway
from app.journeyguard.services.booking_service import BookingService
from app.journeyguard.services.desk_alerts import DeskAlerter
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


def get_desk_alerter(uow_factory: UnitOfWorkFactory = Depends(get_uow_factory)) -> DeskAlerter:
    """The desk phone alerter (ntfy). Disabled, and a no-op, until DESK_ALERT_NTFY_TOPIC is set."""
    return DeskAlerter.from_settings(uow_factory)


_IN_PROCESS_APP = None


def serve_hospital_in_process(app) -> None:
    """Scripts (eval, demo prep) run the whole stack in one process: hospital calls go to this app's own mock
    hospital routes instead of MOCK_HOSPITAL_BASE_URL, so no API server has to be running."""
    global _IN_PROCESS_APP
    _IN_PROCESS_APP = app
    for dep in (
        get_http_client, get_gateway, get_booking_service, get_recovery_service, get_report_service,
        get_simulation_service,
    ):
        dep.cache_clear()


@lru_cache(maxsize=1)
def get_http_client() -> httpx.AsyncClient:
    if _IN_PROCESS_APP is not None:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_IN_PROCESS_APP), timeout=settings.JG_HOSPITAL_TIMEOUT_S
        )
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
