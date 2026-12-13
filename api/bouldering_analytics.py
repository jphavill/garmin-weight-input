"""Local analytics and review. Mounted inside the authenticated bouldering router."""

import re
from datetime import date
from typing import Annotated, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError

from models import bouldering_schemas as schemas
from services.bouldering import analytics as a
from services.bouldering import review

router = APIRouter()


def connection(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    engine = request.app.state.bouldering
    if engine is None:
        raise HTTPException(503, "Bouldering storage unavailable")
    try:
        with engine.connect() as conn:
            yield conn
    except OperationalError as exc:
        raise HTTPException(503, "Check database availability and migrations") from exc


def timezone_info(timezone: Annotated[str, Query(max_length=100)] = "America/Halifax"):
    try:
        return ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, "Expected an IANA timezone") from exc


def grade_index(value):
    if not re.fullmatch(r"V(B|0|[1-9][0-9]?)", value):
        raise HTTPException(422, "Expected V grades such as V0,V4,V5")
    return 0 if value == "VB" else int(value[1:])


Zone = Annotated[ZoneInfo, Depends(timezone_info)]
DB = Annotated[Connection, Depends(connection)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=2**63 - 1)]
Identifier = Annotated[int, Path(gt=0, le=2**63 - 1)]


def grade_filter(grades: Annotated[str | None, Query(max_length=400)] = None):
    return (
        tuple(sorted({grade_index(v.strip()) for v in grades.split(",")}))
        if grades is not None
        else ()
    )


Grades = Annotated[tuple[int, ...], Depends(grade_filter)]


def filters(
    zone: Zone,
    indices: Grades,
    start_date: date | None = None,
    end_date: date | None = None,
    outcome: a.Outcome = "all",
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "start_date must not be after end_date")
    for day in (start_date, end_date):
        if day and not 1900 <= day.year <= 2100:
            raise HTTPException(422, "Expected dates in 1900–2100")
    return a.Filters(zone, start_date, end_date, indices, outcome)


Filters = Annotated[a.Filters, Depends(filters)]


def example(value):
    return {200: {"content": {"application/json": {"example": value}}}}


COUNTS = {
    "totalAttempts": 1,
    "completedClimbs": 1,
    "failedClimbs": 0,
    "sendRate": 1,
    "activeDurationSeconds": 25,
    "highestCompletedGrade": "V4",
    "highestCompletedGradeIndex": 4,
    "averageCompletedGrade": 4,
}
SESSION = {
    "activityId": 123,
    "startTime": "2026-11-01T12:00:00-04:00",
    "durationSeconds": 120,
}
MONTH = {"period": "2026-11", "startDate": "2026-11-01"}
ISSUE = {
    "issueId": 1,
    "activityId": 123,
    "splitIndex": 0,
    "source": "typed_splits",
    "fieldPath": "splits[0].status",
    "reason": "Missing status",
}


@router.get(
    "/sessions",
    response_model=schemas.Sessions,
    response_model_exclude_none=True,
    responses=example({"total": 1, "items": [{**SESSION, **COUNTS}]}),
)
def list_sessions(db: DB, f: Filters, limit: Limit = 50, offset: Offset = 0):
    """List matching ready sessions, newest first. Counts reflect selected attempts."""
    return a.session_list(a.grouped_rows(db, f), f, limit, offset)


@router.get(
    "/sessions/{activity_id}",
    response_model=schemas.Detail,
    response_model_exclude_none=True,
    responses=example(
        {
            **SESSION,
            "date": "2026-11-01",
            "summary": COUNTS,
            "climbs": [
                {
                    "sequence": 1,
                    "splitIndex": 0,
                    "grade": "V4",
                    "gradeIndex": 4,
                    "gradeRaw": "V4",
                    "gradeSystem": "VERMIN",
                    "durationSeconds": 25,
                    "outcome": "completed",
                }
            ],
        }
    ),
)
def session(db: DB, activity_id: Identifier, zone: Zone, include_climbs: bool = True):
    """Return a complete session in original climb order, excluding rests."""
    detail = a.session_detail(db, activity_id, zone, include_climbs)
    if detail is None:
        raise HTTPException(404, "Session unavailable")
    return detail


@router.get(
    "/summary",
    response_model=schemas.Summary,
    response_model_exclude_none=True,
    responses=example(
        {
            **COUNTS,
            "totalSessions": 1,
            "averageAttemptsPerSession": 1,
            "totalDurationSeconds": 120,
        }
    ),
)
def summary(db: DB, f: Filters):
    """Count full elapsed time once per matching session. Send rates precede outcome filtering."""
    return a.Stats(a.grouped_rows(db, f), f.outcome).summary()


@router.get(
    "/trends",
    response_model=schemas.Trends,
    response_model_exclude_none=True,
    responses=example(
        {
            "granularity": "month",
            "buckets": [
                {
                    **MONTH,
                    **COUNTS,
                    "sessionCount": 1,
                    "durationSeconds": 120,
                    "completedByGrade": {"V4": 1},
                    "failedByGrade": {"V4": 0},
                }
            ],
        }
    ),
)
def trends(db: DB, f: Filters, granularity: a.Granularity = "month"):
    """Group by session start. ISO weeks start on Monday. Empty periods have zero counts."""
    return a.bucket_series(a.grouped_rows(db, f), f, granularity)


