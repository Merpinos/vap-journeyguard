import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.journeyguard.config import settings
from app.journeyguard.deps.public_deployment import PublicDeploymentGuard
from app.journeyguard.routes.appointments import router as appointments_router
from app.journeyguard.routes.console import router as console_router
from app.journeyguard.routes.dashboard import router as dashboard_router
from app.journeyguard.routes.escalations import router as escalations_router
from app.journeyguard.routes.front_desk import router as front_desk_router
from app.journeyguard.routes.journeys import router as journeys_router
from app.journeyguard.routes.recovery import router as recovery_router
from app.journeyguard.routes.reports import router as reports_router
from app.journeyguard.routes.simulation import router as simulation_router
from app.journeyguard.routes.voice import router as voice_router
from app.journeyguard.routes.telephony import router as telephony_router
from app.journeyguard.routes.web_call import router as web_call_router
from app.journeyguard.routes.webhooks import router as webhooks_router
from app.journeyguard.routes.ws import router as ws_router
from app.journeyguard.schemas.errors import JGError, jg_error_handler
from app.mock_hospital.routes import router as mock_hospital_router


@asynccontextmanager
async def _lifespan(app: FastAPI):
    warm_task = None
    if settings.JG_ENABLED:
        from app.journeyguard.routes.voice import get_orchestrator

        # Pre-compute knowledge-base embeddings so the first caller question is not slowed down.
        warm_task = asyncio.create_task(get_orchestrator().kb.warm())
    if settings.JG_ENV == "demo":
        from app.mock_hospital.seed import ensure_rolling_slots

        try:
            # Seeded slots have fixed dates; keep the next week bookable for whoever runs the demo.
            await asyncio.wait_for(ensure_rolling_slots(), timeout=10.0)
        except Exception:
            pass
    yield
    if warm_task is not None and not warm_task.done():
        warm_task.cancel()
    from app.journeyguard.services import desk_alerts

    try:
        # A desk phone alert still being sent should not be lost to a restart.
        await asyncio.wait_for(desk_alerts.drain(), timeout=5.0)
    except Exception:
        pass


async def _check_dependencies() -> dict[str, bool]:
    from app.journeyguard.deps.services import get_queue, get_uow_factory

    async def _db() -> bool:
        async with get_uow_factory()() as uow:
            await uow.session.execute(text("SELECT 1"))
        return True

    async def _redis() -> bool:
        r = await get_queue()._get_redis()
        return bool(r is not None and await r.ping())

    results: dict[str, bool] = {}
    for name, probe in (("database", _db), ("redis", _redis)):
        try:
            results[name] = await asyncio.wait_for(probe(), timeout=2.0)
        except Exception:
            results[name] = False
    return results


def _voice_logs() -> None:
    """Show the voice agent's own INFO logs (speech-to-text segments, turn-taking decisions, phone capture outcomes,
    sessions restored) next to uvicorn's. They carry no phone numbers or caller words: see each log call."""
    voice = logging.getLogger("app.voice_agent")
    if voice.level == logging.NOTSET:
        voice.setLevel(logging.INFO)
    if not logging.getLogger().handlers and not voice.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s %(message)s"))
        voice.addHandler(handler)
        voice.propagate = False


def create_app() -> FastAPI:
    _voice_logs()
    app = FastAPI(title="VAP JourneyGuard API", version="1.0.0", lifespan=_lifespan)
    app.add_middleware(PublicDeploymentGuard)
    hosted_origins = [o.strip().rstrip("/") for o in settings.CORS_ORIGINS.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000", *hosted_origins],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(JGError, jg_error_handler)

    # Mock hospital routes (demo/dev)
    app.include_router(mock_hospital_router)

    # JourneyGuard routes behind JG_ENABLED feature flag (Section 18)
    if settings.JG_ENABLED:
        app.include_router(journeys_router)
        app.include_router(front_desk_router)
        app.include_router(appointments_router)
        app.include_router(recovery_router)
        app.include_router(escalations_router)
        app.include_router(reports_router)
        app.include_router(simulation_router)
        app.include_router(voice_router)
        app.include_router(webhooks_router)
        app.include_router(dashboard_router)
        app.include_router(console_router)
        app.include_router(ws_router)
        app.include_router(telephony_router)
        app.include_router(web_call_router)

    @app.get("/health")
    async def health() -> JSONResponse:
        deps = await _check_dependencies()
        ok = all(deps.values())
        return JSONResponse(
            {"ok": ok, "jg_enabled": settings.JG_ENABLED, **deps},
            status_code=200 if ok else 503,
        )

    return app


app = create_app()
