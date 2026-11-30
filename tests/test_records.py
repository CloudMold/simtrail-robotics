import copy

import pytest

from simtrail.records import fingerprint, run_mission, verify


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
