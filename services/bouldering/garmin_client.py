"""Shared read-only adapter for the collector and future incremental sync."""

from services.activity_rules import extract_activity_type_key


def activity_pages(client, start, end):
    # get_activities_by_date treats any falsy payload as the end of the listing.
    # Only an empty array confirms the scan is complete for reconciliation.
    offset = 0
    while True:
        page = client.connectapi(
            client.garmin_connect_activities,
            params={
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "start": str(offset),
                "limit": "20",
            },
        )
        if not isinstance(page, list):
            raise ValueError("Invalid Garmin activity page")
        if not page:
            return
        yield from page
        offset += 20


def list_sessions(client, start, end):
    result = {}
    for row in activity_pages(client, start, end):
        kind = extract_activity_type_key(row)
        if not kind:
            raise ValueError("Activity listing missing type")
        if kind != "bouldering":
            continue
        key = str(row.get("activityId", ""))
        if not key.isdecimal() or not 0 < int(key) < 2**63:
            raise ValueError("Invalid bouldering activity ID")
        result[key] = row
    return result


def detail_sources(client):
    return (
        ("typed_splits", client.get_activity_typed_splits),
        ("activity", client.get_activity),
        ("split_summaries", client.get_activity_split_summaries),
        ("splits", client.get_activity_splits),
    )
