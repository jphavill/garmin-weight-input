import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert

from app import app
from models.bouldering_db import climbs, issues, metadata, sessions
from services.bouldering import review

BASE = "/api/v1/bouldering"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("BOULDERING_DB", str(tmp_path / "analytics.db"))
    monkeypatch.setenv("BOULDERING_AUTO_SYNC", "false")
    monkeypatch.setattr(review, "DATA", tmp_path)
    with TestClient(app) as client:
        engine = app.state.bouldering
        metadata.create_all(engine)
        with engine.begin() as conn:
            # Halifax Dec 31, Jan 1 (same ISO week), Jan 11 (new week).
            for key, start, state in [
                (1, "2020-01-01T03:59:59+00:00", "ready"),
                (2, "2020-01-01T04:00:00+00:00", "ready"),
                (3, "2020-01-11T12:00:00+00:00", "ready"),
                (4, "2020-01-12T12:00:00+00:00", "review"),
                (5, "2020-01-13T12:00:00+00:00", "missing"),
            ]:
                conn.execute(
                    insert(sessions).values(
                        activity_id=key,
                        started_at=start,
                        duration_seconds=100,
                        sync_status=state,
                        last_synced_at=start,
                        archive=f"run/{key}",
                    )
                )
                attempts = {1: [0, 4, 4, 6, -6], 2: [2, 4, -4], 3: [-5]}.get(key, [9])
                for i, g in enumerate(attempts):
                    conn.execute(
                        insert(climbs).values(
                            activity_id=key,
                            split_index=2 * i,
                            outcome="completed" if g >= 0 else "failed",
                            grade_raw=f"V{abs(g)}" if g else "VB",
                            grade_index=abs(g),
                            grade_system="VERMIN",
                            duration_seconds=2.3,
                        )
                    )
        yield client


