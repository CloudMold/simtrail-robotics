from itertools import product

import pytest

from simtrail.fault_diagnosis import Diagnoser, diagnose


PROBES = ("quiet", "load", "reverse")
LABELS = ("normal", "drag", "delay")
CENTERS = {
    "quiet": {"normal": 0, "drag": 0, "delay": 0},
    "load": {"normal": 0, "drag": 5, "delay": -5},
    "reverse": {"normal": 0, "drag": 1, "delay": 1},
}


def make_model():
    examples = [
        {
            "label": label,
            "profile": probe,
            "features": {"rms": CENTERS[probe][label] + noise},
        }
        for probe, label, noise in product(PROBES, LABELS, [-0.01, 0, 0.01])
    ]
    return Diagnoser.fit(examples, PROBES)


def test_active_looks_only_at_requested_signals_and_stops_early():
    model = make_model()
    seen = []

    def observe(probe):
        assert probe not in seen
        seen.append(probe)
        return {"rms": CENTERS[probe]["delay"]}

    result = diagnose(model, observe)
    assert seen[0] == "load"
    assert [s["profile"] for s in result["steps"]] == seen
    assert result["diagnosis"] == "delay" and result["probes_used"] == len(seen) == 2
    assert result["steps"][0]["expected_gain_bits"] > 0
    assert result["steps"][0]["evidence"][0]["feature"] == "rms"


def test_strategies_use_same_decoder_and_budget_for_same_probes():
    model = make_model()
    obs = lambda probe: {"rms": CENTERS[probe]["normal"]}
    for method in ("active", "random"):
        adaptive = diagnose(model, obs, method=method, seed=27)
        order = [step["profile"] for step in adaptive["steps"]]
        forced = diagnose(model, obs, method="fixed", budget=len(order), order=order)
        assert adaptive == forced
    assert diagnose(model, obs, budget=1)["diagnosis"] == "unknown"


def test_abstains_on_novel_or_ambiguous_signatures():
    model = make_model()
    result = diagnose(model, lambda p: {"rms": 320.0}, method="fixed")
    assert (
        result["diagnosis"] == "unknown" and result["reason"] == "insufficient_support"
    )
    ambiguous = diagnose(
        model,
        lambda p: {"rms": 0.0 if p == "quiet" else 1.0},
        method="fixed",
        order=("quiet", "reverse"),
        budget=2,
    )
    assert ambiguous["diagnosis"] == "unknown"


def test_bad_inputs_and_random_reproducibility():
    model = make_model()
    obs = lambda p: {"rms": 10000}
    assert diagnose(model, obs, method="random", seed=87) == diagnose(
        model, obs, method="random", seed=87
    )
    for params in (
        {"budget": 4},
        {"method": "bad"},
        {"order": ["quiet"]},
        {"method": "fixed", "order": ("quiet", "load", "load")},
    ):
        with pytest.raises(ValueError):
            diagnose(model, obs, **params)
    for bad in ({"rms": float("nan")}, {"rms": True}, {"rms": 0, "hidden": 1}):
        with pytest.raises(ValueError):
            diagnose(model, lambda _: bad)
