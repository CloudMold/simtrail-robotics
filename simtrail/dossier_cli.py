"""Local whole-unit review; bind named stations outside the frozen requirements."""

import hashlib
from pathlib import Path

from .intake import parse_input, read_input
from .reader_cli import _json, _write_new


def configure(parser):
    cmds = parser.add_subparsers(dest="action", required=True)
    fitform = cmds.add_parser(
        "fit-worksheet",
        help="Open a blank installed-component list from a frozen configuration.",
    )
    fitform.add_argument("config_ref")
    fitform.add_argument("--source", choices=("hardware", "synthetic"), required=True)
    fitrecord = cmds.add_parser(
        "fit-record",
        help="Attach the observed labels and local photo digests from a filled worksheet.",
    )
    fitrecord.add_argument("worksheet", type=Path)
    fitcheck = cmds.add_parser(
        "fit-check",
        help="Reopen the installed inventory, configuration and original photos.",
    )
    fitcheck.add_argument("config_ref")
    fitcheck.add_argument("--installation-ref")
    fitcheck.add_argument("--expect-installation-sha256")
    fitcheck.add_argument("--unit-id")
    fitcheck.add_argument("--run-id")
    fitcheck.add_argument("--source", choices=("hardware", "synthetic"), required=True)
    fitcap = cmds.add_parser(
        "fit-capture",
        help="Prepare the station receipt linking a completed installation observation.",
    )
    fitcap.add_argument("config_ref")
    fitcap.add_argument("--installation-ref", required=True)
    fitcap.add_argument("--expect-installation-sha256", required=True)
    fitcap.add_argument("--unit-id", required=True)
    fitcap.add_argument("--run-id", required=True)
    fitcap.add_argument("--quality-plan", type=Path, required=True)
    fitcap.add_argument("--check", required=True)
    fitcap.add_argument("--source", choices=("hardware", "synthetic"), required=True)
    for sub in (fitform, fitrecord, fitcheck, fitcap):
        sub.add_argument("--expect-configuration-sha256", required=True)
        sub.add_argument("--evidence-root", type=Path, required=True)
        sub.add_argument("--out", type=Path, required=sub is not fitcheck)
    pin = cmds.add_parser(
        "pin", help="Validate the complete plan and print its canonical digest."
    )
    rows = cmds.add_parser(
        "station-rows",
        help="Draft requirement rows for every check in one station plan.",
    )
    rows.add_argument("station")
    rows.add_argument("quality_plan", type=Path)
    rows.add_argument("--prefix", required=True)
    rows.add_argument("--owner", required=True)
    rows.add_argument("--next-action", required=True)
    rows.add_argument(
        "--firmware", required=True, help="Exact station firmware label or @unit."
    )
    rows.add_argument("--piece-id")
    rows.add_argument(
        "--use",
        choices=("required", "reference"),
        default="required",
        help="Design/synthetic context can be listed separately as reference.",
    )
    rows.add_argument(
        "--evidence-unit-id",
        help="Reference identity for separate synthetic or design evidence.",
    )
    rows.add_argument("--out", type=Path, required=True)
    assemble = cmds.add_parser(
        "assemble", help="Combine reviewed requirement lists into a new dossier plan."
    )
    assemble.add_argument("lists", nargs="+", type=Path)
    for label in ("model", "hardware-revision", "configuration"):
        assemble.add_argument("--" + label, required=True)
    assemble.add_argument("--unit-id")
    assemble.add_argument(
        "--configuration-requirement-id",
        help="Unit-level installed-configuration check.",
    )
    assemble.add_argument(
        "--configuration-sha256",
        help="Independent digest of the expected build definition.",
    )
    assemble.add_argument(
        "--firmware-mode", choices=("exact", "pending", "not-applicable"), required=True
    )
    assemble.add_argument("--firmware")
    assemble.add_argument("--out", type=Path, required=True)
    review = cmds.add_parser(
        "review", help="Recompute the current state of every frozen obligation."
    )
    review.add_argument("--format", choices=("json", "html"), default="json")
    review.add_argument("--out", type=Path)
    snap = cmds.add_parser(
        "snapshot",
        help="Save a new immutable review folder with HTML, JSON and a receipt.",
    )
    snap.add_argument("--out", type=Path, required=True)
    check = cmds.add_parser(
        "recheck",
        help="Check saved files, then recompute current evidence and find review drift.",
    )
    check.add_argument("folder", type=Path)
    check.add_argument("--expect-receipt-sha256", required=True)
    check.add_argument("--out", type=Path)
    for sub in (pin, review, snap):
        sub.add_argument("plan", type=Path)
    for sub in (review, snap):
        sub.add_argument(
            "--language",
            choices=("zh", "en"),
            default="zh",
            help="Language of the HTML report.",
        )
        sub.add_argument("--expect-plan-sha256", required=True)
    for sub in (review, snap, check):
        sub.add_argument(
            "--stations",
            type=Path,
            required=True,
            help="Separately selected JSON mapping station names to local paths.",
        )


