"""One sequential, read-only Garmin worker. Never hold SQLite open over HTTP."""

import json
import re
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

from garminconnect.exceptions import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)
from requests.exceptions import RequestException
from sqlalchemy import select, update

from auth.garmin_auth import get_garmin_client
from core.database import DATA
from core.errors import GarminAuthError
from models.bouldering_db import sessions
from services.bouldering.garmin_client import detail_sources, list_sessions
from services.bouldering.jobs import HALIFAX, INTERVAL, Busy, checkpoint, latest, now
from services.bouldering.repository import import_activity


class Throttled(Exception):
    def __init__(self, response):
        self.until = now() + INTERVAL
        value = getattr(response, "headers", {}).get("Retry-After")
        if not isinstance(value, str):
            return
        try:
            requested = (
                now() + timedelta(seconds=int(value))
                if value.isdecimal()
                else parsedate_to_datetime(value)
            )
            self.until = max(self.until, requested.astimezone(UTC))
        except (ValueError, TypeError, OverflowError):
            return


class Interrupted(Exception):
    pass


def pause(seconds, stop):
    if stop is None:
        time.sleep(seconds)
    elif stop.wait(seconds):
        raise Interrupted


class Unauthorized(Exception):
    pass


def preserve_throttle_headers(client):
    # garminconnect 0.3.2 discards the response when building API errors.
    # Attach a requests hook only to this worker's fresh API sessions.
    fresh_session = client.client._fresh_api_session

    def check_response(response, **kwargs):
        if response.status_code == 429:
            raise Throttled(response)

    def session_with_hook():
        session = fresh_session()
        session.hooks["response"].append(check_response)
        return session

    client.client._fresh_api_session = session_with_hook


def call(fetch, *args):
    for attempt in range(3):
        try:
            return fetch(*args)
        except Exception as exc:
            status_code = None
            cause = exc
            while cause:
                if isinstance(cause, Throttled):
                    raise cause from None
                code = getattr(getattr(cause, "response", None), "status_code", None)
                # The native client retries 401 once after refreshing tokens.
                # A remaining HTTP failure is wrapped as "API Error <status>".
                if isinstance(cause, GarminConnectConnectionError) and not code:
                    match = re.match(r"API Error (\d{3})\b", str(cause))
                    if match:
                        code = int(match[1])
                status_code = status_code or code
                if code == 429:
                    raise Throttled(getattr(cause, "response", None)) from exc
                if isinstance(cause, GarminConnectTooManyRequestsError):
                    raise Throttled(getattr(cause, "response", None)) from exc
                if code in (401, 403):
                    raise Unauthorized from exc
                cause = cause.__cause__
            # Prefer the captured response over a wrapper's text-only status.
            if not status_code and re.search(r"\b429\b", str(exc)):
                raise Throttled(None) from exc
            if isinstance(exc, (GarminAuthError, GarminConnectAuthenticationError)):
                raise Unauthorized from exc
            transient = (
                status_code in (408, 500, 502, 503, 504)
                if status_code
                else isinstance(
                    exc,
                    (
                        RequestException,
                        TimeoutError,
                        ConnectionError,
                        GarminConnectConnectionError,
                    ),
                )
            )
            if not transient or attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))


def download(client, run, key, row, stop):
    folder = run / key
    folder.mkdir()
    (folder / "listing.json").write_text(json.dumps(row))
    for name, fetch in detail_sources(client):
        pause(2, stop)
        payload = call(fetch, key)
        (folder / f"{name}.json").write_text(json.dumps(payload))
    return folder


def mark_missing(engine, start, end, seen):
    """Only deliberate full refreshes can mark missing sessions. Keep raw data and rows."""
    lower = datetime.combine(start, datetime.min.time(), HALIFAX).astimezone(UTC)
    upper = datetime.combine(
        end + timedelta(days=1), datetime.min.time(), HALIFAX
    ).astimezone(UTC)
    with engine.begin() as conn:
        return conn.execute(
            update(sessions)
            .where(
                sessions.c.started_at >= lower.isoformat(),
                sessions.c.started_at < upper.isoformat(),
                sessions.c.activity_id.not_in(seen),
            )
            .values(sync_status="missing")
        ).rowcount


def process(engine, job_id, progress, stop):
    client = call(get_garmin_client)
    preserve_throttle_headers(client)
    root = DATA / "bouldering"
    root.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=root, prefix=f"sync-{job_id}-"))
    progress["archive"] = run.name
    first = date.fromisoformat(progress.get("resumeDate", progress["startDate"]))
    end = date.fromisoformat(progress["endDate"])
    seen = set()
    with engine.connect() as conn:
        ready = set(
            conn.scalars(
                select(sessions.c.activity_id).where(sessions.c.sync_status == "ready")
            )
        )
    while first <= end:
        last = min(end, first + timedelta(days=29))
        progress.pop("windowSize", None)
        progress["windowStart"] = first.isoformat()
        progress["windowEnd"] = last.isoformat()
        checkpoint(engine, job_id, progress)
        listing = call(list_sessions, client, first, last)
        progress["windowSize"] = len(listing)
        for key, row in listing.items():
            activity_id = int(key)
            if activity_id in seen:
                continue
            seen.add(activity_id)
            if progress["mode"] not in ("force", "full") and activity_id in ready:
                progress["skipped"] += 1
                continue
            progress["activityId"] = activity_id
            checkpoint(engine, job_id, progress)
            try:
                folder = download(client, run, key, row, stop)
                checkpoint(engine, job_id, progress)
                result = import_activity(engine, folder)
            except (Throttled, Unauthorized, Busy, Interrupted):
                raise
            except Exception as exc:  # noqa: BLE001 - isolate activity failures and redact payloads
                result = type(exc).__name__
            if result == "ready":
                progress["imported"] += 1
            else:
                progress["failed"] += 1
                if len(progress["errors"]) < 50:
                    progress["errors"].append(
                        {"activityId": activity_id, "reason": result}
                    )
            del progress["activityId"]
            checkpoint(engine, job_id, progress)
        progress["windowsCompleted"] += 1
        if not progress["failed"]:
            progress["completedThrough"] = last.isoformat()
        checkpoint(engine, job_id, progress)
        first = last + timedelta(days=1)
        if first <= end:
            pause(5, stop)
    if progress["mode"] == "full" and not progress["failed"]:
        progress["missing"] = mark_missing(
            engine, date.fromisoformat(progress["startDate"]), end, seen
        )


def run_job(engine, job_id, stop=None):
    with engine.connect() as conn:
        progress = latest(conn, job_id)["progress"]
    try:
        process(engine, job_id, progress, stop)
    except Busy:
        return
    except Interrupted:
        checkpoint(engine, job_id, progress, "interrupted", "Server stopping")
    except Throttled as exc:
        progress["retryAfter"] = exc.until.isoformat()
        checkpoint(
            engine, job_id, progress, "rate_limited", "Garmin rate limit reached"
        )
    except Unauthorized:
        checkpoint(
            engine, job_id, progress, "failed", "Check Garmin login and token store"
        )
    except Exception as exc:  # noqa: BLE001 - never expose credentials or raw responses via status
        checkpoint(engine, job_id, progress, "failed", type(exc).__name__)
    else:
        checkpoint(
            engine, job_id, progress, "partial" if progress["failed"] else "success"
        )
