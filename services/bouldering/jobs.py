"""SQLite is the coordination point for scheduled and manual jobs."""

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import insert, select, update

from models.bouldering_db import sync_state as jobs

HALIFAX = ZoneInfo("America/Halifax")
INTERVAL = timedelta(hours=6)
LEASE = timedelta(minutes=30)


def now():
    return datetime.now(UTC)


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["incremental", "initial", "backfill", "force", "full"] = "incremental"
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_window(self):
        if self.mode in ("initial", "incremental"):
            if self.start_date or self.end_date:
                raise ValueError("Use backfill, force or full for explicit dates")
        elif not self.start_date or not self.end_date:
            raise ValueError("Both dates are required")
        elif not self.start_date <= self.end_date <= now().astimezone(HALIFAX).date():
            raise ValueError("Expected ordered dates ending no later than today")
        elif (self.end_date - self.start_date).days > 1461:
            raise ValueError("Request at most four years per job")
        return self


class Busy(Exception):
    pass


class CoolingDown(Exception):
    pass


def latest(conn, job_id=None):
    query = select(jobs).order_by(jobs.c.id.desc()).limit(1)
    if job_id is not None:
        query = query.where(jobs.c.id == job_id)
    return conn.execute(query).mappings().first()


def status(engine, job_id=None):
    with engine.connect() as conn:
        return job_status(latest(conn, job_id))


def job_status(row):
    if not row:
        return None
    state = row["status"]
    if state == "running" and row["updated_at"] < (now() - LEASE).isoformat():
        state = "interrupted"
    return {
        "jobId": row["id"],
        "status": state,
        "lastAttemptedSync": row["last_attempted_sync"],
        "lastSuccessfulSync": row["last_successful_sync"],
        "updatedAt": row["updated_at"],
        "activitiesProcessed": row["activities_processed"],
        "error": row["error_message"],
        **(row["progress"] or {}),
    }


def reserve(engine, request, *, scheduled=False):
    timestamp = now()
    today = timestamp.astimezone(HALIFAX).date()
    with engine.begin() as conn:
        # Serialize the check and insert across API processes.
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        last = latest(conn)
        if last and last["status"] == "running":
            if last["updated_at"] >= (timestamp - LEASE).isoformat():
                raise Busy(last["id"])
            conn.execute(
                update(jobs).where(jobs.c.id == last["id"]).values(status="interrupted")
            )
        if (
            last
            and (last["progress"] or {}).get("retryAfter", "") > timestamp.isoformat()
        ):
            raise CoolingDown(last["progress"]["retryAfter"])
        recent = (
            conn.execute(
                select(jobs)
                .where(
                    jobs.c.progress["mode"].as_string().in_(["incremental", "initial"])
                )
                .order_by(jobs.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        if (
            scheduled
            and recent
            and recent["last_attempted_sync"] > (timestamp - INTERVAL).isoformat()
        ):
            return None
        start = request.start_date or today - timedelta(days=29)
        if request.mode == "incremental" and recent:
            # Failed polls do not advance the cursor. Overlap to catch late uploads.
            prior = recent["progress"]
            anchor = (
                prior["endDate"]
                if recent["status"] == "success"
                else prior["startDate"]
            )
            start = min(today - timedelta(days=6), date.fromisoformat(anchor))
        progress = {
            "mode": request.mode,
            "startDate": start.isoformat(),
            "endDate": (request.end_date or today).isoformat(),
            "scheduled": scheduled,
            "imported": 0,
            "skipped": 0,
            "failed": 0,
            "missing": 0,
            "errors": [],
            "windowsCompleted": 0,
        }
        if request.mode == "backfill":
            previous = conn.scalar(
                select(jobs.c.progress)
                .where(
                    jobs.c.progress["mode"].as_string() == "backfill",
                    jobs.c.progress["startDate"].as_string() == progress["startDate"],
                    jobs.c.progress["endDate"].as_string() == progress["endDate"],
                )
                .order_by(jobs.c.id.desc())
                .limit(1)
            )
            # Only fully validated windows advance the backfill checkpoint.
            if previous and previous.get("completedThrough"):
                next_date = date.fromisoformat(
                    previous["completedThrough"]
                ) + timedelta(days=1)
                if start < next_date <= request.end_date:
                    progress["resumeDate"] = next_date.isoformat()
                    progress["completedThrough"] = previous["completedThrough"]
        return conn.execute(
            insert(jobs).values(
                status="running",
                last_attempted_sync=timestamp.isoformat(),
                updated_at=timestamp.isoformat(),
                last_successful_sync=last["last_successful_sync"] if last else None,
                activities_processed=0,
                progress=progress,
            )
        ).inserted_primary_key[0]


def checkpoint(engine, job_id, progress, state="running", error=None):
    timestamp = now().isoformat()
    values = {
        "updated_at": timestamp,
        "progress": progress,
        "status": state,
        "error_message": error,
        "activities_processed": progress["imported"]
        + progress["failed"]
        + progress["skipped"],
    }
    if state == "success":
        values["last_successful_sync"] = timestamp
    with engine.begin() as conn:
        result = conn.execute(
            update(jobs)
            .where(jobs.c.id == job_id, jobs.c.status == "running")
            .values(**values)
        )
        if not result.rowcount:
            raise Busy(job_id)
