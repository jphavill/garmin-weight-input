import os
from pathlib import Path

from sqlalchemy import URL, create_engine, event

DATA = Path(__file__).resolve().parents[1] / "data"


def database():
    path = Path(os.getenv("BOULDERING_DB", DATA / "bouldering.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)))

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine
