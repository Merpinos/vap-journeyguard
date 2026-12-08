from fastapi import FastAPI

from app.mock_hospital.routes import router as mock_hospital_router


def create_mock_hospital_app() -> FastAPI:
    app = FastAPI(title="VAP Mock Hospital API", version="1.0.0")
    app.include_router(mock_hospital_router)
    return app


app = create_mock_hospital_app()
