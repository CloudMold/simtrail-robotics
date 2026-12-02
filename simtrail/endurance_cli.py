"""Record, replay and file a continuous-operation inspection for one unit."""

import hashlib
from pathlib import Path

from .intake import parse_input, read_input
from .local_receipt import link_file, save_index
from .reader_cli import _json, _write_new


def configure(parser):
    cmds = parser.add_subparsers(dest="action", required=True)
    register = cmds.add_parser(
        "register",
        help="Bind a reviewed operating protocol to the actual unit, firmware and run.",
    )
    register.add_argument("--protocol", type=Path, required=True)
    for field in ("unit-id", "firmware", "run-id"):
        register.add_argument("--" + field, required=True)
    register.add_argument(
        "--qualification",
        help="Relative path to the approved monitoring and limits descriptor.",
    )
    register.add_argument(
        "--collector-config",
        help="Relative path to the approved collector input map or acquisition setup.",
    )
    register.add_argument("--evidence-root", type=Path, required=True)
    from .recorder_cli import add_commands

    add_commands(cmds)
    stage = cmds.add_parser(
        "station-plan", help="Freeze a local station's operating-window criterion."
    )
    stage.add_argument("--stage", default="endurance-receiving")
    assess = cmds.add_parser(
        "evaluate",
        help="Replay raw telemetry and explain coverage and observed events.",
    )
    assess.add_argument(
        "--acquisition", help="Acquisition path relative to the evidence directory."
    )
    assess.add_argument("--index-out", type=Path)
    receive = cmds.add_parser(
        "receive",
        help="Prepare a station capture linked to the original endurance evidence.",
    )
    receive.add_argument("--station-plan", type=Path, required=True)
    receive.add_argument("--acquisition", required=True)
    replay = cmds.add_parser(
        "replay",
        help="Reopen the frozen index, raw stream and qualification originals.",
    )
    replay.add_argument("index_ref")
    replay.add_argument("--expect-index-sha256", required=True)
    replay.add_argument("--expect-registration-sha256")
    for sub in (stage, receive):
        sub.add_argument("--check", default="endurance.window")
    for sub in (assess, receive, stage):
        sub.add_argument("--registration", type=Path, required=True)
        sub.add_argument("--expect-registration-sha256", required=False)
    for sub in (assess, receive, replay):
        sub.add_argument("--evidence-root", type=Path, required=True)
    for sub in (stage, receive, register):
        sub.add_argument("--out", type=Path, required=True)
    for sub in (assess, replay):
        sub.add_argument("--out", type=Path)
        sub.add_argument("--format", choices=("html", "json"), default="json")
        sub.add_argument("--language", choices=("zh", "en"), default="zh")


def _report(args, report):
    from .endurance_report import render

    _write_new(
        args.out,
        render(report, language=args.language)
        if args.format == "html"
        else _json(report),
    )


def execute(args):
    if args.action in ("preflight", "collect", "seal-interrupted"):
        from .recorder_cli import execute as record

        return record(args)
    from . import endurance, quality
    from . import endurance_evidence as evidence

    out = getattr(args, "out", None)
    if out and (out.exists() or out.is_symlink()):
        raise ValueError("Choose a new output path.")
    if args.action == "register":
        protocol = read_input(args.protocol)
        if (
            not isinstance(protocol, dict)
            or protocol.get("schema") != "simtrail.endurance-protocol/1"
            or any(
                k in protocol
                for k in (
                    "unit_id",
                    "run_id",
                    "firmware",
                    "qualification",
                    "collector_config",
                )
            )
        ):
            raise ValueError(
                "Choose a protocol without prefilled unit, run, firmware or qualification."
            )
        reg = {
            **protocol,
            "schema": "simtrail.endurance-registration/1",
            "unit_id": args.unit_id,
            "run_id": args.run_id,
            "firmware": args.firmware,
            "qualification": link_file(args.evidence_root, args.qualification)
            if args.qualification
            else None,
        }
        if args.collector_config:
            reg["collector_config"] = link_file(
                args.evidence_root, args.collector_config
            )
        policy = evidence.station_policy_digest(reg)
        text = _json(reg)
        _write_new(args.out, text)
        print(
            _json(
                {
                    "registration_sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "station_policy_sha256": policy,
                }
            )
        )
        return 0
    if args.action == "replay":
        report = evidence.replay_endurance(
            args.index_ref,
            expected_index_sha256=args.expect_index_sha256,
            expected_registration_sha256=args.expect_registration_sha256,
            evidence_root=args.evidence_root,
        )
        _report(args, report)
        return 0
    with args.registration.open("rb") as f:
        raw = f.read(2_000_001)
    reg = parse_input(raw)
    pin = hashlib.sha256(raw).hexdigest()
    if (
        args.expect_registration_sha256 is not None
        and pin != args.expect_registration_sha256
    ):
        raise ValueError(
            "Registration differs from the independently retained file digest."
        )
    active = evidence.core_registration(reg)
    endurance.plan_digest(active)
    policy = evidence.station_policy_digest(reg)
    if args.action == "station-plan":
        r = {
            "id": args.check,
            "kind": "endurance",
            "label": "Continuous operation under registered conditions",
            "basis": "Registered duration, maximum observation gap, monitored channels and evidence of method qualification.",
            "source": active["source"],
            "endurance_policy_sha256": policy,
        }
        stage = {
            "schema": quality.PLAN_SCHEMA,
            "stage": args.stage,
            "checks": [r],
            **{
                k: active[k]
                for k in (
                    "profile",
                    "hardware_revision",
                    "fixture_id",
                    "fixture_revision",
                )
            },
        }
        _write_new(args.out, _json(quality.validate_plan(stage)))
        return 0
    root = args.evidence_root.resolve(strict=True)
    reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
    index, report = evidence.build_endurance(
        reg_ref,
        args.acquisition,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )
    if args.action == "evaluate":
        if args.index_out:
            args.index_out.resolve().relative_to(root)
            if out and args.index_out.resolve() == out.resolve():
                raise ValueError("Choose separate index and report files.")
            _write_new(args.index_out, _json(index))
        _report(args, report)
        return 0
    stage = read_input(args.station_plan)
    form = quality.template(stage)
    matching = next((r for r in stage["checks"] if r["id"] == args.check), {})
    if (
        matching.get("kind") != "endurance"
        or matching.get("endurance_policy_sha256") != policy
        or matching.get("source") != reg["source"]
        or any(
            stage[k] != reg[k]
            for k in ("profile", "hardware_revision", "fixture_id", "fixture_revision")
        )
    ):
        raise ValueError(
            "Station criterion does not match this registered operating protocol."
        )
    from .inspection import _aware_time

    if not _aware_time(report.get("recorded_at")):
        raise ValueError("A timestamped acquisition is required for archiving.")
    link = save_index(root, index, prefix="endurance")
    form.update(
        unit_id=reg["unit_id"],
        run_id=reg["run_id"],
        firmware=reg["firmware"],
        recorded_at=report["recorded_at"],
    )
    form["observations"][args.check] = {
        "source": reg["source"],
        "run_id": reg["run_id"],
        "evidence": link,
    }
    _write_new(args.out, _json(form))
    print(_json({"index": link, "status": report["status"]}))
    return 0
