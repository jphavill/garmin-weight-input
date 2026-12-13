import json

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, func, select

from core.database import database
from models.bouldering_db import climbs, issues, sessions
from services.bouldering.parser import parse
from services.bouldering.repository import import_activity


def test_legacy_workout_interval(docs):
    rows = docs["typed_splits"]["splits"]
    rows[0]["startTimeGMT"] = docs["activity"]["summaryDTO"]["startTimeGMT"]
    expected = parse(1, docs)
    rows.append({
        "messageIndex": len(rows),
        "type": "INTERVAL_ACTIVE",
        "startTimeGMT": rows[0]["startTimeGMT"],
        "duration": 5157.911,
    })
    assert parse(1, docs) == expected
    rows[-1]["status"] = "CLIMB_COMPLETED"
    assert parse(1, docs).session is None


def test_sample(docs):
    result = parse(1, docs)
    assert not result.issues
    assert result.session["started_at"] == "2026-11-02T01:00:00+00:00"
    assert result.session["duration_seconds"] == 5157.911
    assert [r["split_index"] for r in result.climbs] == list(range(0, 30, 2))
    assert sum(r["duration_seconds"] for r in result.climbs) == pytest.approx(606.555)
    assert sum(r["outcome"] == "failed" for r in result.climbs) == 3
    assert result.climbs[0]["grade_raw"] == "VB"
    assert result.climbs[0]["grade_index"] == 0
    assert max(r["grade_index"] for r in result.climbs) == 6


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "UNKNOWN"),
        ("gradeValue", None),
        ("duration", -1),
        ("gradeValue", {"scale": "FONT", "valueKey": "V3"}),
        ("gradeValue", {"scale": "VERMIN", "valueKey": "V-1"}),
    ],
)
def test_bad_attempt(docs, field, value):
    docs["typed_splits"]["splits"][0][field] = value
    result = parse(1, docs)
    assert result.session["sync_status"] == "review"
    assert len(result.climbs) == 14
    assert result.issues[0]["field_path"].startswith("splits[0]." + field)


@pytest.mark.parametrize("with_summary", [True, False])
def test_active_time_exceeds_elapsed(docs, with_summary):
    if not with_summary:
        del docs["split_summaries"]
    docs["activity"]["summaryDTO"]["elapsedDuration"] = 1
    result = parse(1, docs)
    assert result.session is None
    assert result.issues[-1]["field_path"] == "summaryDTO.elapsedDuration"


def test_elapsed_time_allows_rounding(docs):
    docs["activity"]["summaryDTO"]["elapsedDuration"] = 606.5
    assert parse(1, docs).session["sync_status"] == "ready"


@pytest.mark.parametrize(
    "missing,contradiction",
    [
        ("gradeValue", "duration"),
        ("gradeValue", "numClimbsCompleted"),
        ("duration", "numClimbsAttempted"),
        ("status", "duration"),
    ],
)
def test_bad_attempt_still_checks_independent_fields(docs, missing, contradiction):
    del docs["typed_splits"]["splits"][0][missing]
    docs["split_summaries"]["splitSummaries"][0][contradiction] += 1
    result = parse(1, docs)
    assert result.session is None
    assert result.issues[0]["field_path"] == f"splits[0].{missing}"
    assert (
        result.issues[-1]["field_path"]
        == f"splitSummaries[CLIMB_ACTIVE].{contradiction}"
    )


def test_bad_structure(docs):
    docs["typed_splits"]["splits"][2]["messageIndex"] = 0
    assert parse(1, docs).session is None


def test_summary_mismatch(docs):
    docs["split_summaries"]["splitSummaries"][0]["numClimbsCompleted"] = 99
    assert parse(1, docs).session is None


@pytest.fixture
def store(tmp_path, monkeypatch, docs):
    monkeypatch.setenv("BOULDERING_DB", str(tmp_path / "test.db"))
    command.upgrade(Config("alembic.ini"), "head")
    engine = database()
    folder = tmp_path / "sample" / "1"
    folder.mkdir(parents=True)
    for key, doc in docs.items():
        (folder / f"{key}.json").write_text(json.dumps(doc))
    yield engine, folder
    engine.dispose()


def test_reprocess_preserves_good_data_and_resolves_issues(store, docs):
    engine, folder = store
    path = folder / "typed_splits.json"
    original = path.read_text()
    path.unlink()
    assert import_activity(*store) == "rejected"
    del docs["typed_splits"]["splits"][0]["gradeValue"]
    path.write_text(json.dumps(docs["typed_splits"]))
    assert import_activity(*store) == "review"
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(climbs)) == 14
        assert conn.scalar(select(issues.c.field_path)) == "splits[0].gradeValue"
    path.write_text(original)
    assert import_activity(*store) == "ready"
    assert import_activity(*store) == "ready"
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(issues)) == 0
        assert conn.scalar(select(func.count()).select_from(climbs)) == 15
    path.write_text("broken")
    assert import_activity(*store) == "preserved"
    with engine.connect() as conn:
        assert conn.scalar(select(sessions.c.sync_status)) == "ready"
        assert conn.scalar(select(func.count()).select_from(climbs)) == 15


def test_rollback(store):
    engine, _folder = store
    import_activity(*store)

    @event.listens_for(engine, "before_execute")
    def fail_insert(conn, clauseelement, multiparams, params, execution_options):
        if clauseelement.is_insert and clauseelement.table.name == climbs.name:
            raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        import_activity(*store)
    with engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(climbs)) == 15