def get(client, path, **params):
    response = client.get(f"{BASE}/{path}", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return response.json()


def test_sessions(client):
    items = get(client, "sessions", offset=1, limit=1)
    assert items["total"] == 3
    assert [i["activityId"] for i in items["items"]] == [2]
    first = get(client, "sessions/1")
    assert first["date"] == "2019-12-31"
    assert first["summary"]["totalAttempts"] == 5
    assert [c["sequence"] for c in first["climbs"]] == [1, 2, 3, 4, 5]
    assert [c["splitIndex"] for c in first["climbs"]] == [0, 2, 4, 6, 8]
    assert first["climbs"][0]["gradeRaw"] == "VB"
    assert first["climbs"][0]["grade"] == "V1"
    assert "climbs" not in get(client, "sessions/1", include_climbs=False)
    assert "highestCompletedGrade" not in get(client, "sessions/3")["summary"]
    for key in (4, 5, 999):
        assert client.get(f"{BASE}/sessions/{key}").status_code == 404


def test_summary_and_distribution(client):
    totals = get(client, "summary")
    assert totals["totalAttempts"] == 9
    assert totals["completedClimbs"] == 6
    assert totals["failedClimbs"] == 3
    assert totals["averageCompletedGrade"] == 3.5
    assert totals["averageAttemptsPerSession"] == 3
    assert totals["highestCompletedGrade"] == "V6"
    assert totals["sendRate"] == 0.6667
    assert totals["totalDurationSeconds"] == 300
    assert totals["activeDurationSeconds"] == 20.7
    grades = get(client, "grade-distribution")["grades"]
    assert sum(g["totalAttempts"] for g in grades) == 9
    assert [g["gradeIndex"] for g in grades] == [1, 2, 4, 5, 6]
    assert grades[2]["sendRate"] == 0.75
    assert grades[3]["sendRate"] == 0
    assert get(client, "summary", grades="V0,VB")["totalAttempts"] == 1


def test_beginner_grades_share_one_bucket(client):
    with app.state.bouldering.begin() as conn:
        for split, raw, index in [(10, "V0", 0), (12, "V1", 1)]:
            conn.execute(
                insert(climbs).values(
                    activity_id=1, split_index=split, grade_raw=raw,
                    grade_index=index, grade_system="VERMIN", outcome="failed",
                    duration_seconds=2,
                )
            )
    for grades in ("VB", "V0", "V1", "VB,V0,V1"):
        bucket, = get(client, "grade-distribution", grades=grades)["grades"]
        assert bucket["grade"] == "V1"
        assert bucket["totalAttempts"] == 3
        assert bucket["sendRate"] == 0.3333


def test_rates_before_outcome_filters(client):
    params = {"grades": "V4,V6", "outcome": "completed"}
    totals = get(client, "summary", **params)
    assert totals["totalAttempts"] == 4
    assert totals["sendRate"] == 0.6667
    assert totals["totalSessions"] == 2
    assert totals["totalDurationSeconds"] == 200
    assert totals["activeDurationSeconds"] == 9.2
    assert get(client, "sessions", **params)["total"] == 2
    grades = get(client, "grade-distribution", **params)["grades"]
    assert [g["sendRate"] for g in grades] == [0.75, 0.5]
    assert [g["failed"] for g in grades] == [0, 0]
    assert get(client, "trends", **params)["buckets"][0]["sendRate"] == 0.75


def test_day_bounds_timezone_and_empty_buckets(client):
    bounds = {"start_date": "2020-01-01", "end_date": "2020-01-01"}
    assert get(client, "summary", **bounds)["totalAttempts"] == 3
    assert get(client, "summary", timezone="UTC", **bounds)["totalAttempts"] == 8
    buckets = get(
        client,
        "trends",
        start_date="2019-12-31",
        end_date="2020-01-03",
        granularity="day",
    )["buckets"]
    assert [b["totalAttempts"] for b in buckets] == [5, 3, 0, 0]
    assert buckets[0]["failedByGrade"]["V6"] == 1
    assert buckets[1]["completedByGrade"]["V6"] == 0
    assert "sendRate" not in buckets[-1]
    assert get(client, "summary", grades="V12")["totalSessions"] == 0
    assert get(client, "trends", grades="V12")["buckets"] == []


@pytest.mark.parametrize(
    ("unit", "labels"),
    [
        ("week", ["2020-W01", "2020-W02"]),
        ("month", ["2019-12", "2020-01"]),
        ("year", ["2019", "2020"]),
    ],
)
def test_bucket_totals(client, unit, labels):
    buckets = get(client, "trends", granularity=unit)["buckets"]
    assert [b["period"] for b in buckets] == labels
    assert sum(b["sessionCount"] for b in buckets) == 3
    assert sum(b["durationSeconds"] for b in buckets) == 300
    assert sum(b["totalAttempts"] for b in buckets) == 9
    for b in buckets:
        assert sum(b["completedByGrade"].values()) == b["completedClimbs"]
        assert sum(b["failedByGrade"].values()) == b["failedClimbs"]


def test_progression(client):
    buckets = get(client, "grade-progression", min_grade="V4", end_date="2020-02-29")[
        "buckets"
    ]
    assert buckets[0]["completedClimbs"] == 4
    assert buckets[0]["completedAtOrAbove"] == 3
    assert buckets[0]["p75Grade"] == 4
    assert buckets[0]["p90Grade"] == 6
    assert buckets[1]["medianGrade"] == 3
    assert buckets[1]["completedAtOrAbove"] == 1
    assert buckets[2] == {
        "period": "2020-02",
        "startDate": "2020-02-01",
        "completedClimbs": 0,
        "completedAtOrAbove": 0,
    }


@pytest.mark.parametrize(
    "path",
    [
        "summary?timezone=Bad/Zone",
        "summary?grades=V-1",
        "trends?granularity=hour",
        "grade-progression?min_grade=5",
        "sessions?offset=-1",
        "sessions?limit=201",
        "summary?start_date=2020-03-02&end_date=2020-03-01",
        "summary?outcome=unknown",
    ],
)
def test_validation(client, path):
    assert client.get(f"{BASE}/{path}").status_code == 422


def test_review(client, tmp_path):
    root = tmp_path / "bouldering"
    folder = root / "run/4"
    folder.mkdir(parents=True)
    raw = {"activityId": 4, "splits": [{"status": "bad"}]}
    (folder / "typed_splits.json").write_text(json.dumps(raw))
    with app.state.bouldering.begin() as conn:
        for archive in ("run/4", "../4", "other/4", "linked/4"):
            conn.execute(
                insert(issues).values(
                    activity_id=4,
                    archive=archive,
                    split_index=0,
                    source="typed_splits",
                    field_path="splits[0].status",
                    value="bad",
                    reason="Unexpected outcome",
                )
            )
    (root / "linked").symlink_to(root / "run")
    assert get(client, "review", activity_id=1)["total"] == 0
    queue = get(client, "review", limit=1)
    assert queue["total"] == 4
    assert "raw" not in queue["items"][0]
    assert queue["items"][0]["splitIndex"] == 0
    assert get(client, "review/1")["raw"] == raw
    for key in (2, 3, 4):
        item = get(client, f"review/{key}")
        assert item["rawAvailable"] is False
        assert "raw" not in item
    assert client.get(f"{BASE}/review/999").status_code == 404


def test_openapi_examples(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path in (
        "sessions",
        "sessions/{activity_id}",
        "summary",
        "trends",
        "grade-distribution",
        "grade-progression",
        "calendar",
        "metadata",
        "review",
        "review/{issue_id}",
    ):
        route = f"{BASE}/{path}"
        spec = paths[route]["get"]
        assert not spec.get("security")
        assert spec["responses"]["200"]["content"]["application/json"]["example"]


def test_daylight_saving_and_session_start(client):
    # The Halifax spring-forward day ends at 03:00 UTC on March 9.
    from sqlalchemy import update

    with app.state.bouldering.begin() as conn:
        for key, timestamp in enumerate(
            [
                "2020-03-08T04:00:00+00:00",
                "2020-03-09T02:59:59+00:00",
                "2020-03-09T03:00:00+00:00",
            ],
            1,
        ):
            conn.execute(
                update(sessions)
                .where(sessions.c.activity_id == key)
                .values(started_at=timestamp)
            )
        conn.execute(
            update(climbs)
            .where(climbs.c.activity_id == 2)
            .values(started_at="2020-03-09T03:00:01+00:00")
        )
    stats = get(client, "summary", start_date="2020-03-08", end_date="2020-03-08")
    assert stats["totalSessions"] == 2
    assert stats["totalAttempts"] == 8
    assert stats["totalDurationSeconds"] == 200


def test_raw_invalid_json_and_missing_file(client, tmp_path):
    folder = tmp_path / "bouldering/run/4"
    folder.mkdir(parents=True)
    source = folder / "activity.json"
    source.write_text('{"bad":')
    with app.state.bouldering.begin() as conn:
        conn.execute(
            insert(issues).values(
                activity_id=4,
                archive="run/4",
                source="activity",
                field_path="$",
                reason="Invalid JSON",
            )
        )
    assert get(client, "review/1")["raw"] == '{"bad":'
    source.unlink()
    assert get(client, "review/1")["rawAvailable"] is False


@pytest.mark.parametrize(
    ("metric", "first", "eleventh"),
    [
        ("session_count", 1, 1),
        ("total_attempts", 3, 1),
        ("completed_climbs", 2, 0),
        ("failed_climbs", 1, 1),
        ("active_duration_seconds", 6.9, 2.3),
        ("duration_seconds", 100, 100),
    ],
)
def test_calendar_metrics(client, metric, first, eleventh):
    result = get(client, "calendar", year=2020, metric=metric)
    assert result["metric"] == metric
    days = result["days"]
    assert len(days) == len({d["date"] for d in days}) == 366
    assert days[0] == {"date": "2020-01-01", "value": first}
    assert days[10]["value"] == eleventh
    assert days[59] == {"date": "2020-02-29", "value": 0}
    assert days[-1] == {"date": "2020-12-31", "value": 0}
    assert sum(d["value"] for d in days) == pytest.approx(first + eleventh)


def test_calendar_timezone_and_filters(client):
    prior = get(client, "calendar", year=2019)
    assert prior["metric"] == "completed_climbs"
    assert len(prior["days"]) == 365
    assert prior["days"][-1]["value"] == 4
    utc = {"timezone": "UTC", "year": 2020}
    assert (
        get(client, "calendar", metric="session_count", **utc)["days"][0]["value"] == 2
    )
    assert (
        get(client, "calendar", metric="duration_seconds", grades="V4", **utc)["days"][
            0
        ]["value"]
        == 200
    )
    assert (
        get(
            client,
            "calendar",
            metric="total_attempts",
            grades="V4",
            outcome="failed",
            **utc,
        )["days"][0]["value"]
        == 1
    )
    assert get(client, "calendar", grades="VB", **utc)["days"][0]["value"] == 1


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"year": 2101},
        {"year": 2020, "metric": "bogus"},
        {"year": 2020, "grades": "7A"},
    ],
)
def test_calendar_validation(client, params):
    assert client.get(BASE + "/calendar", params=params).status_code == 422