def station_paths(config_path):
    obj = read_input(config_path)
    if not (
        isinstance(obj, dict) and all(isinstance(k, str) and k.strip() for k in obj)
    ):
        raise ValueError(
            "Station locations must be a JSON object keyed by station name."
        )
    root = config_path.resolve(strict=True).parent
    result = {}
    for name, station in obj.items():
        if not isinstance(station, dict) or not {
            "ledger",
            "evidence_root",
        } <= station.keys() <= {"ledger", "evidence_root", "registry"}:
            raise ValueError(
                "Each station needs a name, ledger and evidence_root; registry is optional."
            )
        paths = {}
        for key, value in station.items():
            if key == "registry" and value is None:
                paths[key] = None
            elif not isinstance(value, str) or not value.strip():
                raise ValueError(f"Supply a local path for {name}/{key}.")
            else:
                paths[key] = (root / Path(value).expanduser()).resolve()
        result[name] = paths
    return result


def execute(args):
    from . import dossier, quality

    if args.action in ("fit-worksheet", "fit-record", "fit-check", "fit-capture"):
        from . import as_built, dossier_installation

        if args.action == "fit-worksheet":
            result = dossier_installation.worksheet(
                args.config_ref,
                evidence_root=args.evidence_root,
                expected_config_sha256=args.expect_configuration_sha256,
                source=args.source,
            )
        elif args.action == "fit-record":
            result = dossier_installation.installation(
                read_input(args.worksheet),
                evidence_root=args.evidence_root,
                expected_config_sha256=args.expect_configuration_sha256,
            )
        else:
            result = as_built.evaluate(
                args.config_ref,
                args.installation_ref,
                expected_config_sha256=args.expect_configuration_sha256,
                evidence_root=args.evidence_root,
                expected_installation_sha256=args.expect_installation_sha256,
                expected_unit_id=args.unit_id,
                expected_run_id=args.run_id,
                expected_source=args.source,
            )
        if args.action == "fit-capture":
            from .reader_batch_evidence import _read, _root

            stage = read_input(args.quality_plan)
            captured = quality.template(stage)
            rule = next((r for r in stage["checks"] if r["id"] == args.check), {})
            if (
                rule.get("kind") != "boolean"
                or rule.get("expected") is not True
                or rule.get("evidence_pointer") != "/inspection_complete"
                or rule.get("min_samples", 1) != 1
                or captured["source"] != args.source
                or captured["hardware_revision"] != result["hardware_revision"]
            ):
                raise ValueError(
                    "Select a matching station rule that records completion of the installation inventory."
                )
            if (
                result["unit_id"] != args.unit_id
                or result["run_id"] != args.run_id
                or result["source"] != args.source
                or not result["firmware"]
                or not result["recorded_at"]
            ):
                raise ValueError(
                    "An archive capture requires this unit, run, firmware and reading time."
                )
            link, raw = _read(
                _root(args.evidence_root),
                args.installation_ref,
                args.expect_installation_sha256,
            )
            observed = parse_input(raw)
            captured.update(
                unit_id=args.unit_id,
                run_id=args.run_id,
                recorded_at=result["recorded_at"],
                firmware=result["firmware"],
            )
            captured["observations"][args.check] = {
                "run_id": args.run_id,
                "source": args.source,
                "values": [observed["inspection_complete"]],
                "evidence": link,
            }
            result = captured
        encoded = _json(result)
        _write_new(args.out, encoded)
        if args.action == "fit-record":
            print(
                _json(
                    {
                        "installation_sha256": hashlib.sha256(
                            encoded.encode()
                        ).hexdigest()
                    }
                )
            )
        return 0
    if args.action == "station-rows":
        plan = quality.validate_plan(read_input(args.quality_plan))
        digest = quality.plan_digest(plan)
        requirements = []
        for rule in plan["checks"]:
            if rule["source"] == "hardware" and args.use == "reference":
                raise ValueError(
                    "Hardware acceptance checks cannot be demoted to reference evidence."
                )
            if rule["source"] == "hardware" and args.evidence_unit_id is not None:
                raise ValueError("Physical requirements use the dossier unit ID.")
            if rule["source"] == "software-release" and (
                args.piece_id or not args.evidence_unit_id or args.firmware == "@unit"
            ):
                raise ValueError(
                    "Supply the captured release digest and exact software version for a software-release row."
                )
            requirements.append(
                {
                    "id": f"{args.prefix}.{rule['id']}",
                    "label": rule["label"],
                    "use": args.use,
                    "owner": args.owner,
                    "action": args.next_action,
                    "source": rule["source"],
                    "stage": plan["stage"],
                    "scope": "release"
                    if rule["source"] == "software-release"
                    else "piece"
                    if args.piece_id
                    or rule["kind"] in ("dimensional", "servo_identity")
                    else "unit",
                    "piece_id": args.piece_id,
                    "binding": {
                        "station": args.station,
                        "profile": plan["profile"],
                        "plan_sha256": digest,
                        "check_id": rule["id"],
                        "firmware": args.firmware,
                        "evidence_unit_id": args.evidence_unit_id,
                    },
                    "pending_reason": None,
                }
            )
        _write_new(args.out, _json(requirements))
        return 0
    if args.action == "assemble":
        requirements = []
        for path in args.lists:
            rows = read_input(path)
            if not isinstance(rows, list) or not rows:
                raise ValueError(
                    "Each file must contain a nonempty list of requirements."
                )
            requirements.extend(rows)
        p = {
            "schema": "simtrail.dossier-plan/1",
            "model": args.model,
            "hardware_revision": args.hardware_revision,
            "configuration": args.configuration,
            "firmware": {"mode": args.firmware_mode, "value": args.firmware},
            "unit_id": args.unit_id,
            "requirements": requirements,
        }
        if (
            args.configuration_requirement_id is not None
            or args.configuration_sha256 is not None
        ):
            p.update(
                configuration_requirement_id=args.configuration_requirement_id,
                configuration_sha256=args.configuration_sha256,
            )
        dossier.validate_plan(p)
        _write_new(args.out, _json(p))
        print(
            _json(
                {
                    "plan_sha256": dossier.plan_digest(p),
                    "requirements": len(requirements),
                }
            )
        )
        return 0
    if args.action == "recheck":
        from .dossier_snapshot import recheck

        result = recheck(
            args.folder,
            expected_receipt_sha256=args.expect_receipt_sha256,
            stations=station_paths(args.stations),
        )
        _write_new(args.out, _json(result))
        return int(result["review_comparison"] != "UNCHANGED")
    with args.plan.open("rb") as f:
        raw = f.read(2_000_001)
    plan = parse_input(raw)
    if args.action == "pin":
        print(
            _json(
                {
                    "plan_sha256": dossier.plan_digest(plan),
                    "file_sha256": hashlib.sha256(raw).hexdigest(),
                    "requirements": len(plan["requirements"]),
                }
            )
        )
        return 0
    stations = station_paths(args.stations)
    if args.action == "snapshot":
        from .dossier_snapshot import snapshot

        receipt = snapshot(
            raw,
            expected_plan_sha256=args.expect_plan_sha256,
            stations=stations,
            destination=args.out,
            language=args.language,
        )
        print(_json(receipt))
        return 0
    result = dossier.evaluate(
        plan, expected_plan_sha256=args.expect_plan_sha256, stations=stations
    )
    from .dossier_report import render

    _write_new(
        args.out,
        render(result, language=args.language)
        if args.format == "html"
        else _json(result),
    )
    return 0
