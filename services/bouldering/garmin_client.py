"""Shared read-only adapter for the collector and future incremental sync."""

from services.activity_rules import extract_activity_type_key


def list_sessions(client, start, end):
    activities = client.get_activities_by_date(start.isoformat(), end.isoformat())
    return {
        str(row["activityId"]): row
        for row in activities
        if extract_activity_type_key(row) == "bouldering"
        and str(row.get("activityId", "")).isdecimal()
    }


def detail_sources(client):
    return (
        ("typed_splits", client.get_activity_typed_splits),
        ("activity", client.get_activity),
        ("split_summaries", client.get_activity_split_summaries),
        ("splits", client.get_activity_splits),
    )
