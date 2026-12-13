"""Look up private evidence exclusively by a stored issue."""

import json
from pathlib import Path

from sqlalchemy import func, select

from core.database import DATA
from models.bouldering_db import issues


def describe(row):
    item = {
        "issueId": row.id,
        "activityId": row.activity_id,
        "source": row.source,
        "fieldPath": row.field_path,
        "reason": row.reason,
    }
    if row.split_index is not None:
        item["splitIndex"] = row.split_index
    # A validation error can hold an entire split. Keep structured evidence on the detail route.
    if isinstance(row.value, (str, int, float, bool)):
        item["value"] = row.value
    return item


def queue(conn, limit, offset, activity_id):
    query = select(issues)
    if activity_id is not None:
        query = query.where(issues.c.activity_id == activity_id)
    total = conn.scalar(select(func.count()).select_from(query.subquery()))
    rows = conn.execute(query.order_by(issues.c.id.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [describe(r) for r in rows]}


def evidence(conn, issue_id):
    row = conn.execute(select(issues).where(issues.c.id == issue_id)).first()
    if not row:
        return None
    result = describe(row)
    result["rawAvailable"] = False
    archive = Path(row.archive)
    if (
        row.source not in {"activity", "typed_splits", "split_summaries"}
        or len(archive.parts) != 2
        or archive.parts[0] == ".."
        or archive.is_absolute()
        or archive.name != str(row.activity_id)
    ):
        return result
    root = DATA / "bouldering"
    source = root / archive / f"{row.source}.json"
    try:
        if source.resolve() != source:
            return result
        text = source.read_text()
    except (OSError, UnicodeError, RuntimeError):
        return result
    try:
        result["raw"] = json.loads(text)
    except ValueError:
        result["raw"] = text
    result["rawAvailable"] = True
    return result
