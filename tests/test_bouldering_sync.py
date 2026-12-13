from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from garminconnect.exceptions import GarminConnectTooManyRequestsError
from sqlalchemy import func, select

from app import app
from models.bouldering_db import climbs, sessions
from services.bouldering import jobs, sync_service

URL = "/api/v1/bouldering/sync"
DAY = {"start_date": "2026-11-01", "end_date": "2026-11-01"}
NOW = datetime(2026, 12, 12, 15, tzinfo=UTC)


def listing(i):
    return {"activityId": i, "activityType": {"typeKey": "bouldering"}}


@pytest.fixture
def garmin(monkeypatch, docs, tmp_path):
    mock = Mock()
    mock.connectapi.side_effect = lambda path, params: (
        mock.connectapi.return_value if params["start"] == "0" else []
    )
    mock.connectapi.return_value = [listing(1)]
    mock.get_activity.side_effect = lambda key: {
        **docs["activity"],
        "activityId": int(key),
    }
    mock.get_activity_typed_splits.side_effect = lambda key: {
        **docs["typed_splits"],
        "activityId": int(key),
    }
    mock.get_activity_split_summaries.side_effect = lambda key: {
        **docs["split_summaries"],
        "activityId": int(key),
    }
    mock.get_activity_splits.return_value = {}
    monkeypatch.setattr(sync_service, "get_garmin_client", lambda: mock)
    monkeypatch.setattr(sync_service, "DATA", tmp_path)
    monkeypatch.setattr(sync_service.time, "sleep", lambda _: None)
    monkeypatch.setattr(jobs, "now", lambda: NOW)
    monkeypatch.setattr(sync_service, "now", lambda: NOW)
    return mock


@pytest.fixture
def client(tmp_path, monkeypatch, garmin):
    monkeypatch.setenv("BOULDERING_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("BOULDERING_AUTO_SYNC", "false")
    command.upgrade(Config("alembic.ini"), "head")
    with TestClient(app) as client:
        yield client


def sync(client, **opts):
    response = client.post(URL, json=opts)
    assert response.status_code == 202
    return client.get(
        URL + "/status", params={"job_id": response.json()["jobId"]}
    ).json()


def test_api(client):
    assert client.get(URL + "/status").json() == {"status": "idle"}
    assert client.get(URL + "/status?job_id=99").status_code == 404
    assert client.post(URL, json={"mode": "force"}).status_code == 422
    assert (
        client.post(
            URL, json={"mode": "full", **DAY, "end_date": "2020-01-01"}
        ).status_code
        == 422
    )
    assert client.get("/health").status_code == 200


def test_incremental_force_and_raw_archive(client, garmin, docs, tmp_path):
    result = sync(client)
    assert result["status"] == "success"
    assert result["imported"] == 1
    assert (
        len(list((tmp_path / "bouldering" / result["archive"] / "1").glob("*.json")))
        == 5
    )
    assert garmin.connectapi.call_args.kwargs["params"] == {
        "startDate": "2026-11-13",
        "endDate": "2026-12-12",
        "start": "20",
        "limit": "20",
    }
    assert sync(client)["skipped"] == 1
    assert garmin.connectapi.call_args.kwargs["params"]["startDate"] == "2026-12-06"
    assert garmin.get_activity.call_count == 1
    docs["typed_splits"]["splits"][0]["gradeValue"]["valueKey"] = "V5"
    assert sync(client, mode="force", **DAY)["imported"] == 1
    with app.state.bouldering.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(climbs)) == 15
        assert (
            conn.scalar(select(climbs.c.grade_index).where(climbs.c.split_index == 0))
            == 5
        )


def test_partial_and_resume(client, garmin):
    garmin.connectapi.return_value = [listing(1), listing(2)]
    original = garmin.get_activity.side_effect
    garmin.get_activity.side_effect = [ValueError("sensitive"), original("2")]
    result = sync(client)
    assert result["status"] == "partial"
    assert result["imported"] == result["failed"] == 1
    assert "sensitive" not in str(result)
    garmin.get_activity.side_effect = original
    resumed = sync(client)
    assert resumed["imported"] == resumed["skipped"] == 1
    assert resumed["startDate"] == result["startDate"]


