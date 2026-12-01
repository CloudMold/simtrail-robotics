"""First-boot inspection commands. Evaluate evidence and archive immutable records locally."""

import argparse
import json
import math
from pathlib import Path
import sqlite3
import sys

from .inspection import evaluate
from .intake_store import history, save, show


def _unique_object(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError(f"Duplicate JSON key: {key}")
        obj[key] = value
    return obj


def parse_input(raw: bytes):
    """Use the same size, key and numeric rules for HTTP and the local CLI."""
    if len(raw) > 2_000_000:
        raise ValueError("Inspection input exceeds 2 MB.")

    def invalid_constant(value):
        raise ValueError(f"Invalid JSON number: {value}")

    def finite_float(value):
        n = float(value)
        if not math.isfinite(n):
            raise ValueError("Inspection numbers must be finite.")
        return n

    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique_object,
        parse_constant=invalid_constant,
        parse_float=finite_float,
    )


def read_input(path):
    with Path(path).open("rb") as stream:
        return parse_input(stream.read(2_000_001))


def configure(parser):
    commands = parser.add_subparsers(dest="intake_action", required=True)
    commands.add_parser(
        "template", help="Export an empty evidence form for the first-boot recipe."
    )
    for action, help_ in (
        ("evaluate", "Assess raw evidence without storing it."),
        ("run", "Archive a first inspection."),
        ("retest", "Recheck the same unit and compare two assessments."),
    ):
        sub = commands.add_parser(action, help=help_)
        sub.add_argument("capture", type=Path)
        if action != "evaluate":
            sub.add_argument("--db", type=Path, required=True)
        if action == "retest":
            sub.add_argument(
                "--action",
                dest="action_note",
                help="Optional operator note describing the repair or adjustment.",
            )
            sub.add_argument(
                "--against",
                required=True,
                help="Parent record ID or latest for this unit and source.",
            )
    sub = commands.add_parser(
        "history", help="List a unit's measurements in acquisition order."
    )
    sub.add_argument("serial")
    sub.add_argument("--source", choices=["synthetic", "hardware"])
    sub.add_argument("--db", type=Path, required=True)
    sub = commands.add_parser(
        "show", help="Export a saved raw capture, assessment and comparison."
    )
    sub.add_argument("record_id")
    sub.add_argument("--db", type=Path, required=True)


def execute(args):
    try:
        action = args.intake_action
        if action == "template":
            from .inspection import (
                INPUT_SCHEMA,
                PROFILE,
                JOINT_NAMES,
                JOINT_POSES,
                IMU_POSES,
                FOOT_STATES,
            )

            def window():
                return {
                    "run_id": None,
                    "fixture_confirmed": False,
                    "start_ms": None,
                    "end_ms": None,
                    "samples": [],
                }

            print(
                json.dumps(
                    {
                        "schema": INPUT_SCHEMA,
                        "profile": PROFILE,
                        "source": None,
                        "unit_id": None,
                        "run_id": None,
                        "firmware": None,
                        "hardware_revision": None,
                        "fixture_id": None,
                        "fixture_revision": None,
                        "recorded_at": None,
                        "duration_ms": None,
                        "joints": {
                            j: {pose: window() for pose in JOINT_POSES}
                            for j in JOINT_NAMES
                        },
                        "imu": {pose: window() for pose in IMU_POSES},
                        "feet": {load: window() for load in FOOT_STATES},
                    },
                    indent=2,
                )
            )
            return 0
        if action == "history":
            obj = history(args.db, args.serial, args.source)
        elif action == "show":
            obj = show(args.db, args.record_id)
        else:
            payload = read_input(args.capture)
            obj = (
                evaluate(payload)
                if action == "evaluate"
                else save(
                    args.db,
                    payload,
                    against=getattr(args, "against", None),
                    action_note=getattr(args, "action_note", None),
                )
            )
        print(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False))
        if action in ("history", "show"):
            return 0
        result = obj if action == "evaluate" else obj["report"]
        return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}[result["status"]]
    except (OSError, sqlite3.Error, ValueError, UnicodeError, RecursionError) as exc:
        print(f"simtrail intake: {exc}", file=sys.stderr)
        return 2


def main(argv=None):
    parser = argparse.ArgumentParser(prog="simtrail intake", description=__doc__)
    configure(parser)
    return execute(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
