"""Garmin session operations. Also runs standalone inside existing Docker images."""
import fcntl
import logging
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from garminconnect import Garmin


def token_path(root):
    path = Path(os.getenv("TOKEN_STORE_PATH") or root / "data/garmin_tokens")
    return path if path.suffix == ".json" else path / "garmin_tokens.json"


@contextmanager
def locked(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.name == "garmin_tokens":
        path.parent.chmod(0o700)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if path.exists():
            path.chmod(0o600)
        yield
    finally:
        os.close(fd)


def replace(path, data):
    with TemporaryDirectory(dir=path.parent) as folder:
        candidate = Path(folder) / "session.json"
        candidate.write_bytes(data)
        candidate.chmod(0o600)
        candidate.replace(path)


def protect_refresh(api, path):
    # garminconnect 0.3.2 refreshes both during login and on later API calls.
    # Its default refresh silently ignores write failures and truncates in place.
    client = api.client

    def refresh():
        with locked(path):
            previous = client.di_token
            client.load(str(path))
            if client.di_token != previous:
                return  # Another process already renewed or replaced this session.
            renew(client, path)

    client._refresh_session = refresh


def renew(client, path):
    client._refresh_di_token()
    # Save immediately: the previous refresh token may already be invalid.
    replace(path, client.dumps().encode())


def operate(action, path, data=None):
    if action == "probe":
        return "present" if path.is_file() else "missing"
    with locked(path):
        if action == "init" and path.exists():
            return "already provisioned"
        api = Garmin()
        if action in ("init", "reauth"):
            with TemporaryDirectory(dir=path.parent) as folder:
                candidate = Path(folder) / "session.json"
                candidate.write_bytes(data)
                api.login(str(candidate))
                replace(path, api.client.dumps().encode())
            return "installed"
        if not path.is_file():
            return "missing"
        if action == "refresh":
            api.client.load(str(path))
            renew(api.client, path)
        elif action != "status":
            raise ValueError("Unknown action")
        # Validate against Garmin. Persist any automatic rotation atomically.
        api.client._refresh_session = lambda: renew(api.client, path)
        api.login(str(path))
        return "refreshed" if action == "refresh" else "authenticated"


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        target = token_path(Path("/app")).resolve()
        target.relative_to("/app/data")
        if not any(line.split()[4] == "/app/data" for line in Path("/proc/self/mountinfo").read_text().splitlines()):
            sys.exit(21)
        print(operate(sys.argv[1], target, sys.stdin.buffer.read()))
    except Exception:
        sys.exit(20)
