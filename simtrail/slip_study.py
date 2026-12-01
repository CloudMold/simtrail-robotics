"""Blind follow-up: does a weight-transfer probe separate low traction from normal?"""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

from . import __version__, duck
from .fault_bench import (
    HEALTHY,
    LABELS,
    blind_decision,
    canonical_digest,
    cases_for,
    read_matrix,
    runtime_versions,
    write_json,
)
from .fault_diagnosis import Diagnoser, diagnose
from .fault_lab import FEATURE_NAMES, FaultSpec, run_probe
from .slip_probe import (
    FK_FEATURES,
    MIN_CONTACT_PAIRS,
    PROBE_NAME,
    SUPPORT_COUNT,
    run_slip_probe,
)

HOLDOUT = Path(__file__).with_name("data") / "slip-holdout.json"
BASE = ("crawl", "stride", "pulse")
SHIFT = (PROBE_NAME, "stride", "pulse")
ARMS = {"baseline": BASE, "shift": SHIFT, "shift_fk": SHIFT}
ALL_PROBES = (*BASE, PROBE_NAME)


def matrix():
    original = read_matrix()
    holdout = json.loads(HOLDOUT.read_text())
    return {
        "calibration": original["calibration"],
        "holdout": holdout,
        "budget": 3,
        "shuffle_seed": 941319,
    }


def cases(spec):
    return cases_for(spec, "calibration") + cases_for(spec, "holdout")


def collect(spec):
    root = duck.cache_dir()
    duck.fetch(root)
    model, actor = duck.load(root)
    table = {}
    for case in cases(spec):
        settings = case["settings"]
        seed = settings["nuisance_seed"]
        fault = FaultSpec(**{key: settings[key] for key in HEALTHY})
        signals = {
            name: run_probe(model, actor, fault, name, nuisance_seed=seed)
            for name in BASE
        }
        signals[PROBE_NAME] = run_slip_probe(model, actor, fault, nuisance_seed=seed)
        table[case["id"]] = signals
    packed = {
        "schema": "simtrail.slip-observations/1",
        "matrix_digest": canonical_digest(spec),
        "runtime": runtime_versions(),
        "case_observations": table,
    }
    packed["fingerprint"] = canonical_digest(packed)
    return packed


def validate(packed, spec):
    if (
        packed.get("schema") != "simtrail.slip-observations/1"
        or packed.get("matrix_digest") != canonical_digest(spec)
        or packed.get("fingerprint")
        != canonical_digest({k: v for k, v in packed.items() if k != "fingerprint"})
    ):
        raise ValueError("Observation schema, case matrix or fingerprint mismatch.")
    table = packed["case_observations"]
    if set(table) != {c["id"] for c in cases(spec)}:
        raise ValueError("Case observations incomplete.")
    for measured in table.values():
        if set(measured) != set(ALL_PROBES):
            raise ValueError("Probe observations incomplete.")
        for name, signals in measured.items():
            fields = set(FEATURE_NAMES)
            if name == PROBE_NAME:
                n = signals.get(SUPPORT_COUNT)
                if (
                    type(n) not in (int, float)
                    or not math.isfinite(n)
                    or not float(n).is_integer()
                    or n < 0
                ):
                    raise ValueError("Invalid double-support count.")
                fields.add(SUPPORT_COUNT)
                if n >= MIN_CONTACT_PAIRS:
                    fields.update(FK_FEATURES)
            if set(signals) != fields or not all(
                type(v) in (float, int) and math.isfinite(v) for v in signals.values()
            ):
                raise ValueError("Invalid sensor observations.")


def arm_view(measured, arm):
    # This precomputed file is just a counterfactual observation library. Only
    # blind_decision's charged callback may deliver a probe to the classifier.
    view = {}
    for p in ARMS[arm]:
        if p == PROBE_NAME and arm == "shift_fk":
            view[p] = dict(measured[p])
        else:
            view[p] = {name: measured[p][name] for name in FEATURE_NAMES}
    return view


def available(features):
    return features[SUPPORT_COUNT] >= MIN_CONTACT_PAIRS


