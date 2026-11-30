import importlib.util
import math

import pytest

from simtrail import go2
from simtrail.navigation import ClearanceReentry, NavigationGrid
from simtrail.runner import run_episode


def test_reentry_requires_a_nearby_guarded_segment():
    world = {"bounds": [-2, -2, 2, 2], "obstacles": [{"x": 0, "y": 0, "w": 0.4, "h": 0.4}]}
    grid = NavigationGrid(world, clearance=0.25)
    guard = ClearanceReentry(grid)
    start = (0.44, 0, 0)  # 1 cm inside the 45 cm planning wall.
    assert not guard.start((0.4, 0, 0), 0, "blue")  # Too far inside.
    assert not guard.start((1.0, 0, 0), 0, "blue")  # No tracking error to recover.
    assert not guard.path_clear((0.44, 0), (-0.6, 0))
    assert guard.start(start, 1, "blue")
    assert guard.margin(guard.waypoint) >= guard.REJOIN_MARGIN
    assert math.dist(start[:2], guard.waypoint) <= guard.MAX_DISTANCE
    assert guard.path_clear(start[:2], guard.waypoint)
    assert guard.update(start[:2], 1.02) == "follow"
    assert guard.update(start[:2], 1 + guard.MAX_SECONDS) == "stop"
    assert guard.events[-1]["outcome"] == "timed_out"
    assert guard.start(start, 7, "blue")
    assert guard.update((0.4, 0), 7.02) == "stop"
    assert guard.events[-1]["outcome"] == "clearance_lost"
    assert guard.start(start, 8, "blue")
    assert guard.update(guard.waypoint, 8.02) == "replan"
    assert not guard.start(start, 9, "blue")  # A bounded intervention budget per episode.


def test_successful_qlearning_run_is_unaffected_by_reentry_controller():
    params = dict(seed=7, robot="rover", goals=["blue", "amber", "home"])
    original = run_episode(planner="qlearn", **params)
    tracked = run_episode(planner="qlearn-tracked", **params)
    assert tracked["tracking"]["events"] == []
    assert tracked["metrics"]["success"]
    for field in ("world", "metrics", "frames", "route_events", "learning"):
        assert tracked[field] == original[field]


@pytest.mark.skipif(importlib.util.find_spec("torch") is None or not go2.assets_available(),
                    reason="requires the Go2 extra and pinned model")
def test_reentry_completes_the_go2_clearance_case_without_retraining():
    params = dict(seed=7, robot="go2", goals=["blue", "amber", "home"])
    before = run_episode(planner="qlearn", **params)
    after = run_episode(planner="qlearn-tracked", **params)
    assert before["learning"]["failure_detail"] == "pose_or_target_outside_proxy_clearance"
    assert before["metrics"]["reached"] == ["blue", "amber"]
    assert after["learning"]["targets"] == before["learning"]["targets"]
    assert after["metrics"]["success"] and after["metrics"]["collisions"] == 0
    assert after["metrics"]["reached"] == params["goals"]
    (event,) = after["tracking"]["events"]
    assert event["outcome"] == "rejoined" and event["target"] == "home"
    assert -ClearanceReentry.MAX_OVERSHOOT <= event["margin_m"] < 0
    assert 0 < event["end_t"] - event["t"] <= ClearanceReentry.MAX_SECONDS
    assert event["t"] == before["metrics"]["sim_seconds"]
    # All measured motion preceding the intervention is unchanged.
    assert [f for f in after["frames"] if f["t"] < event["t"]] == before["frames"][:-1]
