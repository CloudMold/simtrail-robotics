import json
import math
from copy import deepcopy

import pytest

from simtrail.inspection import evaluate, recipe
from simtrail.inspection_fixture import example_captures


@pytest.fixture()
def good():
    return example_captures()["healthy"]


def check(report, key):
    return next(row for row in report["checks"] if row["id"] == key)


def set_values(window, value):
    for sample in window["samples"]:
        sample[1] = value


def test_evaluation_is_deterministic_and_digests_cover_input_and_recipe(good):
    unchanged = deepcopy(good)
    report = evaluate(good)
    assert report == evaluate(json.loads(json.dumps(good)))
    assert good == unchanged
    assert report["status"] == "PASS" and report["counts"]["PASS"] == 21
    good["run_id"] = "another-run"
    stale = evaluate(good)
    assert stale["status"] == "INCONCLUSIVE"
    assert stale["input_sha256"] != report["input_sha256"]
    assert stale["recipe_sha256"] == report["recipe_sha256"]
    assert len(recipe()["joint_names"]) == 14


@pytest.mark.parametrize(
    "name,value",
    [
        ("schema", "custom"),
        ("profile", "other-v2"),
        ("source", "unknown"),
        ("recorded_at", "2026-12-01T00:20:00"),
        ("duration_ms", float("nan")),
        ("fixture_id", ""),
        ("unit_id", " \n"),
    ],
)
def test_invalid_record_does_not_yield_green(good, name, value):
    good[name] = value
    report = evaluate(good)
    assert report["status"] == "INCONCLUSIVE"
    json.dumps(report, allow_nan=False)


def test_hardware_revision_is_required_to_issue_a_passing_hardware_result(good):
    good["source"] = "hardware"
    del good["fixture_revision"]
    report = evaluate(good)
    assert report["counts"] == {"PASS": 21, "FAIL": 0, "INCONCLUSIVE": 1}
    assert check(report, "capture.validation")["code"] == "capture_metadata"


@pytest.mark.parametrize(
    "change",
    ["foreign", "no_reference", "same_time", "old", "gap", "bool", "unknown_pose"],
)
def test_unreliable_evidence_does_not_pass_joint(good, change):
    stages = good["joints"]["right_knee"]
    window = stages["positive"]
    if change == "foreign":
        window["run_id"] = "prior inspection"
    if change == "no_reference":
        window["fixture_confirmed"] = False
    if change == "same_time":
        window["samples"][1][0] = window["samples"][0][0]
    if change == "old":
        window["samples"][0][0] = window["start_ms"] - 1
    if change == "gap":
        window["samples"] = window["samples"][:2]
    if change == "bool":
        set_values(window, True)
    if change == "unknown_pose":
        stages["weird"] = {}
    result = check(evaluate(good), "joint.right_knee")
    assert result["status"] == "INCONCLUSIVE"


def test_bad_directed_travel_distinguishes_flat_response_and_reversal(good):
    stages = good["joints"]["right_knee"]
    set_values(stages["positive"], 0)
    assert check(evaluate(good), "joint.right_knee")["code"] == "joint_travel"
    set_values(stages["positive"], -12)
    assert check(evaluate(good), "joint.right_knee")["code"] == "joint_direction"


def test_orthogonal_imu_poses_detect_rotation_hidden_when_level(good):
    set_values(good["imu"]["nose_up"], [0, 9.81, 0])
    set_values(good["imu"]["left_up"], [-9.81, 0, 0])
    report = evaluate(good)
    assert check(report, "imu.level")["status"] == "PASS"
    for phase in ("nose_up", "left_up"):
        row = check(report, "imu." + phase)
        assert row["code"] == "imu_orientation"
        assert math.isclose(row["evidence"]["angular_error_deg"], 90)
    set_values(good["imu"]["nose_up"], [0, 0, 0])
    assert check(evaluate(good), "imu.nose_up")["status"] == "INCONCLUSIVE"


def test_switch_truth_and_settling_are_distinct(good):
    w = good["feet"]["left"]
    set_values(w, [True, True])
    assert check(evaluate(good), "foot.left")["code"] == "switch_mismatch"
    w["samples"][-1][1] = [True, False]
    assert check(evaluate(good), "foot.left")["code"] == "unstable_evidence"
    set_values(w, [1, 0])
    assert check(evaluate(good), "foot.left")["status"] == "INCONCLUSIVE"


def test_incompatible_fixture_windows_and_missing_evidence_remain_visible(good):
    good["feet"]["right"] = deepcopy(good["feet"]["left"])
    del good["imu"]["level"]
    set_values(good["joints"]["head_roll"]["zero"], 7)
    report = evaluate(good)
    assert report["status"] == "FAIL"
    for key in ["imu.level", "foot.left", "foot.right"]:
        assert check(report, key)["status"] == "INCONCLUSIVE"
