import json
from pathlib import Path

import pytest

from simtrail.inspection import evaluate
from simtrail.inspection_fixture import JOINTS, example_captures, export_examples


ROOT = Path(__file__).resolve().parents[1]
TRUTH = json.loads((ROOT / "benchmarks/inspection/expected.json").read_text())["cases"]


def test_all_published_captures_match_independent_truth(tmp_path):
    destination = tmp_path / "raw"
    export_examples(destination)
    for name, truth in TRUTH.items():
        file = destination / (name + ".json")
        assert (
            file.read_bytes()
            == (ROOT / "simtrail/web/checkup/samples" / (name + ".json")).read_bytes()
        )
        raw = json.loads(file.read_text())
        assert raw["source"] == "synthetic" and raw["unit_id"] == truth["unit_id"]
        assert set(raw["joints"]) == set(JOINTS)
        report = evaluate(raw)
        assert report["status"] == truth["status"]
        for status, field in (("FAIL", "failed"), ("INCONCLUSIVE", "inconclusive")):
            assert sorted(
                c["id"] for c in report["checks"] if c["status"] == status
            ) == sorted(truth[field])
    with pytest.raises(FileExistsError):
        export_examples(destination)


@pytest.mark.parametrize(
    ("scale", "offset", "outcome"),
    [
        (1, 0, "PASS"),
        (1, 3.0, "PASS"),
        (1, -3.0, "PASS"),
        (1, 3.1, "FAIL"),
        (1, -3.1, "FAIL"),
        (-1, 0, "FAIL"),
        (0, 0, "FAIL"),
    ],
)
def test_joint_boundary_reversals_and_stuck_neutral(scale, offset, outcome):
    raw = example_captures()["healthy"]
    for window, expected in (("zero", 0), ("positive", 12), ("negative", -12)):
        for sample in raw["joints"]["right_knee"][window]["samples"]:
            sample[1] = scale * expected + offset
    result = evaluate(raw)
    faults = [check["id"] for check in result["checks"] if check["status"] != "PASS"]
    assert result["status"] == outcome
    assert faults == ([] if outcome == "PASS" else ["joint.right_knee"])


def test_repair_uses_an_independent_window_on_the_same_unit():
    captures = example_captures()
    before, after = captures["faulty"], captures["repaired"]
    assert before["unit_id"] == after["unit_id"] and before["run_id"] != after["run_id"]
    assert before["recorded_at"] < after["recorded_at"]
    assert (
        before["joints"]["left_knee"]["zero"]["samples"]
        != after["joints"]["left_knee"]["zero"]["samples"]
    )
    assert all(
        w["run_id"] == after["run_id"]
        for joint in after["joints"].values()
        for w in joint.values()
    )


@pytest.mark.parametrize("joint", JOINTS)
def test_single_bad_joint_remains_localized(joint):
    raw = example_captures()["healthy"]
    for stage in raw["joints"][joint].values():
        for sample in stage["samples"]:
            sample[1] += 8
    checks = evaluate(raw)["checks"]
    assert {c["id"] for c in checks if c["status"] != "PASS"} == {f"joint.{joint}"}


def test_level_only_cannot_reveal_a_yaw_mapping_error():
    raw = example_captures()["healthy"]
    for window in raw["imu"].values():
        for _, vector in window["samples"]:
            x, y, z = vector
            vector[:] = [-y, x, z]
    imu = {
        c["id"]: c["status"]
        for c in evaluate(raw)["checks"]
        if c["id"].startswith("imu.")
    }
    assert imu == {"imu.level": "PASS", "imu.nose_up": "FAIL", "imu.left_up": "FAIL"}


@pytest.mark.parametrize(
    ("side", "forced", "failed"),
    [
        (0, True, {"foot.free", "foot.right"}),
        (0, False, {"foot.left", "foot.both"}),
        (1, True, {"foot.free", "foot.left"}),
        (1, False, {"foot.right", "foot.both"}),
    ],
)
def test_each_stuck_switch_and_each_forced_state(side, forced, failed):
    raw = example_captures()["healthy"]
    for window in raw["feet"].values():
        for _, levels in window["samples"]:
            levels[side] = forced
    assert {c["id"] for c in evaluate(raw)["checks"] if c["status"] != "PASS"} == failed
