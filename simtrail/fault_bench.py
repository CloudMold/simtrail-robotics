"""Evaluate probe-selection policies against hidden, controlled MuJoCo faults."""

import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from itertools import permutations
import json
import itertools
import math
from pathlib import Path
import random
import sys
import tempfile

from . import __version__, duck

MATRIX = Path(__file__).with_name("data") / "fault-matrix.json"
LABELS = ("normal", "imu_delay", "actuator_lag", "low_friction")
PARAMETERS = {
    "imu_delay": "imu_delay_ms",
    "actuator_lag": "actuator_delay_ms",
    "low_friction": "floor_friction",
}
HEALTHY = {"imu_delay_ms": 0, "actuator_delay_ms": 0, "floor_friction": 0.6}
METHODS = ("active", "fixed", "random")


def read_matrix():
    return json.loads(MATRIX.read_text(encoding="utf-8"))


def cases_for(matrix, split):
    cases = []
    if split == "challenge":
        cases = [("mixed", {**HEALTHY, **settings}) for settings in matrix[split]]
    else:
        group = matrix[split]
        for i, seed in enumerate(group["nuisance_seeds"]):
            for label in LABELS:
                settings = {**HEALTHY, "nuisance_seed": seed}
                if label in PARAMETERS:
                    field = PARAMETERS[label]
                    settings[field] = group[field][i]
                cases.append((label, settings))
    # IDs are display-only. The classifier receives neither IDs nor injection settings.
    random.Random(f"{matrix['shuffle_seed']}/{split}").shuffle(cases)
    prefix = {"calibration": "K", "development": "D", "holdout": "H", "challenge": "C"}[
        split
    ]
    return [
        {
            "id": f"{prefix}{i:02}",
            "split": split,
            "truth": label,
            "settings": settings,
        }
        for i, (label, settings) in enumerate(cases, 1)
    ]


def collect(matrix, splits, *, root=None):
    from . import fault_lab

    root = root or duck.cache_dir()
    duck.fetch(root)
    model, actor = duck.load(root)
    probes = matrix["probe_order"]
    if tuple(probes) != tuple(fault_lab.PROBES):
        raise ValueError("Probe definitions differ from the registered benchmark.")
    rows = []
    for split in splits:
        for case in cases_for(matrix, split):
            seed = case["settings"]["nuisance_seed"]
            fault = fault_lab.FaultSpec(**{k: case["settings"][k] for k in HEALTHY})
            measurements = {
                p: fault_lab.run_probe(model, actor, fault, p, nuisance_seed=seed)
                for p in probes
            }
            rows.append({**case, "measurements": measurements})
    return rows


def training_rows(rows):
    return [
        {
            "case_id": r["id"],
            "label": r["truth"],
            "profile": probe,
            "features": features,
        }
        for r in rows
        if r["split"] == "calibration"
        for probe, features in r["measurements"].items()
    ]


def blind_decision(diagnose, model, measurements, *, method, budget, order=None):
    """Deliver observations only on request. The experimental truth is not an argument."""
    seen = {}

    def observe(probe):
        if probe not in measurements or probe in seen or len(seen) >= budget:
            raise ValueError("Invalid, repeated, or over-budget probe request.")
        seen[probe] = dict(measurements[probe])
        return dict(seen[probe])

    kwargs = {"method": method, "budget": budget}
    if order is not None:
        kwargs["order"] = order
    result = diagnose(model, observe, **kwargs)
    if (
        result["diagnosis"] not in (*LABELS, "unknown")
        or result["probes_used"] != len(seen)
        or list(seen) != [step["profile"] for step in result["steps"]]
    ):
        raise ValueError("Decision does not match its requested observation history.")
    for step in result["steps"]:
        step["features"] = seen[step["profile"]]
    return result


def tally(truth, decision, budget):
    pred = decision["diagnosis"]
    correct = int(pred == truth)
    rejected = int(pred == "unknown")
    return {
        "correct": correct,
        "wrong": 1 - correct - rejected,
        "rejected": rejected,
        "probes": decision["probes_used"],
        "charged_probes": decision["probes_used"] if correct else budget,
        "normal_cases": int(truth == "normal"),
        "false_alarms": int(truth == "normal" and pred not in ("normal", "unknown")),
    }


def metrics(case_scores, *, challenge=False):
    n = len(case_scores)
    if not n:
        return {"cases": 0}
    totals = {key: math.fsum(c[key] for c in case_scores) for key in case_scores[0]}

    def rate(num, den):
        return round(num / den, 5) if den else None

    summary = {
        "cases": n,
        "correct": None if challenge else round(totals["correct"], 4),
        "wrong": round(totals["wrong"], 4),
        "rejected": round(totals["rejected"], 4),
        "accuracy": None if challenge else rate(totals["correct"], n),
        "coverage": rate(n - totals["rejected"], n),
        "reject_rate": rate(totals["rejected"], n),
        "mean_probes": rate(totals["probes"], n),
        "mean_charged_probes": None if challenge else rate(totals["charged_probes"], n),
        "normal_cases": int(round(totals["normal_cases"])),
        "normal_false_alarm_rate": rate(totals["false_alarms"], totals["normal_cases"]),
    }
    return summary


