from fastapi import FastAPI

from api.bouldering_routes import lifespan
from api.bouldering_routes import router as bouldering_router
from api.routes import router

app = FastAPI(lifespan=lifespan)
app.include_router(router)
app.include_router(bouldering_router)