@router.get(
    "/grade-distribution",
    response_model=schemas.Distribution,
    responses=example(
        {
            "grades": [
                {
                    "grade": "V4",
                    "gradeIndex": 4,
                    "completed": 1,
                    "failed": 0,
                    "totalAttempts": 1,
                    "sendRate": 1,
                }
            ]
        }
    ),
)
def distribution(db: DB, f: Filters):
    """Return counts by grade, with send rates calculated before outcome filtering."""
    return {"grades": a.Stats(a.grouped_rows(db, f), f.outcome).distribution()}


@router.get(
    "/grade-progression",
    response_model=schemas.Progression,
    response_model_exclude_none=True,
    responses=example(
        {
            "granularity": "month",
            "minGrade": "V5",
            "buckets": [
                {
                    **MONTH,
                    "completedClimbs": 1,
                    "completedAtOrAbove": 0,
                    "highestCompletedGrade": "V4",
                    "highestCompletedGradeIndex": 4,
                    "averageCompletedGrade": 4,
                    "medianGrade": 4,
                    "p75Grade": 4,
                    "p90Grade": 4,
                }
            ],
        }
    ),
)
def progression(
    db: DB, f: Filters, granularity: a.Granularity = "month", min_grade: str = "V5"
):
    """Use completed grades only, including repeats. P75 and P90 use nearest rank."""
    threshold = grade_index(min_grade)
    return a.bucket_series(a.grouped_rows(db, f), f, granularity, threshold)


@router.get(
    "/review",
    response_model=schemas.Review,
    response_model_exclude_none=True,
    responses=example({"total": 1, "items": [ISSUE]}),
)
def review_queue(
    db: DB,
    limit: Limit = 50,
    offset: Offset = 0,
    activity_id: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
):
    """List unresolved parsing issues. Raw source documents require an issue lookup."""
    return review.queue(db, limit, offset, activity_id)


@router.get(
    "/review/{issue_id}",
    response_model=schemas.Evidence,
    response_model_exclude_none=True,
    responses=example(
        {**ISSUE, "rawAvailable": True, "raw": {"splits": [{"messageIndex": 0}]}}
    ),
)
def review_issue(db: DB, issue_id: Identifier):
    """Inspect the archived Garmin document that produced this issue."""
    result = review.evidence(db, issue_id)
    if result is None:
        raise HTTPException(404, "Unknown review issue")
    return result


@router.get(
    "/calendar",
    response_model=schemas.Calendar,
    responses=example(
        {
            "year": 2026,
            "metric": "completed_climbs",
            "days": [
                {"date": "2026-01-01", "value": 0},
                {"date": "2026-01-02", "value": 24},
            ],
        }
    ),
)
def calendar(
    db: DB,
    zone: Zone,
    indices: Grades,
    year: Annotated[int, Query(ge=1900, le=2100)],
    metric: a.CalendarMetric = "completed_climbs",
    outcome: a.Outcome = "all",
):
    """Return all 365 or 366 local dates, including days without matching climbs. Example shortened."""
    return a.calendar(db, year, metric, zone, indices, outcome)


def metric_names(model):
    dimensions = {"period", "start_date", "grade", "grade_index"}
    return [
        field.alias
        for name, field in model.model_fields.items()
        if name not in dimensions
    ]


OPTIONS = {
    "gradeScales": ["VERMIN"],
    "filters": [
        "start_date",
        "end_date",
        "timezone",
        "grades",
        "outcome",
        "granularity",
        "min_grade",
        "year",
        "metric",
    ],
    "outcomes": list(get_args(a.Outcome)),
    "granularities": list(get_args(a.Granularity)),
    "calendarMetrics": list(get_args(a.CalendarMetric)),
    "metrics": {
        "summary": metric_names(schemas.Summary),
        "trends": metric_names(schemas.Trend),
        "gradeDistribution": metric_names(schemas.Grade),
        "gradeProgression": metric_names(schemas.Progress),
    },
}


@router.get(
    "/metadata",
    response_model=schemas.Metadata,
    response_model_exclude_none=True,
    responses=example(
        {
            "timezone": "America/Halifax",
            "history": {
                "sessionCount": 0,
                "totalAttempts": 0,
                "attemptsWithGrades": 0,
                "attemptsWithOutcomes": 0,
                "attemptsWithStartTime": 0,
                "reviewIssueCount": 0,
            },
            "sync": {"status": "idle"},
            **OPTIONS,
            "observedGradeScales": [],
            "grades": [],
            "capabilities": {
                "hasGrades": False,
                "hasAttempts": False,
                "hasOutcomes": False,
                "hasClimbStartTimes": False,
            },
        }
    ),
)
def metadata(db: DB, zone: Zone):
    """Report supported options, observed fields in ready sessions, local history and sync freshness."""
    return {**OPTIONS, **a.metadata(db, zone)}
