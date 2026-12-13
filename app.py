import os

from fastapi import FastAPI

from api.bouldering_cors import BoulderingCORS, parse_origins
from api.bouldering_routes import lifespan
from api.bouldering_routes import router as bouldering_router
from api.routes import router


def create_app() -> FastAPI:
    application = FastAPI(lifespan=lifespan)
    origins = parse_origins(os.getenv("BOULDERING_CORS_ORIGINS", ""))
    if origins:
        application.add_middleware(BoulderingCORS, origins=origins)
    application.include_router(router)
    application.include_router(bouldering_router)
    return application


app = create_app()
