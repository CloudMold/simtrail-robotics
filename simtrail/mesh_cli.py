"""Create or replay a verified local CAD candidate without altering the source."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .reader_cli import _json, _write_new


def configure(parser):
    commands = parser.add_subparsers(dest="action", required=True)
    audit = commands.add_parser("audit", help="Inspect the original binary STL.")
    audit.add_argument("source", type=Path)
    audit.add_argument("--out", type=Path)
    section = commands.add_parser(
        "section",
        help="Measure the closest boundaries in a specified horizontal assembly section.",
    )
    section.add_argument("left", type=Path)
    section.add_argument("right", type=Path)
    section.add_argument("--expect-left-sha256", required=True)
    section.add_argument("--expect-right-sha256", required=True)
    section.add_argument(
        "--z", required=True, help="Plane height in the original exported coordinates."
    )
    section.add_argument(
        "--unit",
        choices=("model_units", "mm", "in"),
        default="model_units",
        help="Unit declared by the owner for both meshes. Coordinates are not rescaled.",
    )
    section.add_argument("--format", choices=("json", "html"), default="json")
    section.add_argument(
        "--include-segments",
        action="store_true",
        help="Include display coordinates in the JSON output.",
    )
    section.add_argument("--left-label", default="A")
    section.add_argument("--right-label", default="B")
    section.add_argument("--out", type=Path)
    slices = commands.add_parser(
        "compare-slices",
        help="Compare the ordered commands in two local text G-code files.",
    )
    slices.add_argument("original", type=Path)
    slices.add_argument("candidate", type=Path)
    slices.add_argument("--out", type=Path)
    repair = commands.add_parser(
        "repair",
        help="Write a local repair candidate, edit map, and verification report to a new folder.",
    )
    repair.add_argument("source", type=Path)
    repair.add_argument(
        "--out",
        type=Path,
        required=True,
        help="New folder. Existing files and folders are preserved.",
    )
    verify = commands.add_parser(
        "verify", help="Recheck a candidate against its exact source and edit map."
    )
    verify.add_argument("source", type=Path)
    verify.add_argument("candidate", type=Path)
    verify.add_argument("--edits", type=Path, required=True)
    verify.add_argument("--out", type=Path)
    for sub in (repair, verify):
        sub.add_argument(
            "--expect-source-sha256",
            help="Digest independently recorded for the source revision.",
        )
    verify.add_argument(
        "--expect-candidate-sha256",
        help="Digest independently recorded for the proposed candidate.",
    )


def _pin(actual, expected, label):
    if expected is not None and actual != expected:
        raise ValueError(f"{label} differs from its independently supplied SHA-256.")


def prepare(source, out, *, expected_source_sha256=None):
    from .mesh_repair import repair
    from .mesh_repair_verify import verify_repair

    if out.exists() or out.is_symlink():
        raise ValueError("Choose a new folder for this candidate.")
    with TemporaryDirectory(dir=out.parent) as temp:
        staged = Path(temp) / "bundle"
        staged.mkdir(mode=0o700)
        candidate = staged / "candidate.stl"
        manifest = staged / "edits.json"
        changes = repair(source, candidate)
        _pin(changes["source_sha256"], expected_source_sha256, "Source STL")
        manifest.write_text(_json(changes), encoding="utf-8")
        proof = verify_repair(source, candidate, manifest)
        (staged / "verification.json").write_text(_json(proof), encoding="utf-8")
        if os.name == "nt":
            staged.rename(out)
        else:
            out.mkdir(mode=0o700)
            try:
                os.replace(staged, out)
            except OSError:
                out.rmdir()
                raise
    return proof


def execute(args):
    if args.action == "section":
        from .mesh_section import compare

        report = compare(
            args.left,
            args.right,
            left_sha256=args.expect_left_sha256,
            right_sha256=args.expect_right_sha256,
            z=args.z,
            unit=args.unit,
            include_segments=args.format == "html" or args.include_segments,
        )
        if args.format == "html":
            from .mesh_section_report import render

            _write_new(
                args.out,
                render(
                    report, left_label=args.left_label, right_label=args.right_label
                ),
            )
        else:
            _write_new(args.out, _json(report))
        return 0 if report["status"] == "MEASURED" else 3
    if args.action == "compare-slices":
        from .toolpath_compare import compare

        _write_new(args.out, _json(compare(args.original, args.candidate)))
    elif args.action == "audit":
        from .quality_mesh import audit

        _write_new(args.out, _json(audit(args.source)))
    elif args.action == "repair":
        proof = prepare(
            args.source, args.out, expected_source_sha256=args.expect_source_sha256
        )
        print(
            json.dumps(
                {"bundle": str(args.out), "verification": proof}, ensure_ascii=False
            )
        )
    else:
        from .mesh_repair_verify import verify_repair

        proof = verify_repair(args.source, args.candidate, args.edits)
        _pin(proof["source_sha256"], args.expect_source_sha256, "Source STL")
        _pin(proof["candidate_sha256"], args.expect_candidate_sha256, "Candidate STL")
        _write_new(args.out, _json(proof))
    return 0
