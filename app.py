import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from api.bouldering_cors import BoulderingCORS, parse_origins
from api.bouldering_routes import lifespan
from api.bouldering_routes import router as bouldering_router
from api.routes import router

DASHBOARD = Path(__file__).parent / "frontend/dist/frontend/browser"


def create_app() -> FastAPI:
    application = FastAPI(lifespan=lifespan)
    origins = parse_origins(os.getenv("BOULDERING_CORS_ORIGINS", ""))
    if origins:
        application.add_middleware(BoulderingCORS, origins=origins)
    application.include_router(router)
    application.include_router(bouldering_router)
    if DASHBOARD.is_dir():
        application.mount("/analytics", StaticFiles(directory=DASHBOARD, html=True))
    return application


app = create_app()
