"""MacBook entry point for independent Garmin sessions."""
import argparse
import logging
import os
import re
import shlex
import subprocess
from pathlib import Path

from dotenv import load_dotenv

from auth import session
from init_auth import fresh_session

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENTS = ("local", "dev", "prod")


class ConfigurationError(ValueError):
    pass


def remote(env, action, data):
    prefix = f"GARMIN_{env.upper()}"
    host = os.getenv(prefix + "_SSH", "d" if env == "dev" else "")
    container = os.getenv(prefix + "_CONTAINER", "garmin-weight-api")
    if not host:
        raise ConfigurationError(f"configure {prefix}_SSH in .env")
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", s) for s in (host, container)):
        raise ConfigurationError("invalid SSH alias or container name")
    # Only the helper source and action appear in argv. Secrets travel on stdin.
    command = shlex.join(["docker", "exec", "-i", container, "python", "-c",
                          Path(session.__file__).read_text(), action])
    result = subprocess.run(
        ["ssh", "-T", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
         "-o", "ConnectTimeout=10", host, command],
        input=data, capture_output=True, timeout=180,
    )
    if result.returncode == 21:
        raise ConfigurationError("verify the persistent /app/data mount")
    if result.returncode == 20:
        raise RuntimeError
    if result.returncode:
        raise ConnectionError
    message = result.stdout.strip().decode()
    if message not in ("missing", "present", "already provisioned", "installed",
                       "authenticated", "refreshed"):
        raise ConnectionError
    return message


def run(env, action):
    def execute(operation, data=b""):
        if env == "local":
            return session.operate(operation, session.token_path(ROOT), data)
        return remote(env, operation, data)

    if action in ("init", "reauth"):
        state = execute("probe")
        if state == "present" and action == "init":
            return "already provisioned"
        if not os.getenv("GARMIN_EMAIL") or not os.getenv("GARMIN_PASSWORD"):
            raise ConfigurationError("set GARMIN_EMAIL and GARMIN_PASSWORD on the MacBook")
        return execute(action, fresh_session())
    return execute(action)


def main():
    load_dotenv(ROOT / ".env")
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "reauth", "refresh", "status"])
    parser.add_argument("--env", choices=(*ENVIRONMENTS, "all"), default="all")
    args = parser.parse_args()
    failed = False
    for env in ENVIRONMENTS if args.env == "all" else [args.env]:
        print(f"{env}: ", end="", flush=True)
        try:
            message = run(env, args.action)
            if message == "missing":
                failed = True
                message = f"missing session; run make auth-init ENV={env}"
        except (ConnectionError, subprocess.TimeoutExpired):
            failed = True
            message = "check SSH, container availability and helper compatibility"
        except ConfigurationError as exc:
            failed = True
            message = str(exc)
        except Exception:
            failed = True
            message = (f"check connectivity, storage and credentials; "
                       f"if rejected run make auth-reauth ENV={env}")
        print(message)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