def decide(arm, model, measured):
    view = arm_view(measured, arm)
    # Every augmented arm starts by requesting and paying for this probe. An
    # absent FK estimate is evidence unavailable, not a measured zero-slip.
    if arm == "shift_fk" and not available(view[PROBE_NAME]):
        return {
            "diagnosis": "unknown",
            "reason": "insufficient_double_support",
            "probes_used": 1,
            "steps": [{"profile": PROBE_NAME, "features": view[PROBE_NAME]}],
        }
    return blind_decision(
        diagnose, model, view, method="fixed", budget=3, order=ARMS[arm]
    )


def summarize(rows, arm):
    confusion = {label: {key: 0 for key in (*LABELS, "unknown")} for label in LABELS}
    used = 0
    for row in rows:
        prediction = row["results"][arm]
        confusion[row["truth"]][prediction["diagnosis"]] += 1
        used += prediction["probes_used"]
    n = len(rows)
    correct = sum(confusion[label][label] for label in LABELS)
    unknown = sum(confusion[label]["unknown"] for label in LABELS)
    false_alarms = sum(
        confusion["normal"][label] for label in LABELS if label != "normal"
    )
    return {
        "cases": n,
        "correct": correct,
        "wrong": n - correct - unknown,
        "rejected": unknown,
        "mean_probes": round(used / n, 5),
        "normal_false_alarms": false_alarms,
        "friction_hits": confusion["low_friction"]["low_friction"],
        "friction_cases": sum(confusion["low_friction"].values()),
        "friction_as_normal": confusion["low_friction"]["normal"],
        "confusion": confusion,
    }


def evaluate(packed, spec):
    validate(packed, spec)
    records = cases(spec)
    table = packed["case_observations"]
    models = {}
    dropped = Counter()
    for arm, order in ARMS.items():
        training = []
        for case in records:
            if case["split"] != "calibration":
                continue
            for p, features in arm_view(table[case["id"]], arm).items():
                if arm == "shift_fk" and p == PROBE_NAME and not available(features):
                    dropped[case["truth"]] += 1
                    continue
                training.append(
                    {"label": case["truth"], "profile": p, "features": features}
                )
        models[arm] = Diagnoser.fit(training, order)
    heldout = []
    for case in records:
        if case["split"] == "holdout":
            measurements = table[case["id"]]
            result = {
                arm: decide(arm, model, measurements) for arm, model in models.items()
            }
            heldout.append({**case, "results": result})
    return {
        "schema": "simtrail.slip-study/1",
        "version": __version__,
        "matrix": spec,
        "observation_digest": packed["fingerprint"],
        "runtime": packed["runtime"],
        "sources": {
            name: {"url": url, "sha256": digest}
            for name, (url, digest) in duck.FILES.items()
        },
        "arms": {name: list(probes) for name, probes in ARMS.items()},
        "features_added": [SUPPORT_COUNT, *FK_FEATURES],
        "minimum_contact_pairs": MIN_CONTACT_PAIRS,
        "calibration_shift_fk_missing_by_label": dict(sorted(dropped.items())),
        "metrics": {arm: summarize(heldout, arm) for arm in ARMS},
        "cases": heldout,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("out", "observations-out", "from-observations", "verify"):
        parser.add_argument("--" + flag, type=Path)
    args = parser.parse_args(argv)
    if not (args.out or args.verify):
        parser.error("choose --out and/or --verify")
    try:
        paths = [p.resolve() for p in vars(args).values() if p]
        if len(paths) != len(set(paths)):
            raise ValueError("Use separate input and output paths.")
        spec = matrix()
        packed = (
            json.loads(args.from_observations.read_text())
            if args.from_observations
            else collect(spec)
        )
        record = evaluate(packed, spec)
        if args.observations_out:
            write_json(args.observations_out, packed)
        if args.out:
            write_json(args.out, record)
        if args.verify and json.loads(args.verify.read_text()) != record:
            print("Slip study differs from reference.", file=sys.stderr)
            return 1
        print(json.dumps(record["metrics"], indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"slip-study: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
