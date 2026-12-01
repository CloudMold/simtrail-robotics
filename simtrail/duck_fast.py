"""Causal IMU observer and short command feedforward for the simulated Open Duck."""

import argparse
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from . import duck

TRAIN_SPEEDS = (0.15, 0.18, 0.20)
RIDGE_LAMBDA = 3.0
FUSION = 0.5
LEAD_FRACTION = 0.30
LEAD_TICKS = 30
WEIGHTS = Path(__file__).with_name("data") / "duck-fast-observer.json"
WEIGHTS_SHA256 = "a40cab385b2dde367e533e16244f16907d02d453af50ea230e76494db2da9cf1"


def _features(speed, q, dq, history, contacts, phase):
    """Features available at inference. dq uses the actor's 0.05 scale."""
    return np.r_[
        q,
        dq,
        history[:28],
        contacts,
        np.sin(phase),
        np.cos(phase),
        np.sin(2 * phase),
        np.cos(2 * phase),
        speed,
    ]


def fit_observer(model, actor):
    """Identify the simulated sensor offline on three zero-delay development runs."""
    inputs, labels = [], []

    def collect(imu, speed, q, dq, history, contacts, phase):
        inputs.append(_features(speed, q, dq, history, contacts, phase))
        labels.append(imu.copy())
        return imu

    for speed in TRAIN_SPEEDS:
        rollout = duck._run_trial(model, actor, speed, 0, imu_filter=collect)
        if rollout["outcome"] != "finished":
            raise RuntimeError("Calibration rollout fell before the end of its window.")
    x = np.asarray(inputs)
    y = np.asarray(labels)
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 0.03)
    x = (x - center) / scale
    bias = y.mean(axis=0)
    weights = np.linalg.solve(
        x.T @ x + RIDGE_LAMBDA * np.eye(x.shape[1]), x.T @ (y - bias)
    )
    return {
        "schema": "simtrail.duck-imu-observer/1",
        "samples": len(y),
        "speeds_mps": list(TRAIN_SPEEDS),
        "ridge_lambda": RIDGE_LAMBDA,
        "features": [
            "joint_position_offsets[14]",
            "joint_velocities_x0.05[14]",
            "previous_two_raw_actions[28]",
            "foot_contacts[2]",
            "sin_phase",
            "cos_phase",
            "sin_double_phase",
            "cos_double_phase",
            "forward_actor_command_mps",
        ],
        "outputs": [
            "gyro_x",
            "gyro_y",
            "gyro_z",
            "accel_x_calibrated",
            "accel_y",
            "accel_z",
        ],
        "center": center.tolist(),
        "scale": scale.tolist(),
        "bias": bias.tolist(),
        "weights": weights.tolist(),
        "low": y.min(axis=0).tolist(),
        "high": y.max(axis=0).tolist(),
    }


@lru_cache(maxsize=1)
def _frozen_filter():
    raw = WEIGHTS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != WEIGHTS_SHA256:
        raise ValueError("Duck IMU observer does not match the frozen experiment.")
    params = json.loads(raw)
    center, scale, bias, weights, low, high = (
        np.asarray(params[key], dtype=np.float64)
        for key in ("center", "scale", "bias", "weights", "low", "high")
    )

    def estimate(delayed_imu, speed, q, dq, history, contacts, phase):
        feature = _features(speed, q, dq, history, contacts, phase)
        z = np.clip((feature - center) / scale, -4, 4)
        predicted = np.clip(z @ weights + bias, low, high)
        return (1 - FUSION) * delayed_imu + FUSION * predicted

    return estimate


def _command(tick, speed, initial_speed, step_tick, lead):
    """Apply transient lead only on a rest launch; moving steps take effect immediately."""
    if step_tick and tick < step_tick:
        target, old, elapsed = initial_speed, 0.0, tick - 1
    else:
        target = speed
        old = initial_speed if step_tick else 0.0
        elapsed = tick - (step_tick or 1)
    if not lead or old > 0:
        return target
    increment = max(target - old, 0.0)
    return target + increment * LEAD_FRACTION * max(0.0, 1.0 - elapsed / LEAD_TICKS)


def fast_trial(
    model, actor, speed, delay, controller, *, initial_speed=0.0, step_at_s=0.0
):
    """Run a requested speed on the unchanged actor and unchanged contact dynamics.

    A time-zero step starts at the first actor call, after one 20 ms physics interval
    common to both methods. Later steps take effect at the named controller tick.
    motion_samples is measured forward displacement at 50 Hz (for scoring only).
    """
    if controller not in ("baseline", "candidate"):
        raise ValueError("controller must be baseline or candidate")
    if any(not math.isfinite(v) or not 0 <= v <= 0.35 for v in (initial_speed, speed)):
        raise ValueError("Speed must be within 0–0.35 m/s.")
    period_ms = 1000 // duck.CONTROL_HZ
    if type(delay) is not int or not 0 <= delay <= 1000 or delay % period_ms:
        raise ValueError("Delay must be a multiple of 20 ms within 0–1000 ms.")
    if not math.isfinite(step_at_s) or not 0 <= step_at_s < duck.DURATION:
        raise ValueError("The speed step must occur inside the trial window.")
    step_tick = round(step_at_s * duck.CONTROL_HZ)
    if not math.isclose(step_tick / duck.CONTROL_HZ, step_at_s, abs_tol=1e-9):
        raise ValueError("The speed step must be aligned to a control tick.")
    candidate = controller == "candidate"

    def command(tick):
        return _command(tick, speed, initial_speed, step_tick, candidate)

    result = duck._run_trial(
        model,
        actor,
        speed,
        delay,
        command=command,
        imu_filter=_frozen_filter() if candidate else None,
        record_motion=True,
    )
    result.update(
        controller=controller, initial_speed_mps=initial_speed, step_at_s=step_at_s
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    fit = sub.add_parser(
        "fit", help="Fit the observer offline from pinned public inputs."
    )
    fit.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.resolve() == WEIGHTS.resolve():
        parser.error("Choose another output path to preserve the frozen observer.")
    duck.fetch(duck.cache_dir())
    params = fit_observer(*duck.load(duck.cache_dir()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(params, separators=(",", ":"), allow_nan=False) + "\n"
    )
    print(f"Fitted {params['samples']} observations: {args.out}")


if __name__ == "__main__":
    main()
