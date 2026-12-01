import hashlib
import importlib.util
import json

import numpy as np
import pytest

from simtrail import duck, duck_fast


def test_frozen_provenance_and_command_transition():
    p = json.loads(duck_fast.WEIGHTS.read_text())
    assert (
        hashlib.sha256(duck_fast.WEIGHTS.read_bytes()).hexdigest()
        == duck_fast.WEIGHTS_SHA256
    )
    assert p["samples"] == 1200 and p["speeds_mps"] == [0.15, 0.18, 0.20]
    assert np.array(p["weights"]).shape == (63, 6)
    assert duck_fast._command(1, 0.2, 0, 0, True) == pytest.approx(0.26)
    assert duck_fast._command(31, 0.2, 0, 0, True) == 0.2
    assert duck_fast._command(100, 0.2, 0.12, 100, True) == 0.2
    assert duck_fast._command(100, 0.2, 0.12, 100, False) == 0.2
    assert duck_fast._command(99, 0.2, 0.12, 100, True) == 0.12


def test_estimator_uses_delayed_measurement_and_local_features():
    filt = duck_fast._frozen_filter()
    q = np.zeros(14)
    history = np.zeros(42)

    def apply(sensor):
        return filt(sensor, 0.15, q, q, history, [1.0, 1.0], 0.0)

    # Holding proprioception constant, the causal sensor path has the specified gain.
    np.testing.assert_allclose(apply(np.ones(6)) - apply(np.zeros(6)), np.full(6, 0.5))


@pytest.mark.skipif(
    importlib.util.find_spec("onnxruntime") is None
    or not all((duck.cache_dir() / f).is_file() for f in duck.FILES),
    reason="requires pinned public duck assets and ONNX Runtime",
)
def test_same_command_and_delay_reaches_first_distance_gate_sooner():
    model, actor = duck.load(duck.cache_dir())
    baseline, candidate = [
        duck_fast.fast_trial(model, actor, 0.15, 160, name)
        for name in ("baseline", "candidate")
    ]
    assert baseline["outcome"] == "fell" and candidate["outcome"] == "finished"
    for row in (baseline, candidate):
        assert row["speed_mps"] == 0.15 and row["delay_ms"] == 160
        assert row["motion_samples"][0] == {"t": 0.0, "x": 0.0}
        assert row["motion_samples"][-1]["x"] == pytest.approx(
            row["forward_m"], abs=1e-5
        )

    def first_gate(row):
        return next(p["t"] for p in row["motion_samples"] if p["x"] >= 0.05)

    assert first_gate(candidate) < first_gate(baseline)
    common_tick = len(baseline["motion_samples"]) - 1
    assert candidate["motion_samples"][common_tick]["x"] > baseline["forward_m"]


@pytest.mark.skipif(
    importlib.util.find_spec("onnxruntime") is None
    or not all((duck.cache_dir() / f).is_file() for f in duck.FILES),
    reason="requires pinned public duck assets and ONNX Runtime",
)
def test_accelerating_a_moving_duck_does_not_apply_an_extra_launch_pulse():
    model, actor = duck.load(duck.cache_dir())
    before, after = [
        duck_fast.fast_trial(
            model, actor, 0.18, 160, mode, initial_speed=0.12, step_at_s=2
        )
        for mode in ("baseline", "candidate")
    ]
    assert before["outcome"] == after["outcome"] == "finished"

    def post_step_speed(row):
        at_step = row["motion_samples"][2 * duck.CONTROL_HZ]["x"]
        return (row["forward_m"] - at_step) / (row["end_s"] - 2)

    assert post_step_speed(after) > post_step_speed(before)
