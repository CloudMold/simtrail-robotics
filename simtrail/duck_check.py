"""Fetch the public duck inputs, rerun the published trials and check the evidence."""

import argparse
import json
import math
from pathlib import Path
import sys

from .duck import cache_dir, fetch, sweep


def compare(reference, result):
    """Compare the experiment design and outcomes. Runtime versions are reported separately."""
    for field in (
        "schema",
        "source",
        "model",
        "duration_s",
        "fall",
        "delays_ms",
        "speeds_mps",
        "default_speed_mps",
    ):
        if reference[field] != result[field]:
            return [f"Different experiment field: {field}"]
    versions = {"numpy", "onnxruntime", "mujoco"}
    if any(
        reference["protocol"].get(k) != result["protocol"].get(k)
        for k in (reference["protocol"].keys() | result["protocol"].keys()) - versions
    ):
        return ["Different protocol"]
    expected = {(s, d) for s in reference["speeds_mps"] for d in reference["delays_ms"]}

    def index(doc):
        rows = {(row["speed_mps"], row["delay_ms"]): row for row in doc["trials"]}
        if rows.keys() != expected or len(rows) != len(doc["trials"]):
            raise ValueError("Missing, extra or duplicated speed/delay trial.")
        return rows

    baseline, rerun = index(reference), index(result)
    differences = []
    for case, before in baseline.items():
        after = rerun[case]
        if before["outcome"] != after["outcome"]:
            differences.append(f"{case}: {before['outcome']} -> {after['outcome']}")
        for key, limit in (
            ("end_s", 0.020001),
            ("fall_s", 0.020001),
            ("forward_m", 0.02),
            ("max_tilt_deg", 2.0),
        ):
            x, y = before[key], after[key]
            if x is None and y is None:
                continue
            if (
                x is None
                or y is None
                or not math.isclose(x, y, abs_tol=limit, rel_tol=0)
            ):
                differences.append(f"{case}: {key} changed from {x} to {y}")
    return differences


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Also require identical frames, metrics and library versions.",
    )
    parser.add_argument("--out", type=Path, help="Save the new trace for inspection.")
    args = parser.parse_args(argv)
    try:
        reference_path = Path(__file__).parent / "web/duck/trial.json"
        if args.out and args.out.resolve() == reference_path.resolve():
            raise ValueError(
                "Choose a new output path to preserve the published reference."
            )
        baseline = json.loads(reference_path.read_text())
        cache = cache_dir()
        fetch(cache)
        result = sweep(cache)
        if args.out:
            args.out.write_text(
                json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n"
            )
        differences = compare(baseline, result)
        exact = baseline == result
        if differences or (args.strict and not exact):
            for difference in differences:
                print(difference, file=sys.stderr)
            print("Duck sweep differs from the published reference.", file=sys.stderr)
            return 1
        print(
            f"{len(result['trials'])} public duck trials reproduced. "
            + (
                "All recorded frames and metrics match exactly."
                if exact
                else "Summary metrics match within the documented tolerances."
            )
        )
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"duck-check: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
