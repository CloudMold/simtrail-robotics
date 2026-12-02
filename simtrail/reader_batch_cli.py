"""Register, capture, and replay a predeclared set of video timing trials."""

import hashlib
from argparse import ArgumentTypeError
from pathlib import Path

from .intake import parse_input, read_input
from .quality_evidence import _portable_ref


def configure(actions):
    protocol = actions.add_parser(
        "protocol",
        help="Draft a registration from an identified timing manifest and a quality criterion.",
    )
    protocol.add_argument("--timing-manifest", type=Path, required=True)
    protocol.add_argument("--quality-plan", type=Path, required=True)
    protocol.add_argument("--check", required=True)
    protocol.add_argument("--reader", action="append", required=True, dest="readers")
    protocol.add_argument("--rounds", type=int, default=2)
    protocol.add_argument("--stimulus-definition", required=True)
    protocol.add_argument("--response-definition", required=True)
    protocol.add_argument(
        "--error-bound-ns",
        type=int,
        help="Additional uncertainty in elapsed time; omit if unknown.",
    )
    protocol.add_argument(
        "--calibration",
        type=Path,
        help="JSON attachment descriptor with calibration_id, ref and sha256.",
    )
    enrollment = actions.add_parser(
        "register", help="Freeze a registration on this station before acquisition."
    )
    acquisition = actions.add_parser(
        "acquisition",
        help="Prepare video metadata for a trial from a frozen registration.",
    )
    acquisition.add_argument("--trial", required=True)
    acquisition.add_argument("--clock-id", required=True)
    plan = actions.add_parser(
        "batch-plan",
        help="Prepare a reader plan from the registered protocol and available frame sequences.",
    )
    plan.add_argument("sequences", nargs="+")
    batch = actions.add_parser(
        "batch",
        help="Save an index linking the frozen registration to the raw batch evidence.",
    )
    batch.add_argument("--plan-ref", required=True)
    batch.add_argument("sheets", nargs="*")
    replay = actions.add_parser(
        "replay",
        help="Recalculate a batch result against the station registry and original measured frames.",
    )
    replay.add_argument("index_ref")
    replay.add_argument("--expect-index-sha256", required=True)
    replay.add_argument("--format", choices=("json", "html"), default="json")
    station_plan = actions.add_parser(
        "station-plan",
        help="Create a separate shadow inspection stage for one registered video criterion.",
    )
    station_plan.add_argument("--profile", required=True)
    station_plan.add_argument("--stage", required=True)
    station_plan.add_argument("--check", required=True)
    station_plan.add_argument("--label", required=True)
    station_plan.add_argument("--basis", required=True)
    capture = actions.add_parser(
        "capture",
        help="Prepare a station capture linking a recomputed batch to the matching criterion.",
    )
    capture.add_argument("--quality-plan", type=Path, required=True)
    capture.add_argument("--check", required=True)
    capture.add_argument(
        "--recorded-at",
        required=True,
        help="Actual collection completion timestamp including timezone.",
    )
    capture.add_argument("index_ref")
    capture.add_argument("--expect-index-sha256", required=True)
    for sub in (enrollment, acquisition, plan, batch, replay, station_plan, capture):
        sub.add_argument("--registration", type=Path, required=True)
        sub.add_argument("--registry", type=Path, required=True)
    for sub in (plan, batch, replay, capture):
        sub.add_argument("--evidence-root", type=Path, required=True)
    for sub in (protocol, acquisition, plan, batch, station_plan, capture):
        sub.add_argument("--out", type=Path, required=True)
    replay.add_argument("--out", type=Path)


def _protocol(args):
    from .quality import validate_plan
    from .quality_timing import _validate_manifest
    from .reader_batch import validate_registration
    from .reader_cli import _deadline

    selected = validate_plan(read_input(args.quality_plan))
    manifest = read_input(args.timing_manifest)
    _validate_manifest(manifest)
    identity = manifest["identity"]
    rule = next((r for r in selected["checks"] if r["id"] == args.check), {})
    if not (
        rule.get("kind") == "numeric"
        and rule.get("stat") in ("p90", "p95")
        and rule.get("unit") == "ms"
        and rule.get("upper", {}).get("inclusive") is True
        and rule.get("lower") in (None, {"value": 0, "inclusive": True})
    ):
        raise ValueError(
            "Choose a nonnegative latency criterion with a p90/p95 inclusive upper limit in ms."
        )
    if (
        any(
            selected[k] != identity[k]
            for k in ("hardware_revision", "fixture_id", "fixture_revision")
        )
        or rule["source"] != identity["source"]
        or len(manifest["trial_ids"]) < rule["min_samples"]
        or (
            "observation_ms" in rule
            and rule["observation_ms"] != manifest["observation_ms"]
        )
    ):
        raise ValueError(
            "Timing manifest has incompatible identity, observation window or trial count."
        )
    try:
        deadline = _deadline(str(rule["upper"]["value"]))
    except ArgumentTypeError as exc:
        raise ValueError(str(exc)) from exc
    reg = {
        "schema": "simtrail.reader-batch-registration/1",
        **identity,
        "trial_ids": manifest["trial_ids"],
        "statistic": rule["stat"],
        "deadline_ns": deadline,
        "readers": args.readers,
        "rounds": args.rounds,
        "stimulus_definition": args.stimulus_definition,
        "response_definition": args.response_definition,
        "error_bound_ns": args.error_bound_ns,
        "calibration": read_input(args.calibration) if args.calibration else None,
    }
    validate_registration(reg)
    return reg


