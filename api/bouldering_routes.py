"""Bouldering sync controls, independent of existing Garmin routes."""

import logging
import os
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from sqlalchemy.exc import OperationalError

from api.bouldering_analytics import router as analytics_router
from api.bouldering_cors import PREFIX
from core.database import database
from services.bouldering.jobs import Busy, CoolingDown, SyncRequest, reserve, status
from services.bouldering.sync_service import run_job

log = logging.getLogger(__name__)


def schedule(engine, stop):
    # SQLite enforces the six-hour interval across restarts and multiple workers.
    while not stop.wait(60):
        try:
            job_id = reserve(engine, SyncRequest(), scheduled=True)
            if job_id:
                run_job(engine, job_id, stop)
        except (Busy, CoolingDown):
            continue
        except Exception as exc:  # noqa: BLE001 - keep the poller alive without logging private data
            log.error("Scheduled sync failed (%s)", type(exc).__name__)


@asynccontextmanager
async def lifespan(app):
    try:
        engine = database()
    except (OSError, OperationalError) as exc:
        engine = None
        log.error("Bouldering storage unavailable (%s)", type(exc).__name__)
    app.state.bouldering = engine
    stop = Event()
    worker = None
    if engine is not None and os.getenv("BOULDERING_AUTO_SYNC", "true").lower() == "true":
        worker = Thread(
            target=schedule, args=(engine, stop), daemon=True, name="bouldering-sync"
        )
        worker.start()
    try:
        yield
    finally:
        stop.set()
        if worker:
            worker.join(timeout=1)
        if engine is not None:
            engine.dispose()


def sync_engine(request: Request):
    engine = request.app.state.bouldering
    if engine is None:
        raise HTTPException(503, "Bouldering storage unavailable")
    return engine


router = APIRouter(prefix=PREFIX, tags=["Bouldering"])


@router.post("/sync", status_code=202)
def start_sync(
    request: Request, background: BackgroundTasks, options: SyncRequest | None = None
):
    engine = sync_engine(request)
    try:
        job_id = reserve(engine, options or SyncRequest())
    except Busy as exc:
        raise HTTPException(
            409, {"jobId": exc.args[0], "message": "Sync already running"}
        ) from exc
    except CoolingDown as exc:
        raise HTTPException(429, {"retryAfter": exc.args[0]}) from exc
    except OperationalError as exc:
        raise HTTPException(503, "Check database availability and migrations") from exc
    background.add_task(run_job, engine, job_id)
    return {"jobId": job_id, "status": "running"}


@router.get("/sync/status")
def sync_status(request: Request, job_id: int | None = Query(None, gt=0, le=2**63 - 1)):
    try:
        result = status(sync_engine(request), job_id)
    except OperationalError as exc:
        raise HTTPException(503, "Check database availability and migrations") from exc
    if result is None and job_id is not None:
        raise HTTPException(404, "Unknown sync job")
    return result or {"status": "idle"}


router.include_router(analytics_router)
