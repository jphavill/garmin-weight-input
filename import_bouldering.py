"""Reprocess one local collector run without contacting Garmin."""

import argparse
from collections import Counter
from pathlib import Path

from core.database import DATA, database
from services.bouldering.repository import import_activity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "run", type=Path, help="Collector directory under data/bouldering"
    )
    args = parser.parse_args()
    run = args.run.resolve()
    if run.parent != (DATA / "bouldering").resolve() or not run.is_dir():
        parser.error("Specify a run directory under data/bouldering")
    folders = sorted(
        p
        for p in run.iterdir()
        if p.is_dir() and p.name.isdecimal() and not p.is_symlink()
    )
    if not folders:
        parser.error("No activity directories found")
    engine = database()
    counts = Counter(import_activity(engine, folder) for folder in folders)
    print(", ".join(f"{status}: {count}" for status, count in counts.items()))
    return int(counts["ready"] != len(folders))


if __name__ == "__main__":
    raise SystemExit(main())
