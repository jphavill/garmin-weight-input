"""Response contracts for bouldering analytics. Undefined statistics are omitted."""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class Response(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)


class GradeStats(Response):
    highest_completed_grade: str | None = None
    highest_completed_grade_index: int | None = None
    average_completed_grade: float | None = None


class Counts(GradeStats):
    total_attempts: int
    completed_climbs: int
    failed_climbs: int
    active_duration_seconds: float
    send_rate: float | None = None


class Summary(Counts):
    total_sessions: int
    total_duration_seconds: float
    average_attempts_per_session: float | None = None


class Session(Counts):
    activity_id: int
    start_time: datetime
    duration_seconds: float


class Sessions(Response):
    total: int
    items: list[Session]


class Climb(Response):
    sequence: int
    split_index: int
    grade: str
    grade_index: int
    grade_raw: str
    grade_system: str
    outcome: str
    duration_seconds: float
    start_time: datetime | None = None


class Detail(Response):
    activity_id: int
    activity_name: str | None = None
    start_time: datetime
    date: date
    duration_seconds: float
    summary: Counts
    climbs: list[Climb] | None = None


class Grade(Response):
    grade: str
    grade_index: int
    completed: int
    failed: int
    total_attempts: int
    send_rate: float


class Distribution(Response):
    grades: list[Grade]


class Period(Response):
    period: str
    start_date: date


class Trend(Period, Counts):
    session_count: int
    duration_seconds: float
    completed_by_grade: dict[str, int]
    failed_by_grade: dict[str, int]


class Trends(Response):
    granularity: str
    buckets: list[Trend]


class Progress(Period, GradeStats):
    completed_climbs: int
    completed_at_or_above: int
    median_grade: float | None = None
    p75_grade: int | None = None
    p90_grade: int | None = None


class Progression(Response):
    granularity: str
    min_grade: str
    buckets: list[Progress]


class Issue(Response):
    issue_id: int
    activity_id: int
    source: str
    field_path: str
    reason: str
    split_index: int | None = None
    value: Any = None


class Review(Response):
    total: int
    items: list[Issue]


class Evidence(Issue):
    raw_available: bool
    raw: Any = None


class CalendarDay(Response):
    date: date
    value: int | float


class Calendar(Response):
    year: int
    metric: str
    days: list[CalendarDay]


class History(Response):
    start_date: date | None = None
    end_date: date | None = None
    last_imported_at: datetime | None = None
    session_count: int
    total_attempts: int
    attempts_with_grades: int
    attempts_with_outcomes: int
    attempts_with_start_time: int
    review_issue_count: int


class SyncFreshness(Response):
    status: str
    last_attempted_sync: datetime | None = None
    last_successful_sync: datetime | None = None
    updated_at: datetime | None = None


class Capabilities(Response):
    has_grades: bool
    has_attempts: bool
    has_outcomes: bool
    has_climb_start_times: bool


class Metadata(Response):
    timezone: str
    history: History
    sync: SyncFreshness
    grade_scales: list[str]
    observed_grade_scales: list[str]
    grades: list[str]
    filters: list[str]
    outcomes: list[str]
    granularities: list[str]
    calendar_metrics: list[str]
    metrics: dict[str, list[str]]
    capabilities: Capabilities