def test_throttle(client, garmin):
    garmin.get_activity.side_effect = GarminConnectTooManyRequestsError("secret")
    result = sync(client)
    assert result["status"] == "rate_limited"
    assert result["retryAfter"] == (NOW + timedelta(hours=6)).isoformat()
    assert "secret" not in str(result)
    assert client.post(URL).status_code == 429
    garmin.get_activity.assert_called_once()


def test_retry_windows(client, garmin):
    garmin.connectapi.side_effect = [TimeoutError(), [], [], []]
    result = sync(
        client, mode="backfill", start_date="2026-01-01", end_date="2026-03-02"
    )
    assert result["windowsCompleted"] == 3
    assert [
        (p["startDate"], p["endDate"])
        for p in (c.kwargs["params"] for c in garmin.connectapi.call_args_list)
    ] == [
        ("2026-01-01", "2026-01-30"),
        ("2026-01-01", "2026-01-30"),
        ("2026-01-31", "2026-03-01"),
        ("2026-03-02", "2026-03-02"),
    ]


def test_full_refresh_only(client, garmin):
    sync(client)
    garmin.connectapi.return_value = []
    assert sync(client, mode="force", **DAY)["missing"] == 0
    assert sync(client, mode="full", **DAY)["missing"] == 1
    with app.state.bouldering.connect() as conn:
        assert conn.scalar(select(sessions.c.sync_status)) == "missing"
        assert conn.scalar(select(func.count()).select_from(climbs)) == 15


def test_schedule_and_overlap(client, monkeypatch):
    engine = app.state.bouldering
    req = jobs.SyncRequest()
    job = jobs.reserve(engine, req, scheduled=True)
    assert client.post(URL).status_code == 409
    sync_service.run_job(engine, job)
    assert jobs.reserve(engine, req, scheduled=True) is None
    monkeypatch.setattr(jobs, "now", lambda: NOW + timedelta(hours=6))
    assert jobs.reserve(engine, req, scheduled=True) > job


def test_backfill_checkpoint(client, garmin):
    opts = {"mode": "backfill", "start_date": "2026-01-01", "end_date": "2026-02-01"}
    garmin.connectapi.side_effect = [[], ValueError("private"), []]
    first = sync(client, **opts)
    assert first["status"] == "failed"
    assert first["completedThrough"] == "2026-01-30"
    second = sync(client, **opts)
    assert second["resumeDate"] == "2026-01-31"
    assert second["status"] == "success"
    assert garmin.connectapi.call_count == 3


def test_no_reconciliation_on_partial_full(client, garmin, docs):
    sync(client)
    garmin.connectapi.return_value = [listing(2)]
    docs["typed_splits"]["splits"][0].pop("gradeValue")
    result = sync(client, mode="full", **DAY)
    assert result["status"] == "partial"
    assert result["errors"] == [{"activityId": 2, "reason": "review"}]
    with app.state.bouldering.connect() as conn:
        assert (
            conn.scalar(
                select(sessions.c.sync_status).where(sessions.c.activity_id == 1)
            )
            == "ready"
        )


def test_recover_after_crash(client, monkeypatch):
    job = jobs.reserve(app.state.bouldering, jobs.SyncRequest())
    monkeypatch.setattr(jobs, "now", lambda: NOW + timedelta(minutes=31))
    assert client.get(URL + "/status").json()["status"] == "interrupted"
    assert client.post(URL).status_code == 202
    assert (
        client.get(URL + "/status", params={"job_id": job}).json()["status"]
        == "interrupted"
    )


def test_bad_listing_never_marks_missing(client, garmin):
    sync(client)
    garmin.connectapi.return_value = [listing(None)]
    assert sync(client, mode="full", **DAY)["status"] == "failed"
    with app.state.bouldering.connect() as conn:
        assert conn.scalar(select(sessions.c.sync_status)) == "ready"