def mean_scores(scores):
    return {k: math.fsum(s[k] for s in scores) / len(scores) for k in scores[0]}


def select_fixed(model, diagnose, development, orders, budget):
    """Strong static baseline selected once on development, not default probe order."""
    best = None
    for order in orders:
        scores = [
            tally(
                case["truth"],
                blind_decision(
                    diagnose,
                    model,
                    case["measurements"],
                    method="fixed",
                    budget=budget,
                    order=order,
                ),
                budget,
            )
            for case in development
        ]
        avg = mean_scores(scores)
        key = (-avg["correct"], avg["wrong"], avg["charged_probes"], order)
        if best is None or key < best[0]:
            best = (key, order)
    return best[1]


def evaluate(rows, matrix, *, runtime, measurement_digest):
    from .fault_diagnosis import Diagnoser, diagnose

    probes, budget = tuple(matrix["probe_order"]), matrix["budget"]
    orders = list(permutations(probes, budget))
    model = Diagnoser.fit(training_rows(rows), probes)
    fixed_order = select_fixed(
        model,
        diagnose,
        [r for r in rows if r["split"] == "development"],
        orders,
        budget,
    )
    scores = {m: {"holdout": [], "challenge": []} for m in METHODS}
    output = []
    illustrated = random.Random(matrix["illustrated_random_seed"])
    for case in rows:
        split = case["split"]
        if split not in ("holdout", "challenge"):
            continue
        measurements = case["measurements"]
        active = blind_decision(
            diagnose, model, measurements, method="active", budget=budget
        )
        random_results = [
            blind_decision(
                diagnose,
                model,
                measurements,
                method="fixed",
                budget=budget,
                order=order,
            )
            for order in orders
        ]
        fixed = random_results[orders.index(fixed_order)]
        outcomes = [tally(case["truth"], r, budget) for r in random_results]
        for method, value in (
            ("active", tally(case["truth"], active, budget)),
            ("fixed", tally(case["truth"], fixed, budget)),
            ("random", mean_scores(outcomes)),
        ):
            scores[method][split].append(value)
        illustration = illustrated.randrange(len(orders))
        output.append(
            {
                **{k: v for k, v in case.items() if k != "measurements"},
                "results": {
                    "active": active,
                    "fixed": fixed,
                    "random": random_results[illustration],
                },
                "random_expectation": mean_scores(outcomes),
                "random_predictions": dict(
                    sorted(Counter(r["diagnosis"] for r in random_results).items())
                ),
                "illustrated_random_order": list(orders[illustration]),
            }
        )
    groups = {
        split: len(cases_for(matrix, split))
        for split in ("calibration", "development", "holdout", "challenge")
    }
    return {
        "schema": "simtrail.blind-diagnosis/1",
        "version": __version__,
        "labels": list(LABELS),
        "probes": list(probes),
        "budget": budget,
        "splits": groups,
        "cases": output,
        "metrics": {
            m: {s: metrics(scores[m][s], challenge=s == "challenge") for s in scores[m]}
            for m in METHODS
        },
        "protocol": {
            "fixed_order": list(fixed_order),
            "fixed_order_search_size": len(orders),
            "fixed_selection": "development only: most correct, then fewest wrong, lowest charged probes, lexicographic tie-break",
            "random_orders": len(orders),
            "random_summary": "Exact mean over uniform ordered draws without replacement. Each case shows one seeded illustration.",
            "probe_duration_s": 4,
            "generated_physics_probes": len(rows) * len(probes),
            "calibration_runs": groups["calibration"] * len(probes),
            "proxy_cost": "Each fresh reset is one decision probe; wrong or rejected known-class diagnoses are charged the full budget.",
            "mixed_scoring": "The classifier has only single-fault labels. For hidden multi-fault cases report abstentions and unsupported single-label calls separately.",
            "matrix_sha256": sha256(MATRIX.read_bytes()).hexdigest(),
            "matrix": matrix,
            "sources": {n: {"url": u, "sha256": h} for n, (u, h) in duck.FILES.items()},
            "runtime": runtime,
            "measurement_sha256": measurement_digest,
            "probe_descriptions": {
                "stand": "Hold a zero forward command",
                "crawl": "Constant 0.08 m/s",
                "stride": "Constant 0.18 m/s",
                "pulse": "Alternate 0.18/0.04 m/s every 0.4 s",
                "stop_go": "Stand, walk at 0.16 m/s, stop, then restart",
            },
        },
    }


