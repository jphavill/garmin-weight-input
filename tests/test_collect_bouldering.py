import json
from datetime import date
from unittest.mock import Mock

import pytest

from collect_bouldering import collect


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("collect_bouldering.time.sleep", lambda _: None)
    api = Mock(
        spec=[
            "connectapi",
            "garmin_connect_activities",
            "get_activity",
            "get_activity_splits",
            "get_activity_typed_splits",
            "get_activity_split_summaries",
        ]
    )
    api.connectapi.side_effect = lambda path, params: (
        []
        if params["start"] != "0"
        else [
            {"activityId": i, "activityType": {"typeKey": kind}}
            for i, kind in enumerate(["running", "bouldering", "bouldering"])
        ]
    )
    for method in (
        api.get_activity,
        api.get_activity_splits,
        api.get_activity_typed_splits,
        api.get_activity_split_summaries,
    ):
        method.return_value = {"raw": [0, None]}
    return api


TODAY = date(2026, 1, 5)


def test_list_and_limit(client, tmp_path):
    collect(client, tmp_path, TODAY, list_only=True)
    assert client.connectapi.call_args_list[0].kwargs["params"] == {
        "startDate": "2025-12-07",
        "endDate": "2026-01-05",
        "start": "0",
        "limit": "20",
    }
    with pytest.raises(ValueError):
        collect(client, tmp_path, TODAY, selected=["0"])
    assert not list(tmp_path.iterdir())
    assert collect(client, tmp_path, TODAY, selected=["2", "2"]) == 0
    client.get_activity.assert_called_once_with("2")
    folder = next(tmp_path.iterdir()) / "2"
    assert len(list(folder.glob("*.json"))) == 5
    assert json.loads((folder / "typed_splits.json").read_text()) == {"raw": [0, None]}


def test_stop_on_throttle(client, tmp_path):
    error = Exception("sensitive")
    error.response = Mock(status_code=429)
    client.get_activity.side_effect = error
    assert collect(client, tmp_path, TODAY) == 1
    client.get_activity_typed_splits.assert_called_once_with("1")
    run = next(tmp_path.iterdir())
    assert (run / "1/typed_splits.json").exists()
    report = (run / "errors.json").read_text()
    assert "sensitive" not in report
    assert json.loads(report)[0]["status"] == 429


def test_unsupported_source_and_repeat_run(client, tmp_path):
    error = Exception()
    error.response = Mock(status_code=404)
    client.get_activity_split_summaries.side_effect = error
    assert collect(client, tmp_path, TODAY) == 1
    assert client.get_activity_splits.call_count == 2
    client.get_activity_split_summaries.side_effect = None
    assert collect(client, tmp_path, TODAY) == 0
    assert len(list(tmp_path.iterdir())) == 2


def test_default_cli_collects_all_sessions(client, tmp_path, monkeypatch):
    import auth.garmin_auth
    import collect_bouldering

    monkeypatch.setattr("sys.argv", ["collect_bouldering.py"])
    monkeypatch.setattr(collect_bouldering, "DATA", tmp_path)
    monkeypatch.setattr(collect_bouldering, "load_dotenv", Mock())
    monkeypatch.setenv("TOKEN_STORE_PATH", str(tmp_path))
    monkeypatch.setattr(auth.garmin_auth, "get_garmin_client", lambda: client)
    assert collect_bouldering.main() == 0
    assert client.get_activity.call_count == 2
