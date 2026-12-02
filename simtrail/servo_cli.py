"""Receive a labeled actuator on an isolated read-only inspection fixture."""

import hashlib
from pathlib import Path

from .intake import parse_input, read_input
from .local_receipt import link_file, save_index
from .reader_cli import _json, _write_new


def configure(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    reg = actions.add_parser(
        "register", help="Identify the piece and slot, with an approved model or an explicit pending selection."
    )
    for field in (
        "profile",
        "unit-id",
        "piece-id",
        "lot-id",
        "part-id",
        "side",
        "hardware-revision",
        "fixture-id",
        "fixture-revision",
        "run-id",
    ):
        reg.add_argument("--" + field, required=True)
    reg.add_argument("--source", choices=("hardware", "synthetic"), required=True)
    selection = reg.add_mutually_exclusive_group(required=True)
    selection.add_argument("--expected-model-number", type=int, choices=(1190, 1200))
    selection.add_argument(
        "--model-pending",
        action="store_true",
        help="Collect the tagged identity while the exact approved SKU is pending.",
    )
    reg.add_argument(
        "--planned-bus",
        help="Assembly bus from a confirmed wiring plan. Omit if unknown.",
    )
    probe = actions.add_parser(
        "probe", help="Open one explicitly selected port and read an isolated actuator."
    )
    probe.add_argument("--port", required=True)
    probe.add_argument("--id", type=int, dest="target_id", required=True)
    probe.add_argument("--baudrate", type=int, required=True)
    probe.add_argument("--timeout-ms", type=int, default=300)
    probe.add_argument(
        "--probe-bus-id", required=True, help="Actual isolated fixture branch label."
    )
    probe.add_argument("--operator-id", required=True)
    probe.add_argument(
        "--single-tagged-specimen",
        action="store_true",
        required=True,
        help="Confirm that only this tagged actuator is connected to the fixture branch.",
    )
    probe.add_argument(
        "--tag-photo", help="Relative path to the actual specimen/fixture photograph."
    )
    evaluate = actions.add_parser(
        "evaluate", help="Read the original trace and explain the identity finding."
    )
    stage = actions.add_parser(
        "station-plan",
        help="Freeze the isolated specimen identity criterion for a local workstation.",
    )
    stage.add_argument("--stage", default="isolated-servo-receiving")
    receive = actions.add_parser(
        "receive", help="Prepare a checked station capture for archiving."
    )
    receive.add_argument("--station-plan", type=Path, required=True)
    replay = actions.add_parser(
        "replay", help="Recalculate a saved evidence index from its original files."
    )
    replay.add_argument("index_ref")
    replay.add_argument("--expect-index-sha256", required=True)
    replay.add_argument("--expect-registration-sha256")
    wiring = actions.add_parser(
        "roster-plan",
        help="Freeze the intended slots from individually tagged registrations.",
    )
    wiring.add_argument(
        "--slot",
        action="append",
        nargs=2,
        required=True,
        metavar=("SLOT", "REGISTRATION"),
    )
    wiring.add_argument(
        "--assignments",
        type=Path,
        help="Optional per-slot JSON object with group_id, expected_primary_id or expected_baudrate, and a newly approved expected_model_number when it was pending.",
    )
    obs = actions.add_parser(
        "observations",
        help="Index individual receipts by their intended slot, retaining missing slots.",
    )
    obs.add_argument("roster_ref")
    obs.add_argument("--expect-roster-sha256", required=True)
    obs.add_argument(
        "--entry", action="append", nargs=2, default=[], metavar=("SLOT", "INDEX_REF")
    )
    roster = actions.add_parser(
        "roster",
        help="Compare isolated receipts against the intended assembly bus assignments.",
    )
    roster.add_argument("roster_ref")
    roster.add_argument(
        "observations_ref", nargs="?", help="Omit to inspect the missing receipt slots."
    )
    roster.add_argument("--expect-roster-sha256", required=True)
    for sub in (evaluate, receive):
        sub.add_argument(
            "--trace",
            required=sub is receive,
            help="Probe trace path relative to the evidence root.",
        )
    for sub in (stage, receive):
        sub.add_argument("--check", default="servo.identity")
    for sub in (probe, evaluate, stage, receive):
        sub.add_argument("--registration", type=Path, required=True)
        sub.add_argument("--expect-registration-sha256")
    for sub in (probe, evaluate, receive, replay, roster, obs):
        sub.add_argument("--evidence-root", type=Path, required=True)
    for sub in (reg, probe, stage, receive, wiring, obs):
        sub.add_argument("--out", type=Path, required=True)
    evaluate.add_argument(
        "--index-out",
        type=Path,
        help="Optional new evidence index under the evidence root.",
    )
    for sub in (evaluate, replay, roster):
        sub.add_argument("--format", choices=("json", "html"), default="json")
        sub.add_argument("--out", type=Path)


def _report(args, report):
    from .servo_report import render

    _write_new(args.out, render(report) if args.format == "html" else _json(report))


def execute(args):
    from . import quality, servo_evidence

    if args.out and (args.out.exists() or args.out.is_symlink()):
        raise FileExistsError(f"Choose a new output file: {args.out}")
    if args.action == "register":
        labels = (
            "profile",
            "source",
            "unit_id",
            "piece_id",
            "lot_id",
            "part_id",
            "side",
            "hardware_revision",
            "fixture_id",
            "fixture_revision",
            "run_id",
            "expected_model_number",
        )
        reg = {
            "schema": "simtrail.servo-registration/1",
            **{k: getattr(args, k) for k in labels},
            "bus_id": args.planned_bus,
        }
        servo_evidence.validate_registration(reg)
        _write_new(args.out, _json(reg))
        return 0
    if args.action == "roster-plan":
        from .servo_roster import SCHEMA, validate_roster

        common = None
        slots = []
        extras = read_input(args.assignments) if args.assignments else {}
        if not isinstance(extras, dict):
            raise ValueError("Use a JSON object keyed by slot ID.")
        for slot_id, filename in args.slot:
            reg = read_input(filename)
            servo_evidence.validate_registration(reg)
            assembly = (reg["source"], reg["unit_id"], reg["hardware_revision"])
            if common is not None and common != assembly:
                raise ValueError(
                    "Register slots from the same assembly revision and source."
                )
            common = assembly
            overrides = extras.get(slot_id, {})
            defaults = {
                "expected_baudrate": None,
                "expected_primary_id": None,
                "group_id": None,
            }
            allowed = defaults.keys() | {"expected_model_number"}
            if not isinstance(overrides, dict) or set(overrides) - allowed:
                raise ValueError("Invalid per-slot communication assignment.")
            if "expected_model_number" in overrides:
                approved = overrides["expected_model_number"]
                if type(approved) is not int or approved not in (1190, 1200):
                    raise ValueError("Select a supported approved model number.")
                if reg["expected_model_number"] not in (None, approved):
                    raise ValueError(
                        "A roster assignment cannot replace an already registered model requirement."
                    )
            slots.append(
                {
                    "slot_id": slot_id,
                    **{
                        k: reg[k]
                        for k in (
                            "part_id",
                            "side",
                            "piece_id",
                            "lot_id",
                            "bus_id",
                            "expected_model_number",
                        )
                    },
                    **defaults,
                    **overrides,
                }
            )
        if set(extras) - {s["slot_id"] for s in slots}:
            raise ValueError("An assignment names a slot outside this assembly.")
        plan = {
            "schema": SCHEMA,
            "source": common[0],
            "unit_id": common[1],
            "assembly_revision": common[2],
            "slots": slots,
        }
        validate_roster(plan)
        encoded = _json(plan)
        _write_new(args.out, encoded)
        print(
            _json(
                {
                    "roster_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
                    "expected_slots": len(slots),
                }
            )
        )
        return 0
    if args.action == "observations":
        from .reader_batch_evidence import _read, _root
        from .servo_roster import OBSERVATIONS, validate_roster

        _, raw = _read(
            _root(args.evidence_root), args.roster_ref, args.expect_roster_sha256
        )
        plan = validate_roster(parse_input(raw))
        links = {}
        for slot, ref in args.entry:
            if slot in links:
                raise ValueError("Supply one index per slot.")
            links[slot] = link_file(args.evidence_root, ref)
        ids = [slot["slot_id"] for slot in plan["slots"]]
        if set(links) - set(ids):
            raise ValueError("A linked file names an undeclared slot.")
        _write_new(
            args.out,
            _json(
                {
                    "schema": OBSERVATIONS,
                    "roster_sha256": args.expect_roster_sha256,
                    "slots": [{"slot_id": s, "evidence": links.get(s)} for s in ids],
                }
            ),
        )
        return 0
    if args.action == "roster":
        from .servo_roster import evaluate

        report = evaluate(
            args.roster_ref,
            args.observations_ref,
            expected_roster_sha256=args.expect_roster_sha256,
            evidence_root=args.evidence_root,
        )
        _report(args, report)
        return 0
    if args.action == "replay":
        report = servo_evidence.replay_servo(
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
    servo_evidence.validate_registration(reg)
    pin = hashlib.sha256(raw).hexdigest()
    if (
        args.expect_registration_sha256 is not None
        and args.expect_registration_sha256 != pin
    ):
        raise ValueError("Registration differs from the selected digest.")
    if args.action == "probe":
        from .servo_probe import capture

        # Open only an explicitly requested device. Validate the destination and all local
        # metadata before entering the transport.
        if not args.out.parent.is_dir():
            raise ValueError("Choose an existing directory for the captured trace.")
        identity = {
            k: reg[k]
            for k in (
                "source",
                "unit_id",
                "piece_id",
                "run_id",
                "fixture_id",
                "fixture_revision",
            )
        }
        identity.update(
            registration_sha256=pin,
            bus_id=args.probe_bus_id,
            operator_id=args.operator_id,
            isolation="single_tagged_specimen",
            tag_evidence=link_file(args.evidence_root, args.tag_photo)
            if args.tag_photo
            else None,
        )
        trace = capture(
            args.port,
            baudrate=args.baudrate,
            target_id=args.target_id,
            timeout_ms=args.timeout_ms,
            identity=identity,
        )
        _write_new(args.out, _json(trace))
        return 0
    policy = servo_evidence.station_policy_digest(reg)
    if args.action == "station-plan":
        rule = {
            "id": args.check,
            "kind": "servo_identity",
            "source": reg["source"],
            "part_id": reg["part_id"],
            "side": reg["side"],
            "servo_policy_sha256": policy,
            "label": f"{reg['part_id']} ({reg['side']})",
            "basis": (
                "Collect the device identity; the approved model number is pending."
                if reg["expected_model_number"] is None
                else f"Receiving registration specifies ROBOTIS model number {reg['expected_model_number']}."
            ),
        }
        plan = {
            "schema": quality.PLAN_SCHEMA,
            "stage": args.stage,
            "checks": [rule],
            **{
                k: reg[k]
                for k in (
                    "profile",
                    "hardware_revision",
                    "fixture_id",
                    "fixture_revision",
                )
            },
        }
        _write_new(args.out, _json(quality.validate_plan(plan)))
        return 0
    root = args.evidence_root.resolve(strict=True)
    reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
    index, report = servo_evidence.build_servo(
        reg_ref,
        args.trace,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )
    if args.action == "evaluate":
        if args.index_out is not None:
            args.index_out.resolve().relative_to(root)
            if args.out is not None and args.index_out.resolve() == args.out.resolve():
                raise ValueError("Choose separate index and report files.")
            _write_new(args.index_out, _json(index))
        _report(args, report)
        return 0
    stage = read_input(args.station_plan)
    result = quality.template(stage)
    rule = next((r for r in stage["checks"] if r["id"] == args.check), {})
    if (
        rule.get("kind") != "servo_identity"
        or rule.get("servo_policy_sha256") != policy
        or any(rule.get(k) != reg[k] for k in ("source", "part_id", "side"))
        or any(
            stage[k] != reg[k]
            for k in ("profile", "hardware_revision", "fixture_id", "fixture_revision")
        )
    ):
        raise ValueError(
            "The selected station criterion does not match this receiving registration."
        )
    from .inspection import _aware_time

    if not _aware_time(report.get("recorded_at")):
        raise ValueError("Archiving requires an identified timestamped trace.")
    ref = save_index(root, index, prefix="servo")
    result.update(
        run_id=reg["run_id"],
        unit_id=reg["unit_id"],
        recorded_at=report["recorded_at"],
        firmware="not-applicable:isolated-servo-receipt",
    )
    result["observations"][args.check] = {
        "source": reg["source"],
        "run_id": reg["run_id"],
        "evidence": ref,
    }
    _write_new(args.out, _json(result))
    print(_json({"index": ref, "status": report["status"]}))
    return 0
