import copy
import json
from pathlib import Path

import pytest

from simtrail import duck_check


def test_gate_detects_worse_outcome_or_unmatched_experiment():
    reference = json.loads(
        (Path(duck_check.__file__).parent / "web/duck/trial.json").read_text()
    )
    changed = copy.deepcopy(reference)
    assert duck_check.compare(reference, changed) == []
    changed["trials"][0]["outcome"] = "fell"
    assert duck_check.compare(reference, changed)
    changed["trials"].pop()
    with pytest.raises(ValueError, match="Missing"):
        duck_check.compare(reference, changed)
    changed["protocol"]["control_hz"] = 100
    assert duck_check.compare(reference, changed) == ["Different protocol"]
