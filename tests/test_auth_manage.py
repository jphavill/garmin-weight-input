import shlex
import subprocess
import sys
from unittest.mock import Mock

import pytest

from auth import manage, session


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "garmin_tokens" / "garmin_tokens.json"
    path.parent.mkdir()
    path.write_bytes(b"old")
    return path


def test_refresh_then_validate(monkeypatch, store):
    api = Mock()
    api.client.dumps.return_value = "rotated"
    monkeypatch.setattr(session, "Garmin", lambda: api)
    assert session.operate("refresh", store) == "refreshed"
    api.client._refresh_di_token.assert_called_once()
    api.login.assert_called_once_with(str(store))
    assert store.read_bytes() == b"rotated"
    assert store.stat().st_mode & 0o777 == 0o600
    assert store.parent.stat().st_mode & 0o777 == 0o700


def test_failed_install_preserves_old_session(monkeypatch, store):
    api = Mock()
    api.login.side_effect = RuntimeError
    monkeypatch.setattr(session, "Garmin", lambda: api)
    with pytest.raises(RuntimeError):
        session.operate("reauth", store, b"candidate")
    assert store.read_bytes() == b"old"
    assert list(store.parent.iterdir()) == [store]


def test_stale_client_reloads_newer_session(store):
    api = Mock()
    api.client.di_token = "stale"

    def load(path):
        api.client.di_token = "current"

    api.client.load.side_effect = load
    session.protect_refresh(api, store)
    api.client._refresh_session()
    api.client._refresh_di_token.assert_not_called()


def test_ssh_stdin_only(monkeypatch):
    monkeypatch.setenv("GARMIN_DEV_SSH", "test-host")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, b"installed\n"))
    monkeypatch.setattr(subprocess, "run", run)
    assert manage.remote("dev", "reauth", b"private-value") == "installed"
    argv = run.call_args.args[0]
    assert "private-value" not in str(argv)
    assert "StrictHostKeyChecking=yes" in argv
    assert "BatchMode=yes" in argv
    assert run.call_args.kwargs["input"] == b"private-value"
    command = shlex.split(argv[-1])
    assert command[:3] == ["docker", "exec", "-i"]
    compile(command[-2], "worker", "exec")


def test_init_skips_existing_and_creates_independent_sessions(monkeypatch):
    monkeypatch.setenv("GARMIN_EMAIL", "test@example.org")
    monkeypatch.setenv("GARMIN_PASSWORD", "mock")
    monkeypatch.setattr(manage, "fresh_session", Mock(side_effect=[b"one", b"two"]))
    remote = Mock(side_effect=["present", "missing", "installed", "missing", "installed"])
    monkeypatch.setattr(manage, "remote", remote)
    assert manage.run("dev", "init") == "already provisioned"
    manage.run("dev", "init")
    manage.run("prod", "init")
    assert remote.call_args_list[2].args == ("dev", "init", b"one")
    assert remote.call_args_list[4].args == ("prod", "init", b"two")


def test_partial_failure_is_redacted_and_continues(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["manage", "status"])
    run = Mock(side_effect=["authenticated", RuntimeError("secret"), "missing"])
    monkeypatch.setattr(manage, "run", run)
    assert manage.main() == 1
    output = capsys.readouterr().out
    assert "secret" not in output
    assert "auth-init ENV=prod" in output
    assert run.call_count == 3


def test_status_saves_automatic_rotation(monkeypatch, store):
    api = Mock()
    api.client.dumps.return_value = "renewed"
    api.login.side_effect = lambda _: api.client._refresh_session()
    monkeypatch.setattr(session, "Garmin", lambda: api)
    assert session.operate("status", store) == "authenticated"
    assert store.read_bytes() == b"renewed"


def test_ssh_failure_never_echoes_output(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["manage", "status", "--env", "dev"])
    monkeypatch.setenv("GARMIN_DEV_SSH", "mock")
    monkeypatch.setattr(subprocess, "run", Mock(
        return_value=subprocess.CompletedProcess([], 255, b"secret", b"secret")
    ))
    assert manage.main() == 1
    output = capsys.readouterr().out
    assert "SSH" in output
    assert "secret" not in output
