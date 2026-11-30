import pytest

from simtrail.integration import run_custom_mission
from simtrail.records import fingerprint, verify


def test_callback_uses_physics_and_preserves_original_scenario():
    def aim(request):
        assert request.seed == 7 and request.robot == "rover" and request.goal_name == "blue"
        assert request.footprint_radius_m > 0
        request.world["obstacles"].clear()
        return [request.goal]

    run = run_custom_mission("Visit blue", planner_id="my.team", revision="abc123", plan=aim)
    assert run["metrics"]["reason"] == "collision"
    assert len(run["world"]["obstacles"]) == 2
    assert run["planner"] == "external:my.team"
    assert run["planner_source"] == {"kind": "python-callback", "id": "my.team", "revision": "abc123"}
    assert fingerprint(run) == run["fingerprint"]
    with pytest.raises(ValueError, match="trusted Python script"):
        verify(run)


def test_explicit_callback_handles_no_path_and_rejects_malformed_waypoints():
    def trial(plan):
        return run_custom_mission("Visit blue", planner_id="team", revision="v2", plan=plan)

    assert trial(lambda r: [])["metrics"]["reason"] == "no_path"
    for invalid in (None, [(True, 0)], [(0, float("nan"))], [(0, 1, 2)], "ab", [(0, 0)] * 1025):
        with pytest.raises(ValueError, match="waypoints"):
            trial(lambda r: invalid)
