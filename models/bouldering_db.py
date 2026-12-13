"""UTC timestamps are stored as ISO 8601 strings with an explicit offset."""

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)

metadata = MetaData()
sessions = Table(
    "bouldering_sessions",
    metadata,
    Column("activity_id", Integer, primary_key=True),
    Column("started_at", String, nullable=False, index=True),
    Column("duration_seconds", Float, nullable=False),
    Column("activity_name", String),
    Column("garmin_updated_at", String),
    Column("last_synced_at", String, nullable=False),
    Column("sync_status", String, nullable=False),
    Column("archive", String, nullable=False),
)
climbs = Table(
    "bouldering_climbs",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "activity_id",
        ForeignKey(sessions.c.activity_id, ondelete="CASCADE"),
        nullable=False,
    ),
    Column("split_index", Integer, nullable=False),
    Column("grade_raw", String, nullable=False),
    Column("grade_system", String, nullable=False),
    Column("grade_index", Integer, nullable=False),
    Column("outcome", String, nullable=False),
    Column("duration_seconds", Float, nullable=False),
    Column("started_at", String),
    UniqueConstraint("activity_id", "split_index"),
    CheckConstraint("outcome IN ('completed', 'failed')"),
    CheckConstraint("grade_index >= 0 AND duration_seconds >= 0"),
)
issues = Table(
    "bouldering_issues",
    metadata,
    Column("id", Integer, primary_key=True),
    # A rejected activity may have no valid parent session.
    Column("activity_id", Integer, nullable=False, index=True),
    Column("archive", String, nullable=False),
    Column("split_index", Integer),
    Column("source", String, nullable=False),
    Column("field_path", String, nullable=False),
    Column("reason", String, nullable=False),
    Column("value", JSON),
)
sync_state = Table(
    "garmin_sync_state",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("last_successful_sync", String),
    Column("last_attempted_sync", String, nullable=False),
    Column("status", String, nullable=False),
    Column("activities_processed", Integer, nullable=False),
    Column("error_message", String),
    Column("progress", JSON),
    Column("updated_at", String),
)
