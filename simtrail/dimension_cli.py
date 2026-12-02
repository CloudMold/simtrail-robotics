"""Prepare a part-specific receiving sheet and link its evidence to an intake record."""

import hashlib
from pathlib import Path

from .intake import parse_input, read_input
from .quality_evidence import _portable_ref, _read_attachment
from .reader_cli import _json, _write_new


def configure(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    draft = actions.add_parser(
        "draft", help="Draft an inspection plan with explicitly pending tolerances."
    )
    draft.add_argument("cad_ref", help="Relative path to the binary STL.")
    for name in ("profile", "part-id", "side", "hardware-revision"):
        draft.add_argument("--" + name, required=True)
    draft.add_argument("--source", choices=("hardware", "synthetic"), required=True)
    draft.add_argument("--cad-unit", choices=("mm", "in"))
    draft.add_argument(
        "--axis-scale",
        nargs=3,
        metavar=("X", "Y", "Z"),
        help="Declared per-axis print scale factors.",
    )
    draft.add_argument("--fixture-id")
    draft.add_argument("--fixture-revision")
    draft.add_argument("--instrument-id")
    draft.add_argument("--uncertainty-nm", type=int)
    ref = actions.add_parser(
        "reference", help="Reopen the selected CAD without creating a physical receipt."
    )
    guide = actions.add_parser(
        "guide", help="Print orthographic views of the frozen CAD part."
    )
    enroll = actions.add_parser(
        "registration",
        help="Link a dimensional plan to one receiving lot, piece and measurement run.",
    )
    for name in ("unit-id", "piece-id", "lot-id", "run-id"):
        enroll.add_argument("--" + name, required=True)
    for name in ("dispatch", "tolerance-approval", "calibration"):
        enroll.add_argument(
            "--" + name, help="Relative path to a supporting evidence descriptor."
        )
    sheet = actions.add_parser(
        "sheet", help="Export a portable offline data-entry sheet."
    )
    station = actions.add_parser(
        "station-plan",
        help="Freeze this lot and its dimensional requirements in an intake stage.",
    )
    station.add_argument("--stage", required=True)
    station.add_argument("--check", default="dimensions.part")
    check_raw = actions.add_parser(
        "evaluate",
        help="Review raw measurements and missing documents before or outside a station.",
    )
    check_raw.add_argument(
        "--acquisition",
        required=True,
        help="Returned measurement JSON relative to the evidence root.",
    )
    check_raw.add_argument(
        "--index-out",
        type=Path,
        help="Optional new index file inside the evidence root for later replays.",
    )
    receive = actions.add_parser(
        "receive", help="Recheck a returned worksheet and prepare its station capture."
    )
    receive.add_argument(
        "--acquisition",
        required=True,
        help="Relative path of the exported measurement JSON.",
    )
    receive.add_argument("--station-plan", type=Path, required=True)
    receive.add_argument("--check", default="dimensions.part")
    replay = actions.add_parser(
        "replay", help="Recompute the saved receipt from the original files."
    )
    replay.add_argument("index_ref")
    replay.add_argument("--expect-index-sha256", required=True)
    replay.add_argument("--expect-registration-sha256")
    for sub in (draft, ref, guide, enroll, receive, replay, check_raw):
        sub.add_argument("--evidence-root", required=True, type=Path)
    for sub in (ref, guide, enroll):
        sub.add_argument("--plan", required=True, type=Path)
    for sub in (sheet, station, receive, check_raw):
        sub.add_argument("--registration", required=True, type=Path)
        sub.add_argument(
            "--expect-registration-sha256",
            help="Independently supplied SHA-256 of the registration file.",
        )
    for sub in (draft, guide, enroll, sheet, station, receive):
        sub.add_argument("--out", type=Path, required=True)
    for sub in (replay, ref, check_raw):
        sub.add_argument("--format", choices=("json", "html"), default="json")
        sub.add_argument("--out", type=Path)


def _link(root, ref):
    if not _portable_ref(ref):
        raise ValueError(
            "Attachments must use portable paths relative to the evidence root."
        )
    digest, _, error = _read_attachment(root.resolve(strict=True), ref, False)
    if error:
        raise ValueError(f"Unable to hash {ref}: {error}")
    return {"ref": ref, "sha256": digest}


def _save_index(root, index):
    # The original source registration and acquisition remain in their chosen locations.
    content = _json(index)
    digest = hashlib.sha256(content.encode()).hexdigest()
    ref = f"dimensional-index-{digest}.json"
    out = root / ref
    try:
        _write_new(out, content)
    except FileExistsError:
        if _link(root, ref)["sha256"] != digest:
            raise ValueError(
                "An existing receipt index failed its integrity check."
            ) from None
    return {"ref": ref, "sha256": digest}


def _draft(args):
    from .dimensional import validate_plan

    axes = [
        {
            "axis": axis,
            "lower_nm": None,
            "upper_nm": None,
            "min_setups": 2,
            "basis": "Pending engineering approval of the datum and absolute acceptance limits.",
        }
        for axis in "xyz"
    ]
    plan = {
        "schema": "simtrail.dimensional-plan/1",
        "profile": args.profile,
        "source": args.source,
        "part_id": args.part_id,
        "side": args.side,
        "hardware_revision": args.hardware_revision,
        "fixture_id": args.fixture_id,
        "fixture_revision": args.fixture_revision,
        "instrument_id": args.instrument_id,
        "uncertainty_nm": args.uncertainty_nm,
        "axes": axes,
        "cad": {
            **_link(args.evidence_root, args.cad_ref),
            "unit": args.cad_unit,
            "axis_scale": dict(zip("xyz", args.axis_scale, strict=True))
            if args.axis_scale
            else None,
        },
    }
    validate_plan(plan)
    return plan


def _report(args, report):
    from .dimension_report import render

    _write_new(args.out, render(report) if args.format == "html" else _json(report))


def execute(args):
    from . import dimensional_evidence as evidence
    from . import quality

    if args.out is not None and (args.out.exists() or args.out.is_symlink()):
        raise FileExistsError(f"Choose a new output path: {args.out}")
    if args.action == "draft":
        plan = _draft(args)
        # Reference reopens a binary STL rather than trusting its filename.
        report = evidence.reference(plan, evidence_root=args.evidence_root)
        if report["evidence"]["mesh"]["status"] != "VERIFIED":
            raise ValueError(
                "The selected file could not be verified as the plan's binary STL."
            )
        _write_new(args.out, _json(plan))
        return 0
    if args.action == "reference":
        report = evidence.reference(
            read_input(args.plan), evidence_root=args.evidence_root
        )
        _report(args, report)
        return 0
    if args.action == "guide":
        from .dim_projection import render

        _write_new(
            args.out, render(read_input(args.plan), evidence_root=args.evidence_root)
        )
        return 0
    if args.action == "registration":
        registration = {
            "schema": "simtrail.dimensional-registration/1",
            "unit_id": args.unit_id,
            "run_id": args.run_id,
            "piece_id": args.piece_id,
            "lot_id": args.lot_id,
            "plan": read_input(args.plan),
        }
        for field in ("dispatch", "tolerance_approval", "calibration"):
            ref = getattr(args, field)
            registration[field] = _link(args.evidence_root, ref) if ref else None
        evidence.validate_registration(registration)
        _write_new(args.out, _json(registration))
        return 0
    if args.action == "replay":
        report = evidence.replay_dimensional(
            args.index_ref,
            expected_index_sha256=args.expect_index_sha256,
            expected_registration_sha256=args.expect_registration_sha256,
            evidence_root=args.evidence_root,
        )
        _report(args, report)
        return 0
    with args.registration.open("rb") as stream:
        raw = stream.read(2_000_001)
    digest = hashlib.sha256(raw).hexdigest()
    if (
        args.expect_registration_sha256 is not None
        and digest != args.expect_registration_sha256
    ):
        raise ValueError("Registration differs from its independent file digest.")
    reg = parse_input(raw)
    evidence.validate_registration(reg)
    plan = reg["plan"]
    if args.action == "sheet":
        from .dimension_form import render

        _write_new(args.out, render(raw))
        return 0
    if args.action == "evaluate":
        root = args.evidence_root.resolve(strict=True)
        reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
        index, report = evidence.build_dimensional(
            reg_ref,
            args.acquisition,
            expected_registration_sha256=digest,
            evidence_root=root,
            run_id=reg["run_id"],
        )
        if args.index_out:
            args.index_out.resolve().relative_to(root)
            if args.out is not None and args.out.resolve() == args.index_out.resolve():
                raise ValueError("Use distinct report and index paths.")
            _write_new(args.index_out, _json(index))
        _report(args, report)
        return 0
    policy = evidence.station_policy_digest(reg)
    if args.action == "station-plan":
        if not plan["fixture_id"] or not plan["fixture_revision"]:
            raise ValueError(
                "A receiving station needs an identified fixture and revision."
            )
        rule = {
            "kind": "dimensional",
            "id": args.check,
            "source": plan["source"],
            "label": f"{plan['part_id']} ({plan['side']})",
            "basis": "Incoming part inspection under the selected dimensional policy.",
            "dimensional_policy_sha256": policy,
            "part_id": plan["part_id"],
            "side": plan["side"],
        }
        stage = {
            "schema": quality.PLAN_SCHEMA,
            "stage": args.stage,
            **{
                k: plan[k]
                for k in (
                    "profile",
                    "hardware_revision",
                    "fixture_id",
                    "fixture_revision",
                )
            },
            "checks": [rule],
        }
        _write_new(args.out, _json(quality.validate_plan(stage)))
        return 0
    stage = read_input(args.station_plan)
    capture = quality.template(stage)
    check = next((r for r in stage["checks"] if r["id"] == args.check), {})
    if (
        check.get("kind") != "dimensional"
        or check.get("dimensional_policy_sha256") != policy
        or any(
            stage[k] != plan[k]
            for k in ("profile", "hardware_revision", "fixture_id", "fixture_revision")
        )
        or capture["source"] != plan["source"]
        or check.get("part_id") != plan["part_id"]
        or check.get("side") != plan["side"]
    ):
        raise ValueError(
            "The selected station check does not match the registered part, lot and approved evidence."
        )
    root = args.evidence_root.resolve(strict=True)
    reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
    index, report = evidence.build_dimensional(
        reg_ref,
        args.acquisition,
        expected_registration_sha256=digest,
        evidence_root=root,
        run_id=reg["run_id"],
    )
    from .inspection import _aware_time

    if not _aware_time(report.get("recorded_at")):
        raise ValueError(
            "The returned measurements require an identified, timestamped acquisition."
        )
    index_link = _save_index(root, index)
    capture.update(
        run_id=reg["run_id"],
        unit_id=reg["unit_id"],
        firmware="not-applicable:passive-part",
        recorded_at=report["recorded_at"],
    )
    capture["observations"][args.check] = {
        "source": plan["source"],
        "run_id": reg["run_id"],
        "evidence": index_link,
    }
    _write_new(args.out, _json(capture))
    print(_json({"index": index_link, "status": report["status"]}))
    return 0
