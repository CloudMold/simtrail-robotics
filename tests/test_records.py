import copy
import json
from pathlib import Path

import pytest

from simtrail.records import fingerprint, run_mission, verify


def test_public_v010_record_keeps_its_identity_when_verified_by_v020():
    path = Path(__file__).resolve().parents[1] / "simtrail/web/regression/baseline/rover-s7.json"
    historical = json.loads(path.read_text(encoding="utf-8"))
    assert historical["version"] == "0.1.0"
    original_digest = historical["fingerprint"]
    assert verify(historical).startswith("Verified")
    assert historical["fingerprint"] == fingerprint(historical) == original_digest


def test_record_requires_matching_mission_and_rerun():
    run = run_mission("visit blue", seed=7, planner="direct")
    assert verify(run).startswith("Verified")
    edit = copy.deepcopy(run)
    edit["frames"][-1]["x"] += 0.3
    with pytest.raises(ValueError, match="SHA-256"):
        verify(edit)
    edit["fingerprint"] = fingerprint(edit)
    with pytest.raises(ValueError, match="trajectory"):
        verify(edit)
    edit = copy.deepcopy(run)
    edit["route_events"][0]["target"] = "home"
    edit["fingerprint"] = fingerprint(edit)
    with pytest.raises(ValueError, match="route"):
        verify(edit)


def test_refuses_unknown_choices_before_start():
    with pytest.raises(ValueError, match="robot"):
        run_mission("visit blue", robot="unregistered")
    with pytest.raises(ValueError, match="Seed"):
        run_mission("visit blue", seed=True)
