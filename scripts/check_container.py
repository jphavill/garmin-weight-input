"""Exercise Compose using an isolated project with no network or real Garmin files."""

import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/bouldering"
SERVICE = "garmin-weight-api"
CHECK = """
import json, os
from urllib.request import Request,urlopen
url="http://127.0.0.1:8002/api/v1/bouldering/summary"
request=Request(url,headers={"X-API-Key":os.environ["BOULDERING_API_KEY"]})
with urlopen(request,timeout=3) as response:
    print(response.read().decode())
"""


def verify(workdir, image):
    project = "garmin-check-" + uuid.uuid4().hex
    shutil.copyfile(ROOT / "docker-compose.yml", workdir / "docker-compose.yml")
    env_file = workdir / ".env"
    (workdir / "compose.override.yml").write_text(f"""services:
  {SERVICE}:
    image: {json.dumps(image)}
    container_name: {project}
    ports: !reset []
    network_mode: none
    restart: "no"
    healthcheck:
      interval: 1s
""")
    folder = workdir / "data/bouldering/sample/1"
    folder.mkdir(parents=True)
    for source in FIXTURES.glob("*.json"):
        shutil.copyfile(source, folder / source.name)
    (folder / "activity.json").write_text(
        json.dumps(
            {
                "activityId": 1,
                "activityTypeDTO": {"typeKey": "bouldering"},
                "summaryDTO": {
                    "startTimeGMT": "2026-11-02T01:00:00.0",
                    "elapsedDuration": 5157.911,
                },
            }
        )
    )

    def compose(*args):
        return subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                project,
                "-f",
                "docker-compose.yml",
                "-f",
                "compose.override.yml",
                *args,
            ],
            cwd=workdir,
            text=True,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout

    def up(*args):
        compose(
            "up",
            "-d",
            "--no-build",
            "--pull",
            "never",
            "--wait",
            "--wait-timeout",
            "45",
            *args,
        )

    def check_configuration():
        env_file.write_text(
            'BOULDERING_API_KEY=""\nBOULDERING_DB=/app/data/custom.sqlite3\n'
        )
        config = json.loads(compose("config", "--format", "json"))
        environment = config["services"][SERVICE]["environment"]
        assert environment["BOULDERING_API_KEY"] == ""
        assert environment["BOULDERING_DB"] == "/app/data/custom.sqlite3"

    def check(count):
        raw = compose("exec", "-T", SERVICE, "python", "-c", CHECK)
        result = json.loads(raw)
        assert (
            result["totalSessions"] == count and result["totalAttempts"] == 15 * count
        ), result
        assert (workdir / "data/bouldering.sqlite3").is_file()

    try:
        check_configuration()
        env_file.write_text(
            "BOULDERING_API_KEY=temporary-test-key\nBOULDERING_AUTO_SYNC=false\n"
        )
        up()
        check(0)
        compose(
            "exec",
            "-T",
            SERVICE,
            "python",
            "import_bouldering.py",
            "data/bouldering/sample",
        )
        check(1)
        compose("restart", SERVICE)
        up()
        check(1)
        original = compose("ps", "-q", SERVICE)
        up("--force-recreate")
        assert original != compose("ps", "-q", SERVICE)
        check(1)
        print(
            "Verified migration, import, restart and recreation with 15 fixture attempts."
        )
    finally:
        compose("down", "--timeout", "5")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        verify(Path(folder), sys.argv[1])
