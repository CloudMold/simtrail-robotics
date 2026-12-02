"""Standard-library entry point for the passive on-device recorder."""

import argparse
import sys
from pathlib import Path


def add_commands(cmds):
    recorder = cmds.add_parser(
        "collect", help="Passively sample an explicitly selected local monitor."
    )
    pre = cmds.add_parser(
        "preflight",
        help="Take one local read and identify missing sources before scheduling a long run.",
    )
    recorder.add_argument("--out", type=Path, required=True)
    pre.add_argument("--out", type=Path)
    for sub in (pre, recorder):
        for name in ("registration", "inputs", "evidence-root"):
            sub.add_argument("--" + name, type=Path, required=True)
        sub.add_argument("--expect-registration-sha256", required=True)
        sub.add_argument("--period-ms", type=int, required=True)
    recover = cmds.add_parser(
        "seal-interrupted",
        help="Seal the surviving bytes of a stopped recording as incomplete.",
    )
    recover.add_argument("recording", type=Path)
    recover.add_argument("--evidence-root", type=Path, required=True)


def execute(args):
    from .endurance_capture import collect, preflight, seal_interrupted
    from .reader_cli import _json, _write_new

    if args.action == "seal-interrupted":
        print(_json(seal_interrupted(args.recording, evidence_root=args.evidence_root)))
        return 0
    if args.action == "preflight":
        result = preflight(
            args.registration,
            args.inputs,
            evidence_root=args.evidence_root,
            period_ns=args.period_ms * 1_000_000,
            expected_registration_sha256=args.expect_registration_sha256,
        )
        _write_new(args.out, _json(result))
        return 0 if result["status"] == "INPUTS_READABLE" else 3
    receipt = collect(
        args.registration,
        args.inputs,
        args.out,
        evidence_root=args.evidence_root,
        period_ns=args.period_ms * 1_000_000,
        expected_registration_sha256=args.expect_registration_sha256,
    )
    print(_json(receipt))
    return 0 if receipt["complete"] else 3


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="simtrail-endurance-recorder", description=__doc__
    )
    add_commands(parser.add_subparsers(dest="action", required=True))
    args = parser.parse_args(argv)
    try:
        return execute(args)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"recorder: {exc}", file=sys.stderr)
        return 2
