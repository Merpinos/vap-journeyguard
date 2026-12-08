from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.journeyguard.config import settings
from app.journeyguard.routes.appointments import router as appointments_router
from app.journeyguard.routes.dashboard import router as dashboard_router
from app.journeyguard.routes.escalations import router as escalations_router
from app.journeyguard.routes.journeys import router as journeys_router
from app.journeyguard.routes.recovery import router as recovery_router
from app.journeyguard.routes.reports import router as reports_router
from app.journeyguard.routes.simulation import router as simulation_router
from app.journeyguard.routes.voice import router as voice_router
from app.journeyguard.routes.webhooks import router as webhooks_router
from app.journeyguard.routes.ws import router as ws_router
from app.journeyguard.schemas.errors import JGError, jg_error_handler
from app.mock_hospital.routes import router as mock_hospital_router


def create_app() -> FastAPI:
    app = FastAPI(title="VAP JourneyGuard API", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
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
        app.include_router(appointments_router)
        app.include_router(recovery_router)
        app.include_router(escalations_router)
        app.include_router(reports_router)
        app.include_router(simulation_router)
        app.include_router(voice_router)
        app.include_router(webhooks_router)
        app.include_router(dashboard_router)
        app.include_router(ws_router)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True, "jg_enabled": settings.JG_ENABLED}

    return app


app = create_app()
