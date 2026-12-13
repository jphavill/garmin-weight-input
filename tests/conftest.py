import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def docs():
    fixtures = Path(__file__).parent / "fixtures/bouldering"
    return {
        "activity": {
            "activityId": 1,
            "activityTypeDTO": {"typeKey": "bouldering"},
            "summaryDTO": {
                "startTimeGMT": "2026-11-02T01:00:00.0",
                "elapsedDuration": 5157.911,
            },
        },
        **{p.stem: json.loads(p.read_text()) for p in fixtures.glob("*.json")},
    }
