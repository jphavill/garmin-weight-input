from pathlib import Path
from unittest.mock import Mock

import pytest

import init_auth


@pytest.mark.parametrize("result", ["success", "profile_error", "missing"])
def test_fresh_login_only_installs_verified_session(tmp_path, monkeypatch, result):
    target = tmp_path / "garmin_tokens.json"
    target.write_text("old")
    monkeypatch.setattr(init_auth, "TOKEN_STORE_DIR", tmp_path)
    monkeypatch.setattr(init_auth, "TOKEN_STORE_FILE", target)
    monkeypatch.setattr(init_auth, "load_dotenv", Mock())
    monkeypatch.setenv("GARMIN_EMAIL", "example@example.org")
    monkeypatch.setenv("GARMIN_PASSWORD", "example")

    def login(folder):
        candidate = Path(folder) / target.name
        assert not candidate.exists()
        if result != "missing":
            candidate.write_text("new")
        if result == "profile_error":
            raise RuntimeError("profile lookup failed")

    factory = Mock()
    factory.return_value.login.side_effect = login
    monkeypatch.setattr(init_auth, "Garmin", factory)
    if result == "success":
        init_auth.main()
        assert target.read_text() == "new"
        assert target.stat().st_mode & 0o777 == 0o600
    else:
        with pytest.raises(SystemExit):
            init_auth.main()
        assert target.read_text() == "old"
    assert list(tmp_path.iterdir()) == [target]
