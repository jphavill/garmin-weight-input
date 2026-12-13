"""Validate Garmin documents before replacing any normalized records."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isclose
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from services.activity_rules import extract_activity_type_key

OUTCOMES = {"CLIMB_COMPLETED": "completed", "CLIMB_ATTEMPTED": "failed"}
DURATION_TOLERANCE = 0.1


class Grade(BaseModel):
    valueKey: str = Field(pattern=r"^V(B|0|[1-9][0-9]?)$")
    scale: Literal["VERMIN"]


class Timed(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    startTimeGMT: str | None = None

    @field_validator("startTimeGMT")
    @classmethod
    def utc_time(cls, value):
        if not value or "T" not in value:
            raise ValueError("Expected Garmin GMT timestamp")
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()


class Summary(Timed):
    startTimeGMT: str
    elapsedDuration: float = Field(gt=0)


class Attempt(Timed):
    duration: float = Field(ge=0)
    gradeValue: Grade
    status: Literal["CLIMB_COMPLETED", "CLIMB_ATTEMPTED"]


@dataclass
class Parsed:
    session: dict | None = None
    climbs: list[dict] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)

    def reject(self, source, path, reason, value=None, index=None):
        self.issues.append(
            {
                "source": source,
                "field_path": path,
                "reason": reason,
                "value": value,
                "split_index": index,
            }
        )

    def validation_errors(self, source, prefix, exc, index=None):
        for error in exc.errors():
            path = ".".join([prefix, *map(str, error["loc"])])
            value = None if error["type"] == "missing" else error.get("input")
            self.reject(source, path, error["msg"], value, index)


def parse(activity_id, documents):
    result = Parsed()
    for source, doc in documents.items():
        if not isinstance(doc, dict) or doc.get("activityId") != activity_id:
            result.reject(source, "activityId", "Expected matching activity ID")
            return result

    activity = documents["activity"]
    if extract_activity_type_key(activity) != "bouldering":
        result.reject("activity", "activityTypeDTO", "Expected bouldering activity")
        return result
    if activity.get("activityName") is not None and not isinstance(
        activity["activityName"], str
    ):
        result.reject(
            "activity", "activityName", "Expected text", activity["activityName"]
        )
        return result
    try:
        summary = Summary.model_validate(activity.get("summaryDTO"))
    except ValidationError as exc:
        result.validation_errors("activity", "summaryDTO", exc)
        return result

    rows = documents["typed_splits"].get("splits")
    if not isinstance(rows, list) or not rows:
        result.reject("typed_splits", "splits", "No typed splits")
        return result

    active_count = 0
    durations = []
    statuses = []
    for i, row in enumerate(rows):
        prefix = f"splits[{i}]"
        if (
            not isinstance(row, dict)
            or type(row.get("messageIndex")) is not int
            or row["messageIndex"] != i
        ):
            result.reject(
                "typed_splits",
                prefix + ".messageIndex",
                "Missing or unordered split",
                row,
                i,
            )
            return result
        if row.get("type") == "CLIMB_REST":
            continue
        # Older Garmin exports append a workout interval after the climb splits.
        if (
            row.get("type") == "INTERVAL_ACTIVE"
            and active_count
            and i == len(rows) - 1
            and row.get("startTimeGMT")
            and row["startTimeGMT"] == rows[0].get("startTimeGMT")
            and row.get("gradeValue") is None
            and row.get("status") is None
        ):
            continue
        if row.get("type") != "CLIMB_ACTIVE":
            result.reject(
                "typed_splits",
                prefix + ".type",
                "Unexpected split type",
                row.get("type"),
                i,
            )
            return result
        active_count += 1
        try:
            attempt = Attempt.model_validate(row)
        except ValidationError as exc:
            result.validation_errors("typed_splits", prefix, exc, i)
            # A rejected climb can still contribute to independent summary checks.
            invalid = {error["loc"][0] for error in exc.errors()}
            if "duration" not in invalid:
                durations.append(row["duration"])
            if "status" not in invalid:
                statuses.append(row["status"])
            continue
        durations.append(attempt.duration)
        statuses.append(attempt.status)
        grade = attempt.gradeValue.valueKey
        result.climbs.append(
            {
                "activity_id": activity_id,
                "split_index": i,
                "grade_raw": grade,
                "grade_system": attempt.gradeValue.scale,
                "grade_index": 0 if grade == "VB" else int(grade[1:]),
                "outcome": OUTCOMES[attempt.status],
                "duration_seconds": attempt.duration,
                "started_at": attempt.startTimeGMT,
            }
        )

    if not result.climbs:
        if not result.issues:
            result.reject("typed_splits", "splits", "No active climbs")
        return result

    actual = sum(durations)
    if actual > summary.elapsedDuration + DURATION_TOLERANCE:
        result.reject(
            "activity",
            "summaryDTO.elapsedDuration",
            f"Active climbs account for at least {actual:.3f} seconds",
            summary.elapsedDuration,
        )
        return result

    if "split_summaries" in documents:
        summaries = documents["split_summaries"].get("splitSummaries")
        active = (
            [
                s
                for s in summaries
                if isinstance(s, dict) and s.get("splitType") == "CLIMB_ACTIVE"
            ]
            if isinstance(summaries, list)
            else []
        )
        if len(active) != 1:
            result.reject(
                "split_summaries", "splitSummaries", "Expected one active summary"
            )
            return result
        expected = {"noOfSplits": active_count}
        if len(durations) == active_count:
            reported = active[0].get("duration")
            if type(reported) not in (float, int) or not isclose(
                actual, reported, abs_tol=DURATION_TOLERANCE
            ):
                result.reject(
                    "split_summaries",
                    "splitSummaries[CLIMB_ACTIVE].duration",
                    f"Expected {actual:.3f} active seconds",
                    reported,
                )
                return result
        if len(statuses) == active_count:
            completed = statuses.count("CLIMB_COMPLETED")
            expected.update(
                numClimbsCompleted=completed,
                numClimbsAttempted=active_count - completed,
            )
        for key, count in expected.items():
            if active[0].get(key, 0) != count:
                result.reject(
                    "split_summaries",
                    "splitSummaries[CLIMB_ACTIVE]." + key,
                    f"Expected {count} from typed splits",
                    active[0].get(key),
                )
                return result

    result.session = {
        "activity_id": activity_id,
        "started_at": summary.startTimeGMT,
        "duration_seconds": summary.elapsedDuration,
        "activity_name": activity.get("activityName"),
        "sync_status": "review" if result.issues else "ready",
    }
    return result
