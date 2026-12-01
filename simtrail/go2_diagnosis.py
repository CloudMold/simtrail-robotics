"""Transfer the blind diagnosis procedure to a separately calibrated quadruped.

Run with the optional Go2 extra. Fetch model and policy once with
python -m simtrail.go2 fetch before running this benchmark.
"""

import argparse
import itertools
import json
from pathlib import Path
from importlib.metadata import version

import mujoco
import numpy as np

from .go2 import FILES, Go2

PROBES = ("stand", "stride", "turn")
LABELS = ("normal", "low_friction", "torque_derating")
FEATURES = (
    "roll_rate_rms",
    "pitch_rate_rms",
    "yaw_rate_rms",
    "joint_offset_rms",
    "encoder_speed_rms",
    "encoder_speed_change_rms",
)
TICKS = 120
BUDGET = 2


def _new_body(friction, torque_nm, nuisance_seed):
    # An empty 8 m square, stationary start, no navigation planner.
    world = {"bounds": [-4, -4, 4, 4], "start": [0, 0], "obstacles": []}
    body = Go2(world)
    if friction is not None:
        # Upstream foot geoms have higher contact priority than the floor.
        for leg in ("FL", "FR", "RL", "RR"):
            body.model.geom(leg).friction[0] = friction
    if torque_nm is not None:
        limits = body.model.actuator_ctrlrange
        limits[:, 0] = np.maximum(limits[:, 0], -torque_nm)
        limits[:, 1] = np.minimum(limits[:, 1], torque_nm)
    rng = np.random.default_rng(nuisance_seed)
    body.data.qpos[body._positions] += rng.uniform(-0.012, 0.012, 12)
    body.data.qvel[body._velocities] = rng.uniform(-0.04, 0.04, 12)
    mujoco.mj_forward(body.model, body.data)
    return body


def run_probe(probe, friction, torque_nm, nuisance_seed):
    """Observe only body angular rate and leg encoder signals for 2.4 s."""
    if probe not in PROBES:
        raise ValueError(f"unknown Go2 probe {probe!r}")
    body = _new_body(friction, torque_nm, nuisance_seed)
    try:
        angular, position, velocity = [], [], []
        for i in range(TICKS):
            moving = 15 <= i < 95
            v = 0.48 if moving and probe == "stride" else 0.0
            w = 1.1 if moving and probe == "turn" else 0.0
            body.step(v, w)
            angular.append(body.data.qvel[3:6].copy())  # body-frame gyro surrogate
            position.append(body.data.qpos[body._positions].copy() - body._neutral)
            velocity.append(body.data.qvel[body._velocities].copy())

        def rms(values):
            return float(np.sqrt(np.mean(np.square(values))))

        rates = np.asarray(angular)
        values = [
            *(rms(rates[:, i]) for i in range(3)),
            rms(position),
            rms(velocity),
            rms(np.diff(velocity, axis=0)),
        ]
        return dict(zip(FEATURES, values))
    finally:
        body.close()


def _conditions(split):
    # Fixed before scoring; use common nuisance seeds across all three classes.
    # The classifier sees neither these parameters nor the nuisance seed.
    levels = {
        "calibration": ([0.045, 0.12, 0.20], [5.0, 9.0, 13.0], range(10, 16)),
        "development": ([0.065, 0.14, 0.19], [6.0, 10.0, 12.0], range(30, 33)),
        "held_out": ([0.075, 0.15, 0.18], [7.0, 10.5, 11.5], range(50, 56)),
    }
    mu, torque, seeds = levels[split]
    for i, seed in enumerate(seeds):
        for label in LABELS:
            yield (
                label,
                (mu[i % 3] if label == "low_friction" else None),
                (torque[i % 3] if label == "torque_derating" else None),
                seed,
            )


def collect():
    data = {}
    for split in ("calibration", "development", "held_out"):
        data[split] = [
            {
                "truth": lab,
                "foot_mu": mu,
                "torque_limit_nm": tor,
                "nuisance_seed": seed,
                "measurements": {p: run_probe(p, mu, tor, seed) for p in PROBES},
            }
            for lab, mu, tor, seed in _conditions(split)
        ]
    return data


def score(data):
    from .fault_diagnosis import Diagnoser, diagnose

    training = [
        {"label": case["truth"], "profile": probe, "features": features}
        for case in data["calibration"]
        for probe, features in case["measurements"].items()
    ]
    model = Diagnoser.fit(training, PROBES)
    orders = list(itertools.permutations(PROBES, BUDGET))

    def evaluate(case, order=None):
        cache = case["measurements"]
        seen = []

        def observe(probe):
            if probe in seen or len(seen) >= BUDGET:
                raise RuntimeError("Invalid probe request")
            seen.append(probe)
            return dict(cache[probe])

        answer = diagnose(
            model,
            observe,
            method="active" if order is None else "fixed",
            budget=BUDGET,
            order=order,
        )
        return {
            "diagnosis": answer["diagnosis"],
            "reason": answer["reason"],
            "probes": seen,
        }

    def counts(pairs):
        return {
            "correct": sum(pred == truth for truth, pred in pairs),
            "wrong": sum(pred not in (truth, "unknown") for truth, pred in pairs),
            "abstained": sum(pred == "unknown" for _, pred in pairs),
        }

    def quality(order):
        result = counts(
            [
                (case["truth"], evaluate(case, order)["diagnosis"])
                for case in data["development"]
            ]
        )
        return (-result["correct"], result["wrong"], order)

    fixed = min(orders, key=quality)
    scored = []
    random_pairs = []
    for case in data["held_out"]:
        for order in orders:
            random_pairs.append((case["truth"], evaluate(case, order)["diagnosis"]))
        scored.append(
            {k: v for k, v in case.items() if k != "measurements"}
            | {"active": evaluate(case), "fixed": evaluate(case, fixed)}
        )
    metrics = {
        method: counts([(c["truth"], c[method]["diagnosis"]) for c in scored])
        for method in ("active", "fixed")
    }
    metrics["random_mean"] = {
        k: v / len(orders) for k, v in counts(random_pairs).items()
    }
    return {
        "schema": "simtrail.go2-diagnosis/1",
        "robot": "go2",
        "probe_budget": BUDGET,
        "assets": {
            name: {"url": url, "sha256": digest}
            for name, (url, digest) in FILES.items()
        },
        "versions": {name: version(name) for name in ("mujoco", "numpy", "torch")},
        "split_settings": {
            split: [
                {
                    "label": lab,
                    "foot_mu": mu,
                    "torque_limit_nm": tor,
                    "nuisance_seed": seed,
                }
                for lab, mu, tor, seed in _conditions(split)
            ]
            for split in ("calibration", "development")
        },
        "observation_seconds_per_probe": TICKS * Go2.dt,
        "probes": list(PROBES),
        "features": list(FEATURES),
        "fixed_order": list(fixed),
        "labels": list(LABELS),
        "n_calibration": len(data["calibration"]),
        "n_development": len(data["development"]),
        "n_held_out": len(scored),
        "metrics": metrics,
        "cases": scored,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    report = score(collect())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(report["metrics"]))


if __name__ == "__main__":
    main()