def test_metadata_observed_and_supported(client):
    info = get(client, "metadata")
    assert info["timezone"] == "America/Halifax"
    assert info["sync"] == {"status": "idle"}
    assert info["history"]["startDate"] == "2019-12-31"
    assert info["history"]["endDate"] == "2020-01-11"
    assert (
        get(client, "metadata", timezone="UTC")["history"]["startDate"] == "2020-01-01"
    )
    assert info["history"]["sessionCount"] == 3
    assert (
        info["history"]["totalAttempts"] == info["history"]["attemptsWithGrades"] == 9
    )
    assert info["history"]["attemptsWithOutcomes"] == 9
    assert info["history"]["attemptsWithStartTime"] == 0
    assert info["capabilities"]["hasClimbStartTimes"] is False
    assert info["grades"] == ["V1", "V2", "V4", "V5", "V6"]
    assert info["gradeScales"] == info["observedGradeScales"] == ["VERMIN"]
    assert "grades" in info["filters"]
    assert "total_attempts" in info["calendarMetrics"]
    assert "p90Grade" in info["metrics"]["gradeProgression"]
    assert "sendRate" in info["metrics"]["summary"]


def test_metadata_preserves_sync_freshness_and_privacy(client):
    from models.bouldering_db import sync_state

    with app.state.bouldering.begin() as conn:
        conn.execute(
            insert(sync_state).values(
                status="failed",
                activities_processed=0,
                last_attempted_sync="2020-02-02T00:00:00+00:00",
                last_successful_sync="2020-02-01T00:00:00+00:00",
                progress={"archive": "sensitive"},
                error_message="sensitive",
            )
        )
        conn.execute(
            insert(issues).values(
                activity_id=4,
                archive="sensitive",
                source="activity",
                field_path="$",
                reason="sensitive",
            )
        )
    info = get(client, "metadata")
    assert info["history"]["reviewIssueCount"] == 1
    assert info["sync"] == {
        "status": "failed",
        "lastAttemptedSync": "2020-02-02T00:00:00Z",
        "lastSuccessfulSync": "2020-02-01T00:00:00Z",
    }
    assert "sensitive" not in str(info)


def test_empty_history_and_sparse_progression(client):
    from sqlalchemy import delete

    sparse = get(
        client, "grade-progression", start_date="2020-01-11", end_date="2020-03-10"
    )
    assert len(sparse["buckets"]) == 3
    for bucket in sparse["buckets"]:
        assert bucket["completedClimbs"] == 0
        assert "p90Grade" not in bucket
        assert "highestCompletedGrade" not in bucket
    with app.state.bouldering.begin() as conn:
        conn.execute(delete(sessions))
    info = get(client, "metadata")
    assert info["history"]["sessionCount"] == 0
    assert "startDate" not in info["history"]
    assert "lastImportedAt" not in info["history"]
    assert info["grades"] == info["observedGradeScales"] == []
    assert not any(info["capabilities"].values())
    assert all(d["value"] == 0 for d in get(client, "calendar", year=2026)["days"])
