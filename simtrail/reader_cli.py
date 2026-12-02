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


def _make_plan(args):
    from . import quality_readers as readers

    root = args.evidence_root.resolve(strict=True)
    if not 1 <= len(args.sequences) <= 64:
        raise ValueError("Select between 1 and 64 trial sequences.")
    identity = None
    cases = []
    for ref in args.sequences:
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
        "study_id": args.study_id,
        "deadline_ns": args.deadline_ns,
        "readers": args.readers,
        "rounds": args.rounds,
        "cases": cases,
        "stimulus_definition": args.stimulus_definition,
        "response_definition": args.response_definition,
    }
    verified = readers.verify_sources(plan, evidence_root=root)
    for case, result in verified.items():
        if result["status"] != "VERIFIED":
            raise ValueError(f"Frame sequence {case}: {result['reason']}")
    return plan


def execute(args):
    if args.action == "plan":
        _write_new(args.out, _json(_make_plan(args)))
        return 0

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