def canonical_digest(value):
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return sha256(encoded.encode()).hexdigest()


def runtime_versions():
    return {n: version(n) for n in ("mujoco", "numpy", "onnxruntime")}


def observations(rows, matrix, runtime):
    """Portable, rectangular simulator output; labels come only from the scorer matrix."""
    from .fault_lab import FEATURE_NAMES

    if len({c["id"] for c in rows}) != len(rows):
        raise ValueError("Duplicate observation case id.")
    probes = matrix["probe_order"]
    features = list(FEATURE_NAMES)
    packed = {
        "schema": "simtrail.fault-observations/1",
        "probes": probes,
        "features": features,
        "matrix_digest": canonical_digest(matrix),
        "runtime": runtime,
        "case_observations": {
            case["id"]: [
                [case["measurements"][probe][f] for f in features] for probe in probes
            ]
            for case in rows
        },
    }
    packed["fingerprint"] = canonical_digest(packed)
    return packed


def unpack(packed, matrix):
    """Validate first, then reattach the fixed case matrix outside the diagnostic callback."""
    from .fault_lab import FEATURE_NAMES

    if (
        not isinstance(packed, dict)
        or packed.get("schema") != "simtrail.fault-observations/1"
    ):
        raise ValueError("Unsupported observation schema.")
    if packed.get("fingerprint") != canonical_digest(
        {k: v for k, v in packed.items() if k != "fingerprint"}
    ):
        raise ValueError("Observation fingerprint mismatch.")
    if packed.get("matrix_digest") != canonical_digest(matrix):
        raise ValueError("Observation case matrix has changed.")
    features, probes = packed.get("features"), packed.get("probes")
    if features != list(FEATURE_NAMES) or probes != matrix["probe_order"]:
        raise ValueError("Observation feature or probe order differs.")
    runtime = packed.get("runtime")
    if (
        not isinstance(runtime, dict)
        or set(runtime) != {"mujoco", "numpy", "onnxruntime"}
        or not all(isinstance(v, str) and v for v in runtime.values())
    ):
        raise ValueError("Missing simulator runtime versions.")
    table = packed.get("case_observations")
    cases = list(
        itertools.chain.from_iterable(
            cases_for(matrix, s)
            for s in ("calibration", "development", "holdout", "challenge")
        )
    )
    if not isinstance(table, dict) or set(table) != {case["id"] for case in cases}:
        raise ValueError("Missing or extra case observations.")
    for case in cases:
        readings = table[case["id"]]
        if not isinstance(readings, list) or len(readings) != len(probes):
            raise ValueError(f"Incomplete probe library for {case['id']}.")
        case["measurements"] = {}
        for profile, values in zip(probes, readings):
            if (
                not isinstance(values, list)
                or len(values) != len(features)
                or not all(type(x) in (float, int) and math.isfinite(x) for x in values)
            ):
                raise ValueError(f"Invalid features for {case['id']}/{profile}.")
            case["measurements"][profile] = dict(zip(features, values))
    return cases


def write_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as f:
        json.dump(record, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        f.write("\n")
        staged = Path(f.name)
    staged.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--verify",
        type=Path,
        help="Compare the complete regenerated JSON with this reference.",
    )
    parser.add_argument(
        "--observations-out",
        type=Path,
        help="Export all simulator measurements for offline evaluation.",
    )
    parser.add_argument(
        "--from-observations",
        type=Path,
        help="Evaluate frozen observations without simulation or downloads.",
    )
    args = parser.parse_args(argv)
    if not args.out and not args.verify:
        parser.error("choose --out and/or --verify")
    try:
        matrix = read_matrix()
        paths = [
            p.resolve()
            for p in (
                args.out,
                args.verify,
                args.observations_out,
                args.from_observations,
            )
            if p
        ]
        if len(paths) != len(set(paths)):
            raise ValueError("Use different paths for inputs, references and outputs.")
        if args.from_observations:
            if args.from_observations.stat().st_size > 4_000_000:
                raise ValueError("Observation input exceeds 4 MB.")
            packed = json.loads(args.from_observations.read_text(encoding="utf-8"))
        else:
            generated = collect(
                matrix, ("calibration", "development", "holdout", "challenge")
            )
            packed = observations(generated, matrix, runtime_versions())
        rows = unpack(packed, matrix)
        record = evaluate(
            rows,
            matrix,
            runtime=packed["runtime"],
            measurement_digest=packed["fingerprint"],
        )
        if args.observations_out:
            write_json(args.observations_out, packed)
        if args.out:
            write_json(args.out, record)
        if (
            args.verify
            and json.loads(args.verify.read_text(encoding="utf-8")) != record
        ):
            print("Diagnosis benchmark differs from reference.", file=sys.stderr)
            return 1
        print(json.dumps(record["metrics"], ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        print(f"fault-bench: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
