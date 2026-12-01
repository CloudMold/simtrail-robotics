"""Measure fast walking and response using a frozen controller on public inputs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from . import duck


DEVELOPMENT = (0.15, 0.18, 0.20)
HOLDOUT = (0.16, 0.17, 0.19, 0.21)
DELAYS = (140, 160, 180)
CONTROLLERS = ("baseline", "candidate")
DATA = Path(__file__).parent / "web/duck/fast.json"


def summarize(record):
    """Score both arms from measured world-X position on the same clock."""
    samples = record["motion_samples"]
    origin = samples[0]["x"]
    for metres, name in ((0.10, "first_gate_s"), (1.0, "first_meter_s")):
        record[name] = next(
            (p["t"] for p in samples if p["x"] - origin >= metres), None
        )
    record["mean_speed_mps"] = round(record["forward_m"] / duck.DURATION, 6)
    record["finished_mean_mps"] = (
        record["mean_speed_mps"] if record["outcome"] == "finished" else None
    )
    return record


def brief(record):
    return {k: v for k, v in record.items() if k not in ("frames", "motion_samples")}


def step_response(stepped, constant, step_at=2):
    """Time to a sustained incremental speed of 2 cm/s versus an unchanged command."""
    reference = {p["t"]: p["x"] for p in constant["motion_samples"]}
    moved = {p["t"]: p["x"] for p in stepped["motion_samples"]}
    streak = 0
    first = None
    # Ten control ticks of signed forward displacement, five consecutive confirmations.
    for t in sorted(moved.keys() & reference.keys()):
        start = round(t - 0.2, 3)
        if start < step_at or start not in moved or start not in reference:
            continue
        delta_v = ((moved[t] - moved[start]) - (reference[t] - reference[start])) / 0.2
        if delta_v >= 0.02:
            streak += 1
            if streak == 1:
                first = round(t - step_at, 3)
            if streak == 5:
                return first
        else:
            streak = 0
    return None


def build(root):
    from .duck_fast import WEIGHTS_SHA256, fast_trial

    model, actor = duck.load(root)

    def run(speed, delay, controller, **options):
        return summarize(fast_trial(model, actor, speed, delay, controller, **options))

    trials = [run(speed, 160, c) for speed in DEVELOPMENT for c in CONTROLLERS]
    holdout = [
        brief(run(speed, lag, c))
        for speed in HOLDOUT
        for lag in DELAYS
        for c in CONTROLLERS
    ]
    step = []
    for split, old, new, when in (
        ("development", 0.12, 0.18, 2.0),
        ("holdout", 0.10, 0.16, 1.6),
        ("holdout", 0.14, 0.19, 2.4),
    ):
        for c in CONTROLLERS:
            stepped = run(new, 160, c, initial_speed=old, step_at_s=when)
            steady = run(old, 160, c, initial_speed=old, step_at_s=when)
            step.append(
                {
                    "split": split,
                    "controller": c,
                    "step_at_s": when,
                    "from_mps": old,
                    "to_mps": new,
                    "response_s": step_response(stepped, steady, when),
                    "outcome": stepped["outcome"],
                    "end_s": stepped["end_s"],
                    "steady_outcome": steady["outcome"],
                    "step_forward_m": stepped["forward_m"],
                    "steady_forward_m": steady["forward_m"],
                    "step_motion": stepped["motion_samples"],
                    "steady_motion": steady["motion_samples"],
                }
            )
    return {
        "schema": "simtrail.duck-speed/1",
        "model": "Open Duck Mini V2",
        "duration_s": duck.DURATION,
        "default_speed_mps": 0.15,
        "delay_ms": 160,
        "distance_gate_m": 0.10,
        "command_speeds_mps": list(DEVELOPMENT),
        "holdout_speeds_mps": list(HOLDOUT),
        "holdout_delays_ms": list(DELAYS),
        "sample_hz": duck.CONTROL_HZ,
        "frame_hz": 10,
        "observer_sha256": WEIGHTS_SHA256,
        "metrics": {
            "forward_m": "signed trunk displacement on world X, in metres",
            "mean_speed_mps": "terminal forward displacement / full 8-second budget",
            "first_gate_s": "first 50 Hz measurement at or beyond 0.10 m",
            "response_s": "first of five ticks with extra velocity >= 0.02 m/s "
            "over the previous 0.20 s vs matched constant-command run",
        },
        "source": {k: {"url": u, "sha256": h} for k, (u, h) in duck.FILES.items()},
        "trials": trials,
        "holdout": holdout,
        "step_response": step,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, help="Write a new full race recording.")
    p.add_argument(
        "--verify",
        action="store_true",
        help="Compare the complete rerun with the published recording.",
    )
    args = p.parse_args(argv)
    if not (args.out or args.verify):
        p.error("choose --out or --verify")
    if args.out and args.out.resolve() == DATA.resolve():
        p.error("choose a separate output file")
    try:
        root = duck.cache_dir()
        duck.fetch(root)
        result = build(root)
        encoded = (
            json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n"
        ).encode()
        if args.out:
            args.out.write_bytes(encoded)
        if args.verify and result != json.loads(DATA.read_bytes()):
            print(
                "Rerun differs from the published trace. Use --out to inspect it.",
                file=sys.stderr,
            )
            return 1
        print(
            f"Completed {len(result['trials'])} showcase and {len(result['holdout'])} held-out runs, "
            f"plus {len(result['step_response'])} stepped/constant command pairs. SHA-256 {sha256(encoded).hexdigest()}"
        )
    except (OSError, ValueError) as exc:
        print(f"duck-race: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
