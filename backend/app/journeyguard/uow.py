from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.journeyguard.config import settings
from app.journeyguard.gateways.patient_adapter import PatientAdapter
from app.journeyguard.repositories.checkpoints_repo import CheckpointRepo
from app.journeyguard.repositories.escalations_repo import EscalationRepo
from app.journeyguard.repositories.events_repo import EventRepo
from app.journeyguard.repositories.journeys_repo import JourneyRepo
from app.journeyguard.repositories.recovery_repo import RecoveryRepo
from app.journeyguard.repositories.reports_repo import ReportRepo
from app.journeyguard.repositories.requests_repo import RequestRepo
from app.journeyguard.repositories.sessions_repo import SessionRepo
from app.journeyguard.repositories.tasks_repo import TaskRepo


class UnitOfWork:
    """Short-lived transactional Unit of Work wrapping repositories and post-commit callbacks."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self.session: AsyncSession | None = None
        self._after_commit_hooks: list[Callable[[], Any]] = []

        self.journeys: JourneyRepo
        self.sessions: SessionRepo
        self.events: EventRepo
        self.checkpoints: CheckpointRepo
        self.requests: RequestRepo
        self.tasks: TaskRepo
        self.recovery: RecoveryRepo
        self.escalations: EscalationRepo
        self.reports: ReportRepo
        self.patients: PatientAdapter

    async def __aenter__(self) -> "UnitOfWork":
        self.session = self._session_factory()
        self.journeys = JourneyRepo(self.session)
        self.sessions = SessionRepo(self.session)
        self.events = EventRepo(self.session)
        self.checkpoints = CheckpointRepo(self.session)
        self.requests = RequestRepo(self.session)
        self.tasks = TaskRepo(self.session)
        self.recovery = RecoveryRepo(self.session)
        self.escalations = EscalationRepo(self.session)
        self.reports = ReportRepo(self.session)
        self.patients = PatientAdapter(self.session)
        self._after_commit_hooks = []
        return self

    def nested(self):
        assert self.session is not None
        return self.session.begin_nested()

    def after_commit(self, fn: Callable[[], Any]) -> None:
        self._after_commit_hooks.append(fn)

    async def __aexit__(self, exc_type, exc, tb) -> None:
        assert self.session is not None
        try:
            if exc_type is not None:
                await self.session.rollback()
            else:
                await self.session.commit()
        finally:
            await self.session.close()

        if exc_type is None:
            for hook in self._after_commit_hooks:
                res = hook()
                if isinstance(res, Awaitable):
                    await res


class UnitOfWorkFactory:
    def __init__(self, database_url: str | None = None, **engine_kwargs: Any) -> None:
        url = database_url or settings.DATABASE_URL
        engine_kwargs.setdefault("pool_pre_ping", True)
        self.engine: AsyncEngine = create_async_engine(url, **engine_kwargs)
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False)

    def __call__(self) -> UnitOfWork:
        return UnitOfWork(self.session_factory)

    async def dispose(self) -> None:
        await self.engine.dispose()
