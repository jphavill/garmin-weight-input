"""Collect private Garmin diagnostics without modifying activities."""

import argparse
import json
import os
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from services.bouldering.garmin_client import detail_sources, list_sessions

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
HALIFAX = ZoneInfo("America/Halifax")


def collect(client, output, today, *, list_only=False, selected=()):
    start = today - timedelta(days=29)
    sessions = list_sessions(client, start, today)
    print(f"{start} through {today}: {len(sessions)} bouldering sessions")
    for key, row in sessions.items():
        print(key, row.get("startTimeLocal", ""))
    if set(selected) - sessions.keys():
        raise ValueError("Selection outside recent bouldering sessions")
    if list_only or not sessions:
        return 0

    output.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=f"{today}-", dir=output))
    print(f"Private archive: {run}", flush=True)
    failures = []
    for key in dict.fromkeys(selected or sessions):
        folder = run / key
        folder.mkdir()
        (folder / "listing.json").write_text(json.dumps(sessions[key], indent=2))
        for name, fetch in detail_sources(client):
            time.sleep(2)
            try:
                payload = fetch(key)
            except Exception as exc:  # noqa: BLE001 - redact upstream errors at CLI boundary
                status = getattr(getattr(exc, "response", None), "status_code", None)
                failures.append(
                    {
                        "activityId": key,
                        "source": name,
                        "error": type(exc).__name__,
                        "status": status,
                    }
                )
                (run / "errors.json").write_text(json.dumps(failures, indent=2))
                print(f"{key} {name}: {type(exc).__name__} ({status})", flush=True)
                if status not in (400, 404, 405):
                    return 1
                continue
            (folder / f"{name}.json").write_text(json.dumps(payload, indent=2))
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--list", action="store_true", help="List the last 30 days without saving"
    )
    mode.add_argument(
        "--id", action="append", help="Only collect this listed ID (repeatable)"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    os.environ.setdefault("TOKEN_STORE_PATH", str(DATA / "garmin_tokens"))
    from auth.garmin_auth import get_garmin_client

    try:
        return collect(
            get_garmin_client(),
            DATA / "bouldering",
            datetime.now(HALIFAX).date(),
            list_only=args.list,
            selected=args.id or (),
        )
    except Exception as exc:  # noqa: BLE001 - redact upstream errors at CLI boundary
        parser.exit(
            1,
            f"Collection stopped ({type(exc).__name__}). Check stored login, network and selected IDs.\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
