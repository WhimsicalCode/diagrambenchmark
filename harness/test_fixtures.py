"""Real read-back diagrams from the first runs of the fixed tasks, with the verdict checked
by hand: a change to the scorer or the checklists must not change them silently. When a
verdict should change (a checklist fix), update the fixture in the same commit and say why.
"""

import json
from pathlib import Path

import pytest

from harness.graph import Diagram
from harness.run import load_task
from harness.score import score

FIXTURES = sorted((Path(__file__).parent / "fixtures").glob("*.json"))


@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_fixture_verdict(path):
    fixture = json.loads(path.read_text())
    # a fixture from before a task changed keeps the checklist it was checked against
    checklist = fixture.get("checklist") or load_task(fixture["task"])["turns"][fixture["turn"] - 1]["checklist"]
    result = score(Diagram.from_dict(fixture["diagram"]), checklist)
    assert result["passed"] == fixture["expected_passed"], {
        k: result.get(k) for k in ("missing_steps", "missing_connections", "unlabelled_branches",
                                   "missing_key_columns", "missing_groups", "position_problems")}
