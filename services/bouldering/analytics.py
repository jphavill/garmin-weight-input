"""Read local, validated sessions. Aggregate repetitions in SQLite before bucketing."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from itertools import groupby
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, literal, select

from models.bouldering_db import climbs, issues, sessions
from services.bouldering import jobs

Granularity = Literal["day", "week", "month", "year"]
Outcome = Literal["all", "completed", "failed"]


# Garmin VB and V0 both have stored index 0. Keep the source grades intact.
analytics_grade = case(
    (climbs.c.grade_index == 0, 1), else_=climbs.c.grade_index
).label("grade_index")


@dataclass(frozen=True)
class Filters:
    zone: ZoneInfo
    start: date | None = None
    end: date | None = None
    grades: tuple[int, ...] = ()
    outcome: Outcome = "all"


def midnight(day, zone):
    return datetime.combine(day, time.min, zone).astimezone(UTC).isoformat()


def grouped_rows(conn, filters):
    s, c = sessions.c, climbs.c
    query = (
        select(
            s.activity_id,
            s.started_at,
            s.duration_seconds,
            analytics_grade,
            c.outcome,
            func.count().label("attempts"),
            func.sum(c.duration_seconds).label("active"),
        )
        .select_from(sessions.join(climbs))
        .where(s.sync_status == "ready")
    )
    if filters.start:
        query = query.where(s.started_at >= midnight(filters.start, filters.zone))
    if filters.end:
        query = query.where(
            s.started_at < midnight(filters.end + timedelta(days=1), filters.zone)
        )
    if filters.grades:
        query = query.where(analytics_grade.in_(filters.grades))
    query = query.group_by(s.activity_id, analytics_grade, c.outcome).order_by(
        s.started_at.desc(), s.activity_id.desc()
    )
    return conn.execute(query).all()


def rate(sent, total):
    return {"sendRate": round(sent / total, 4)} if total else {}


class Stats:
    """Keep the send-rate denominator independent of the display outcome."""

    def __init__(self, rows, outcome="all"):
        self.sessions = {}
        self.completed = Counter()
        self.failed = Counter()
        self.all_completed = Counter()
        self.all_attempts = Counter()
        self.active = 0
        for row in rows:
            grade = row.grade_index
            self.all_attempts[grade] += row.attempts
            if row.outcome == "completed":
                self.all_completed[grade] += row.attempts
            if outcome != "all" and row.outcome != outcome:
                continue
            self.sessions[row.activity_id] = row.duration_seconds
            self.active += row.active
            counts = self.completed if row.outcome == "completed" else self.failed
            counts[grade] += row.attempts

    def counts(self):
        sent = self.completed.total()
        failed = self.failed.total()
        return {
            "totalAttempts": sent + failed,
            "completedClimbs": sent,
            "failedClimbs": failed,
            "activeDurationSeconds": round(self.active, 3),
            **rate(self.all_completed.total(), self.all_attempts.total()),
            **self.grade_stats(),
        }

    def grade_stats(self):
        if not self.completed:
            return {}
        highest = max(self.completed)
        return {
            "highestCompletedGrade": f"V{highest}",
            "highestCompletedGradeIndex": highest,
            "averageCompletedGrade": round(
                sum(k * n for k, n in self.completed.items()) / self.completed.total(),
                4,
            ),
        }

    def summary(self):
        counts = self.counts()
        n = len(self.sessions)
        if n:
            counts["averageAttemptsPerSession"] = round(counts["totalAttempts"] / n, 4)
        return {
            **counts,
            "totalSessions": n,
            "totalDurationSeconds": round(sum(self.sessions.values()), 3),
        }

    def distribution(self):
        return [
            {
                "grade": f"V{g}",
                "gradeIndex": g,
                "completed": self.completed[g],
                "failed": self.failed[g],
                "totalAttempts": self.completed[g] + self.failed[g],
                **rate(self.all_completed[g], self.all_attempts[g]),
            }
            for g in sorted(self.completed.keys() | self.failed.keys())
        ]

    def progression(self, threshold):
        n = self.completed.total()
        result = {
            "completedClimbs": n,
            "completedAtOrAbove": sum(
                count for grade, count in self.completed.items() if grade >= threshold
            ),
        }
        if n:
            ordered = sorted(self.completed.elements())
            result.update(self.grade_stats())
            result.update(
                medianGrade=(ordered[(n - 1) // 2] + ordered[n // 2]) / 2,
                p75Grade=ordered[(75 * n - 1) // 100],
                p90Grade=ordered[(90 * n - 1) // 100],
            )
        return result


def local_start(row, zone):
    return datetime.fromisoformat(row.started_at).astimezone(zone)


def session_list(rows, filters, limit, offset):
    items = []
    total = 0
    for key, group in groupby(rows, key=lambda row: row.activity_id):
        entries = list(group)
        stats = Stats(entries, filters.outcome)
        if not stats.sessions:
            continue
        if offset <= total < offset + limit:
            items.append(
                {
                    "activityId": key,
                    "startTime": local_start(entries[0], filters.zone).isoformat(),
                    "durationSeconds": entries[0].duration_seconds,
                    **stats.counts(),
                }
            )
        total += 1
    return {"items": items, "total": total}


def session_detail(conn, activity_id, zone, include_climbs):
    s, c = sessions.c, climbs.c
    query = (
        select(
            s.started_at,
            s.activity_name,
            s.duration_seconds,
            s.activity_id,
            analytics_grade,
            c.outcome,
            c.duration_seconds.label("active"),
            c.split_index,
            c.started_at.label("climb_start"),
            c.grade_raw,
            c.grade_system,
            literal(1).label("attempts"),
        )
        .select_from(sessions.join(climbs))
        .where(s.activity_id == activity_id, s.sync_status == "ready")
        .order_by(c.split_index)
    )
    rows = conn.execute(query).all()
    if not rows:
        return None
    start = local_start(rows[0], zone)
    detail = {
        "activityId": activity_id,
        "startTime": start.isoformat(),
        "date": start.date().isoformat(),
        "durationSeconds": rows[0].duration_seconds,
        "summary": Stats(rows).counts(),
    }
    if rows[0].activity_name:
        detail["activityName"] = rows[0].activity_name
    if include_climbs:
        detail["climbs"] = []
        for i, row in enumerate(rows, 1):
            climb = {
                "sequence": i,
                "splitIndex": row.split_index,
                "grade": f"V{row.grade_index}",
                "gradeIndex": row.grade_index,
                "gradeRaw": row.grade_raw,
                "gradeSystem": row.grade_system,
                "outcome": row.outcome,
                "durationSeconds": row.active,
            }
            if row.climb_start:
                climb["startTime"] = (
                    datetime.fromisoformat(row.climb_start).astimezone(zone).isoformat()
                )
            detail["climbs"].append(climb)
    return detail


def period_start(day, unit):
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit == "month":
        return day.replace(day=1)
    if unit == "year":
        return day.replace(month=1, day=1)
    return day


def advance(day, unit):
    if unit == "month":
        return (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    if unit == "year":
        return day.replace(year=day.year + 1)
    return day + timedelta(days=7 if unit == "week" else 1)


def periods(rows, filters, unit):
    groups = defaultdict(list)
    for row in rows:
        groups[period_start(local_start(row, filters.zone).date(), unit)].append(row)
    start = filters.start or min(groups, default=None)
    end = filters.end or max(groups, default=None)
    if not start or not end:
        return
    day = period_start(start, unit)
    while day <= end:
        yield day, Stats(groups.get(day, ()), filters.outcome)
        day = advance(day, unit)


def bucket_series(rows, filters, unit, threshold=None):
    buckets = []
    result = {"granularity": unit, "buckets": buckets}
    if threshold is not None:
        result["minGrade"] = f"V{threshold}"
    grades = sorted(set(filters.grades) or {r.grade_index for r in rows})
    for day, stats in periods(rows, filters, unit):
        label = day.strftime(
            {"day": "%Y-%m-%d", "week": "%G-W%V", "month": "%Y-%m", "year": "%Y"}[unit]
        )
        bucket = {"period": label, "startDate": day.isoformat()}
        if threshold is not None:
            bucket.update(stats.progression(threshold))
        else:
            bucket.update(stats.counts())
            bucket.update(
                sessionCount=len(stats.sessions),
                durationSeconds=round(sum(stats.sessions.values()), 3),
                completedByGrade={f"V{g}": stats.completed[g] for g in grades},
                failedByGrade={f"V{g}": stats.failed[g] for g in grades},
            )
        buckets.append(bucket)
    return result


CalendarMetric = Literal[
    "session_count",
    "completed_climbs",
    "failed_climbs",
    "total_attempts",
    "duration_seconds",
    "active_duration_seconds",
]


def calendar(conn, year, metric, zone, grades, outcome):
    filters = Filters(zone, date(year, 1, 1), date(year, 12, 31), grades, outcome)
    rows = grouped_rows(conn, filters)
    days = []
    for day, stats in periods(rows, filters, "day"):
        sent, failed = stats.completed.total(), stats.failed.total()
        values = {
            "session_count": len(stats.sessions),
            "completed_climbs": sent,
            "failed_climbs": failed,
            "total_attempts": sent + failed,
            "duration_seconds": round(sum(stats.sessions.values()), 3),
            "active_duration_seconds": round(stats.active, 3),
        }
        days.append({"date": day, "value": values[metric]})
    return {"year": year, "metric": metric, "days": days}


def metadata(conn, zone):
    s, c = sessions.c, climbs.c
    ready = sessions.join(climbs)
    coverage = conn.execute(
        select(
            func.min(s.started_at).label("first"),
            func.max(s.started_at).label("last"),
            func.max(s.last_synced_at).label("imported"),
            func.count(s.activity_id.distinct()).label("session_count"),
            func.count(c.id).label("attempts"),
            func.count(c.grade_index).label("graded"),
            func.count(c.outcome).label("outcomes"),
            func.count(c.started_at).label("timed"),
        )
        .select_from(ready)
        .where(s.sync_status == "ready")
    ).one()
    observed = conn.execute(
        select(c.grade_system, analytics_grade)
        .select_from(ready)
        .where(s.sync_status == "ready")
        .distinct()
    ).all()
    history = {
        "sessionCount": coverage.session_count,
        "totalAttempts": coverage.attempts,
        "attemptsWithGrades": coverage.graded,
        "attemptsWithOutcomes": coverage.outcomes,
        "attemptsWithStartTime": coverage.timed,
        "reviewIssueCount": conn.scalar(select(func.count()).select_from(issues)),
    }
    if coverage.session_count:
        history["startDate"] = (
            datetime.fromisoformat(coverage.first).astimezone(zone).date()
        )
        history["endDate"] = (
            datetime.fromisoformat(coverage.last).astimezone(zone).date()
        )
        history["lastImportedAt"] = coverage.imported
    job = jobs.job_status(jobs.latest(conn)) or {"status": "idle"}
    return {
        "timezone": zone.key,
        "history": history,
        "sync": {
            key: job[key]
            for key in (
                "status",
                "lastAttemptedSync",
                "lastSuccessfulSync",
                "updatedAt",
            )
            if key in job
        },
        "observedGradeScales": sorted({row.grade_system for row in observed}),
        "grades": [
            f"V{grade}" for grade in sorted({row.grade_index for row in observed})
        ],
        "capabilities": {
            "hasGrades": coverage.graded > 0,
            "hasAttempts": coverage.attempts > 0,
            "hasOutcomes": coverage.outcomes > 0,
            "hasClimbStartTimes": coverage.timed > 0,
        },
    }
