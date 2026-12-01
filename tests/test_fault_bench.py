import copy

import pytest

from simtrail import fault_bench as bench
from simtrail.fault_lab import FEATURE_NAMES


def synthetic_rows(matrix):
    return [
        {
            **case,
            "measurements": {
                p: {f: float(i) / 3 for i, f in enumerate(FEATURE_NAMES)}
                for p in matrix["probe_order"]
            },
        }
        for split in ("calibration", "development", "holdout", "challenge")
        for case in bench.cases_for(matrix, split)
    ]


def test_matrix_controls_case_mix_and_separates_seeds():
    matrix = bench.read_matrix()
    seeds = []
    for split, total in (("calibration", 24), ("development", 16), ("holdout", 32)):
        cases = bench.cases_for(matrix, split)
        assert len(cases) == total
        assert all(
            sum(c["truth"] == label for c in cases) == total // 4
            for label in bench.LABELS
        )
        by_class = [
            {c["settings"]["nuisance_seed"] for c in cases if c["truth"] == label}
            for label in bench.LABELS
        ]
        assert all(s == by_class[0] for s in by_class)
        assert all(not by_class[0] & previous for previous in seeds)
        seeds.append(by_class[0])
    challenges = bench.cases_for(matrix, "challenge")
    assert all(
        sum(c["settings"][k] != v for k, v in bench.HEALTHY.items()) >= 2
        for c in challenges
    )


def test_observation_bundle_checks_digest_and_is_rectangular():
    matrix = bench.read_matrix()
    rows = synthetic_rows(matrix)
    assert len({row["id"] for row in rows}) == len(rows) == 80
    runtime = {"mujoco": "3", "numpy": "2", "onnxruntime": "1"}
    p = bench.observations(rows, matrix, runtime)
    assert bench.unpack(p, matrix) == rows
    assert not set(("settings", "truth", "nuisance_seed")) & set(p["case_observations"])
    tampered = copy.deepcopy(p)
    tampered["case_observations"].pop(rows[0]["id"])
    with pytest.raises(ValueError, match="fingerprint"):
        bench.unpack(tampered, matrix)
    tampered["fingerprint"] = bench.canonical_digest(
        {k: v for k, v in tampered.items() if k != "fingerprint"}
    )
    with pytest.raises(ValueError, match="Missing or extra"):
        bench.unpack(tampered, matrix)


def test_gate_only_reads_requested_probe_and_refuses_over_budget():
    example = {"a": {"x": 1.0}, "b": {"x": 5.0}}

    def diagnose(model, get, *, method, budget):
        get("a")
        return {"diagnosis": "normal", "probes_used": 1, "steps": [{"profile": "a"}]}

    result = bench.blind_decision(diagnose, None, example, method="active", budget=1)
    assert result["steps"] == [{"profile": "a", "features": {"x": 1.0}}]

    def leak(model, get, *, method, budget):
        get("a")
        get("b")

    with pytest.raises(ValueError, match="over-budget"):
        bench.blind_decision(leak, None, example, method="active", budget=1)


def test_rejects_are_not_credited_as_correct_and_random_is_expectation():
    outcomes = [
        {"diagnosis": "normal", "probes_used": 2},
        {"diagnosis": "unknown", "probes_used": 3},
        {"diagnosis": "imu_delay", "probes_used": 2},
    ]
    avg = bench.mean_scores([bench.tally("normal", r, 3) for r in outcomes])
    measurements = bench.metrics([avg])
    assert measurements["accuracy"] == pytest.approx(1 / 3, abs=1e-5)
    assert measurements["coverage"] == pytest.approx(2 / 3, abs=1e-5)
    assert measurements["normal_false_alarm_rate"] == pytest.approx(1 / 3, abs=1e-5)
    assert measurements["mean_charged_probes"] == pytest.approx(8 / 3, abs=1e-5)
    assert bench.metrics([avg], challenge=True)["accuracy"] is None
