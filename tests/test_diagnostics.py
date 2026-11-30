import json
from pathlib import Path

import pytest

from simtrail.diagnostics import analyze_run


RECORDS = Path(__file__).resolve().parents[1] / "simtrail" / "web"


def load(name):
    return json.loads((RECORDS / name).read_text())


def test_seed7_quadruped_pause_has_concrete_pose_and_measured_margin():
    report = analyze_run(load("example-go2-qlearn.json"))
    assert report["kind"] == "proxy_clearance_exit"
    assert report["terminal"] == {"t": 36.68, "x": -0.20355, "y": 1.402, "yaw": -2.83154, "target": "home"}
    assert report["last_route"]["t"] == 27.68
    assert report["goals"] == {"requested": ["blue", "amber", "home"], "reached": ["blue", "amber"]}
    assert report["probes"]["after"] == report["probes"]["total"] == 96
    assert report["probes"]["before"] == 0
    clearance = report["clearance"]
    assert clearance["limiter"] == "obstacle[1]"
    assert clearance["signed_proxy_margin_m"] == pytest.approx(-0.00195)
    assert clearance["center_to_geometry_m"] == pytest.approx(0.63148539)
    assert clearance["violation_window"] == {"last_safe_sample_s": 36.5, "first_outside_sample_s": 36.6}


def test_completed_search_and_direct_crash_do_not_claim_learning_failure():
    search = analyze_run(load("example-go2.json"))
    assert search["kind"] == "completed"
    assert search["probes"] is None and search["clearance"]["violation_window"] is None
    direct = analyze_run(load("example-direct.json"))
    assert direct["kind"] == "contact" and direct["clearance"] is None


def test_proxy_diagnosis_needs_recorded_cause_geometry_and_known_config():
    failed = load("example-go2-qlearn.json")
    failed["learning"]["failure_detail"] = "greedy_policy_cycle"
    assert analyze_run(failed)["kind"] == "policy_stalled"
    failed["learning"]["failure_detail"] = "pose_or_target_outside_proxy_clearance"
    failed["frames"][-1].update(x=0.0, y=0.0)
    assert analyze_run(failed)["kind"] == "policy_stalled"
    failed["version"] = "future"
    assert analyze_run(failed)["clearance"] is None


def test_terminal_outer_boundary_uses_the_known_grid_padding():
    record = load("example-go2.json")
    record["frames"] = [dict(record["frames"][-1], x=1.80, y=-1.35)]
    clearance = analyze_run(record)["clearance"]
    assert clearance["limiter"] == "boundary:right"
    assert clearance["signed_proxy_margin_m"] == pytest.approx(-0.05)
    assert clearance["center_to_geometry_m"] == pytest.approx(0.40)
    assert clearance["violation_window"]["last_safe_sample_s"] is None
