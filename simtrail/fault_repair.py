"""Score an intervention on new tasks with the diagnosed fault still present."""

import argparse
import hashlib
import json
from pathlib import Path

from . import duck


def compare_walks(before, after):
    """Treat a fall as the primary outcome and signed 8-second progress as secondary."""
    delta = round(after["forward_m"] - before["forward_m"], 5)
    if before["outcome"] != after["outcome"]:
        effect = "recovered" if after["outcome"] == "finished" else "new_fall"
    elif delta > 0.05:
        effect = "more_progress"
    elif delta < -0.05:
        effect = "less_progress"
    else:
        effect = "within_5cm"
    return {"effect": effect, "delta_forward_m": delta}


def build(report):
    from .fault_lab import FaultSpec, score_run

    if report.get("schema") != "simtrail.blind-diagnosis/1":
        raise ValueError("Expected a blind diagnosis report.")
    duck.fetch(duck.cache_dir())
    model, actor = duck.load(duck.cache_dir())
    rows = []
    for case in report["cases"]:
        # Selection sees only the diagnosis. The evaluator uses sealed settings
        # to reconstruct the same underlying fault on both sides of the test.
        prediction = case["results"]["active"]["diagnosis"]
        selected = prediction == "imu_delay"
        settings = dict(case["settings"])
        nuisance = settings.pop("nuisance_seed")
        fault = FaultSpec(**settings)
        for speed in (0.15, 0.18):
            options = dict(speed=speed, nuisance_seed=nuisance)
            before = score_run(model, actor, fault, repair=False, **options)
            after = score_run(model, actor, fault, repair=True, **options)
            rows.append(
                {
                    "id": case["id"],
                    "split": case["split"],
                    "truth": case["truth"],
                    "prediction": prediction,
                    "apply_by_diagnosis": selected,
                    "speed_mps": speed,
                    "unchanged": before,
                    "observer": after,
                    **compare_walks(before, after),
                }
            )
    if not rows:
        raise ValueError("No cases to evaluate.")
    decisions = {}
    for case in report["cases"]:
        outcomes = [r["effect"] for r in rows if r["id"] == case["id"]]
        if not any(r["apply_by_diagnosis"] for r in rows if r["id"] == case["id"]):
            verdict = "not_selected"
        elif any(effect in ("new_fall", "less_progress") for effect in outcomes):
            verdict = "regression"
        elif any(effect in ("recovered", "more_progress") for effect in outcomes):
            verdict = "verified_on_both_tasks"
        else:
            verdict = "no_measured_gain"
        decisions[case["id"]] = verdict
    groups = {}
    for split in sorted({r["split"] for r in rows}):
        tests = [r for r in rows if r["split"] == split]
        applied = [r for r in tests if r["apply_by_diagnosis"]]

        def summarize(which):
            results = [which(r) for r in tests]
            return {
                "finished": sum(x["outcome"] == "finished" for x in results),
                "episodes": len(results),
                "mean_forward_m": round(
                    sum(x["forward_m"] for x in results) / len(results), 4
                ),
            }

        groups[split] = {
            "applied": len(applied),
            "effects_among_applied": {
                k: sum(r["effect"] == k for r in applied)
                for k in (
                    "recovered",
                    "new_fall",
                    "more_progress",
                    "less_progress",
                    "within_5cm",
                )
            },
            "never_apply": summarize(lambda r: r["unchanged"]),
            "apply_by_diagnosis": summarize(
                lambda r: r["observer"] if r["apply_by_diagnosis"] else r["unchanged"]
            ),
            "always_apply_shadow": summarize(lambda r: r["observer"]),
        }
    digest = hashlib.sha256(
        json.dumps(
            report,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return {
        "schema": "simtrail.blind-repair/1",
        "diagnosis_sha256": digest,
        "policy": "active prediction == imu_delay; frozen v0.4 observer only, no launch boost",
        "protocol": {
            "seconds": 8,
            "speeds_mps": [0.15, 0.18],
            "progress_band_m": 0.05,
            "unselected_observer_trials": "offline shadow control",
        },
        "groups": groups,
        "case_decisions": decisions,
        "cases": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diagnosis", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--verify", type=Path, help="Check a complete regenerated intervention report."
    )
    args = parser.parse_args(argv)
    if not args.out and not args.verify:
        parser.error("Choose --out or --verify.")
    if args.out and args.out.resolve() in {
        p.resolve() for p in (args.diagnosis, args.verify) if p
    }:
        parser.error("Choose an output path separate from the inputs.")
    data = build(json.loads(args.diagnosis.read_text()))
    if args.out:
        from .fault_bench import write_json

        write_json(args.out, data)
    if args.verify and data != json.loads(args.verify.read_text()):
        print("Intervention report differs.")
        return 1
    print(json.dumps(data["groups"], indent=2))


if __name__ == "__main__":
    main()