def test_throttle_respects_longer_retry_delay(client, garmin):
    exc = RuntimeError("upstream")
    exc.response = Mock(status_code=429, headers={"Retry-After": "86400"})
    garmin.connectapi.side_effect = exc
    assert sync(client)["retryAfter"] == (NOW + timedelta(days=1)).isoformat()


def test_scheduled_sync_uses_garmin_client(client, garmin):
    from api.bouldering_routes import schedule

    stop = Mock()
    ticks = iter([False, True])
    stop.wait.side_effect = lambda seconds: seconds == 60 and next(ticks)
    schedule(app.state.bouldering, stop)
    assert client.get(URL + "/status").json()["status"] == "success"
    garmin.connectapi.assert_called()


@pytest.mark.parametrize("code", [401, 403, 429])
def test_native_garmin_http_errors(client, monkeypatch, code):
    from garminconnect import Garmin
    from requests import Response
    from requests.adapters import HTTPAdapter

    api = Garmin()
    monkeypatch.setattr(sync_service, "get_garmin_client", lambda: api)
    monkeypatch.setattr(api.client, "get_api_headers", lambda: {})
    refresh = Mock()
    monkeypatch.setattr(api.client, "_refresh_session", refresh)
    response = Response()
    response.status_code = code
    response.headers["Retry-After"] = "86400"
    response._content = b"{}"
    send = Mock(return_value=response)
    monkeypatch.setattr(HTTPAdapter, "send", send)

    result = sync(client, mode="backfill", **DAY)
    assert send.call_count == (2 if code == 401 else 1)
    assert refresh.call_count == int(code == 401)
    if code == 429:
        assert result["status"] == "rate_limited"
        assert result["retryAfter"] == (NOW + timedelta(days=1)).isoformat()
    else:
        assert result["status"] == "failed"
        assert "login" in result["error"]


def test_startup_without_storage(monkeypatch):
    from api import bouldering_routes

    database = Mock(side_effect=PermissionError)
    monkeypatch.setattr(bouldering_routes, "database", database)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get(URL + "/status").status_code == 503
        assert client.post(URL).status_code == 503
    database.assert_called_once_with()


@pytest.mark.parametrize("job_id", [0, -1, 2**63])
def test_invalid_job_id(client, job_id):
    assert client.get(URL + "/status", params={"job_id": job_id}).status_code == 422


@pytest.mark.parametrize("payload", [None, {}, False, ""])
def test_invalid_final_page_preserves_sessions(client, garmin, payload):
    assert sync(client)["imported"] == 1
    garmin.connectapi.side_effect = [[listing(2)], payload]
    assert sync(client, mode="full", **DAY)["status"] == "failed"
    with app.state.bouldering.connect() as conn:
        assert conn.scalar(select(sessions.c.sync_status)) == "ready"


@pytest.mark.parametrize("code, attempts", [(400, 1), (404, 1), (503, 3)])
def test_native_retry_policy(client, garmin, code, attempts):
    from garminconnect.exceptions import GarminConnectConnectionError

    garmin.connectapi.side_effect = GarminConnectConnectionError(f"API Error {code}")
    assert sync(client)["status"] == "failed"
    assert garmin.connectapi.call_count == attempts


@pytest.mark.parametrize("enabled", [True, False])
def test_scheduler_startup(monkeypatch, tmp_path, enabled):
    from api import bouldering_routes

    monkeypatch.setenv("BOULDERING_DB", str(tmp_path / "scheduler.db"))
    monkeypatch.setenv("BOULDERING_AUTO_SYNC", str(enabled))
    thread = Mock()
    monkeypatch.setattr(bouldering_routes, "Thread", thread)
    with TestClient(app):
        assert app.state.bouldering is not None
        if enabled:
            thread.return_value.start.assert_called_once_with()
        else:
            thread.assert_not_called()
