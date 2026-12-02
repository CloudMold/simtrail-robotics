"""Local commands for setting up, distributing and comparing a blind reader study."""

import argparse
import json
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile

from .intake import read_input
from .quality_evidence import _portable_ref, _read_attachment


def _deadline(text):
    try:
        value = Decimal(text)
        if not value.is_finite() or not Decimal(0) < value <= Decimal(86_400_000):
            raise ValueError
        ns = value * 1_000_000
        result = int(ns)
        if result <= 0 or Decimal(result).scaleb(-6) != value:
            raise ValueError
        return result
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise argparse.ArgumentTypeError(
            "Use a positive deadline in milliseconds, exact to 1 ns and within 24 hours."
        ) from exc


def configure(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    from .reader_batch_cli import configure as configure_batch

    configure_batch(actions)
    builder = actions.add_parser(
        "plan", help="Freeze evidence files and the reading instructions."
    )
    builder.add_argument(
        "sequences", nargs="+", help="Relative paths below the evidence root."
    )
    builder.add_argument("--evidence-root", type=Path, required=True)
    builder.add_argument("--study-id", required=True)
    builder.add_argument(
        "--reader",
        action="append",
        required=True,
        dest="readers",
        help="Repeat for each independent reader.",
    )
    builder.add_argument("--rounds", type=int, default=2)
    builder.add_argument(
        "--deadline-ms", type=_deadline, dest="deadline_ns", required=True
    )
    builder.add_argument(
        "--stimulus-definition",
        required=True,
        help="Visible change marking stimulus onset.",
    )
    builder.add_argument(
        "--response-definition",
        required=True,
        help="Visible change marking response onset.",
    )
    builder.add_argument("--out", type=Path, required=True)
    packet = actions.add_parser(
        "packet",
        help="Make a standalone offline worksheet for one reader and one round.",
    )
    packet.add_argument("--reader", required=True)
    packet.add_argument("--round", dest="round_number", type=int, required=True)
    packet.add_argument("--out", type=Path, required=True)
    compare = actions.add_parser(
        "compare", help="Review timing uncertainty, disagreement and missing readings."
    )
    compare.add_argument(
        "sheets", nargs="*", type=Path, help="Reader-exported annotation JSON files."
    )
    compare.add_argument("--format", choices=("json", "html"), default="json")
    compare.add_argument("--out", type=Path)
    for sub in (packet, compare):
        sub.add_argument("--plan", type=Path, required=True)
        sub.add_argument(
            "--evidence-root", type=Path, help="Defaults to the plan directory."
        )


def _write_new(path, text):
    if path is None:
        print(text)
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as tmp:
        tmp.write(text)
        tmp.flush()
        os.link(tmp.name, path)


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def make_plan(
    sequences, root, parameters, *, frozen_registration=None, registration_sha256=None
):
    from . import quality_readers as readers

    root = root.resolve(strict=True)
    if not 1 <= len(sequences) <= 64:
        raise ValueError("Select between 1 and 64 trial sequences.")
    identity = None
    cases = []
    for ref in sequences:
        if not _portable_ref(ref):
            raise ValueError(f"Use a relative frame sequence path: {ref}")
        digest, seq, error = _read_attachment(root, ref, True)
        if (
            error
            or not isinstance(seq, dict)
            or seq.get("schema") != "simtrail.frame-sequence/1"
        ):
            raise ValueError(f"Invalid frame sequence {ref}: {error or 'schema'}")
        current = {field: seq.get(field) for field in readers.IDENTITY}
        if frozen_registration is not None:
            expected = {
                "run_id": frozen_registration["run_id"],
                "registration_sha256": registration_sha256,
            }
            if (
                seq.get("batch_binding") != expected
                or seq.get("case_id") not in frozen_registration["trial_ids"]
                or any(value != frozen_registration[k] for k, value in current.items())
            ):
                raise ValueError(
                    "Frame sequence does not belong to this registered batch and trial."
                )
        if identity is not None and identity != current:
            raise ValueError(
                "The sequences have different unit, source, firmware or fixture identities."
            )
        identity = current
        cases.append(
            {"case_id": seq.get("case_id"), "source_ref": ref, "sha256": digest}
        )
    plan = {
        "schema": "simtrail.reader-plan/1",
        **identity,
        **parameters,
        "cases": cases,
    }
    verified = readers.verify_sources(plan, evidence_root=root)
    for case, result in verified.items():
        if result["status"] != "VERIFIED":
            raise ValueError(f"Frame sequence {case}: {result['reason']}")
    return plan


def execute(args):
    if args.action == "plan":
        fields = (
            "study_id",
            "deadline_ns",
            "readers",
            "rounds",
            "stimulus_definition",
            "response_definition",
        )
        plan = make_plan(
            args.sequences, args.evidence_root, {k: getattr(args, k) for k in fields}
        )
        _write_new(args.out, _json(plan))
        return 0

    if args.action not in ("packet", "compare"):
        from .reader_batch_cli import execute as execute_batch

        return execute_batch(args)

    from . import quality_readers as readers

    plan = read_input(args.plan)
    root = args.evidence_root or args.plan.resolve().parent
    if args.action == "packet":
        from .quality_reader_sheet import render

        packet = readers.reader_packet(
            plan, args.reader, args.round_number, evidence_root=root
        )
        _write_new(args.out, render(packet))
    else:
        from .reader_report import render

        report = readers.evaluate(
            plan, [read_input(p) for p in args.sheets], evidence_root=root
        )
        _write_new(args.out, render(report) if args.format == "html" else _json(report))
    return 0