def execute(args):
    from . import reader_batch_evidence as evidence
    from . import reader_registry as registry
    from .reader_batch import policy_digest
    from .reader_cli import _json, _write_new, make_plan

    if args.action == "protocol":
        _write_new(args.out, _json(_protocol(args)))
        return 0
    with args.registration.open("rb") as stream:
        raw = stream.read(2_000_001)
    reg = parse_input(raw)
    if args.action == "register":
        receipt = registry.register(args.registry, raw)
        print(
            _json(
                {k: v for k, v in receipt.items() if k != "registration"}
                | {"policy_sha256": policy_digest(reg)}
            )
        )
        return 0
    if not isinstance(reg, dict) or not all(
        isinstance(reg.get(k), str) for k in ("source", "unit_id", "run_id")
    ):
        raise ValueError("Expected an identified trial registration.")
    receipt = registry.lookup(
        args.registry, reg["source"], reg["unit_id"], reg["run_id"]
    )
    digest = receipt["registration_sha256"]
    if digest != hashlib.sha256(raw).hexdigest():
        raise ValueError("Selected registration differs from the station registry.")
    if args.action == "acquisition":
        if (
            args.trial not in reg["trial_ids"]
            or not args.clock_id.strip()
            or not args.clock_id.isprintable()
        ):
            raise ValueError(
                "Choose a registered trial and an identified acquisition clock."
            )
        from .quality_readers import IDENTITY

        meta = {
            "schema": "simtrail.video-acquisition/1",
            **{k: reg[k] for k in IDENTITY},
            "case_id": args.trial,
            "clock_id": args.clock_id,
            "batch_binding": {"run_id": reg["run_id"], "registration_sha256": digest},
        }
        _write_new(args.out, _json(meta))
    elif args.action == "station-plan":
        from .quality import PLAN_SCHEMA, validate_plan

        rule = {
            "id": args.check,
            "label": args.label,
            "basis": args.basis,
            "source": reg["source"],
            "kind": "reader_batch",
            "batch_policy_sha256": policy_digest(reg),
        }
        plan = {
            "schema": PLAN_SCHEMA,
            "profile": args.profile,
            "stage": args.stage,
            **{
                k: reg[k]
                for k in ("hardware_revision", "fixture_id", "fixture_revision")
            },
            "checks": [rule],
        }
        _write_new(args.out, _json(validate_plan(plan)))
    elif args.action == "capture":
        from .inspection import _aware_time
        from .quality import template

        plan = read_input(args.quality_plan)
        data = template(plan)
        rule = next((r for r in plan["checks"] if r["id"] == args.check), {})
        if (
            rule.get("kind") != "reader_batch"
            or rule.get("batch_policy_sha256") != policy_digest(reg)
            or any(
                data[k] != reg[k]
                for k in (
                    "hardware_revision",
                    "fixture_id",
                    "fixture_revision",
                    "source",
                )
            )
        ):
            raise ValueError(
                "Selected station check does not match the registered device and batch policy."
            )
        if not _aware_time(args.recorded_at):
            raise ValueError("Supply the actual collection timestamp with a timezone.")
        if reg["source"] == "hardware":
            from datetime import datetime

            if datetime.fromisoformat(args.recorded_at) < datetime.fromisoformat(
                receipt["registered_at"]
            ):
                raise ValueError(
                    "Hardware capture cannot precede the station registration."
                )
        evidence.replay_batch(
            args.index_ref,
            expected_index_sha256=args.expect_index_sha256,
            evidence_root=args.evidence_root,
            expected_registration_sha256=digest,
        )
        data.update(
            unit_id=reg["unit_id"],
            run_id=reg["run_id"],
            firmware=reg["firmware"],
            recorded_at=args.recorded_at,
        )
        data["observations"][args.check] = {
            "source": reg["source"],
            "run_id": reg["run_id"],
            "evidence": {"ref": args.index_ref, "sha256": args.expect_index_sha256},
        }
        _write_new(args.out, _json(data))
    elif args.action == "batch-plan":
        parameters = {
            k: reg[k]
            for k in (
                "readers",
                "rounds",
                "stimulus_definition",
                "response_definition",
                "deadline_ns",
            )
        }
        plan = make_plan(
            args.sequences,
            args.evidence_root,
            {"study_id": reg["run_id"], **parameters},
            frozen_registration=reg,
            registration_sha256=digest,
        )
        _write_new(args.out, _json(plan))
    elif args.action == "batch":
        root = args.evidence_root.resolve(strict=True)
        reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
        index_ref = args.out.resolve().relative_to(root).as_posix()
        if not _portable_ref(index_ref):
            raise ValueError("Choose an index file inside the evidence directory.")
        index, report = evidence.build_batch(
            reg_ref,
            args.plan_ref,
            args.sheets,
            expected_registration_sha256=digest,
            evidence_root=root,
            run_id=reg["run_id"],
        )
        content = _json(index)
        _write_new(args.out, content)
        print(
            _json(
                {
                    "index_ref": index_ref,
                    "index_sha256": hashlib.sha256(content.encode()).hexdigest(),
                    "policy_sha256": policy_digest(reg),
                    "status": report["status"],
                }
            )
        )
    else:
        from .reader_batch_report import render

        report = evidence.replay_batch(
            args.index_ref,
            expected_index_sha256=args.expect_index_sha256,
            expected_registration_sha256=digest,
            evidence_root=args.evidence_root,
        )
        _write_new(args.out, render(report) if args.format == "html" else _json(report))
    return 0
