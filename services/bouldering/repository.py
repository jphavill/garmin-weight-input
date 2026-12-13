import json
from datetime import UTC, datetime

from sqlalchemy import delete, insert, select

from models.bouldering_db import climbs, issues, sessions
from services.bouldering.parser import Parsed, parse


def read_archive(folder):
    documents = {}
    for source in ("activity", "typed_splits", "split_summaries"):
        path = folder / f"{source}.json"
        if source == "split_summaries" and not path.exists():
            continue
        try:
            documents[source] = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            result = Parsed()
            result.reject(
                source, "$", f"Could not read document ({type(exc).__name__})"
            )
            return result
    return parse(int(folder.name), documents)


def import_activity(engine, folder):
    activity_id = int(folder.name)
    archive = f"{folder.parent.name}/{folder.name}"
    parsed = read_archive(folder)
    with engine.begin() as conn:
        conn.execute(delete(issues).where(issues.c.activity_id == activity_id))
        if parsed.issues:
            conn.execute(
                insert(issues),
                [
                    dict(activity_id=activity_id, archive=archive, **issue)
                    for issue in parsed.issues
                ],
            )
            previous = conn.scalar(
                select(sessions.c.sync_status).where(
                    sessions.c.activity_id == activity_id
                )
            )
            if previous == "ready":
                return "preserved"
        if not parsed.session:
            return "rejected"
        # The FK cascade replaces all attempts in the same transaction.
        conn.execute(delete(sessions).where(sessions.c.activity_id == activity_id))
        conn.execute(
            insert(sessions).values(
                **parsed.session,
                archive=archive,
                last_synced_at=datetime.now(UTC).isoformat(),
            )
        )
        conn.execute(insert(climbs), parsed.climbs)
    return parsed.session["sync_status"]
