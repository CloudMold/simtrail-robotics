import argparse
import json
import sys
from pathlib import Path

from .records import run_mission, verify
from .runner import PLANNERS, ROBOTS


def main(argv=None):
    parser = argparse.ArgumentParser(prog="simtrail", description="A language-to-physics robot mission lab.")
    subs = parser.add_subparsers(dest="command", required=True)
    from .intake import configure as configure_intake
    configure_intake(subs.add_parser("intake", help="Evaluate and archive robot first-boot inspections."))
    from .reader_cli import configure as configure_readers
    configure_readers(subs.add_parser("readers", help="Review repeated, independent readings of the same recordings."))
    from .quality_video import configure as configure_video
    configure_video(subs.add_parser("video", help="Import and recheck local video frame evidence."))
    from .dimension_cli import configure as configure_dimensions
    configure_dimensions(subs.add_parser("dimensions", help="Record dimensional inspections at receiving."))
    from .mesh_cli import configure as configure_mesh
    configure_mesh(subs.add_parser("mesh", help="Audit a CAD file or prepare a verified repair candidate."))
    from .mesh_delivery import configure as configure_delivery
    configure_delivery(subs.add_parser("mesh-delivery", help="Verify which parts changed in a digital delivery."))
    from .servo_cli import configure as configure_servo
    configure_servo(subs.add_parser("servo", help="Inspect isolated XL330 actuator identities and intended bus assignments."))
    from .dossier_cli import configure as configure_dossier
    configure_dossier(subs.add_parser("dossier", help="Prepare a whole-unit acceptance review."))
    from .endurance_cli import configure as configure_endurance
    configure_endurance(subs.add_parser("endurance", help="Inspect continuous operating windows from original telemetry."))
    from .tool_contract_cli import configure as configure_contract
    configure_contract(subs.add_parser("tool-contract", help="Replay tool-call schemas against saved model responses."))
    from .weighing_cli import configure as configure_weighing
    configure_weighing(subs.add_parser("weighing", help="Review static mass, load projection and a measured contact margin."))
    play = subs.add_parser("run", help="Compile a mission, run it, and write the JSON trace.")
    play.add_argument("prompt")
    play.add_argument("--seed", type=int, default=7)
    play.add_argument("--robot", choices=ROBOTS, default="rover")
    play.add_argument("--planner", choices=PLANNERS, default="astar")
    play.add_argument("--out", type=Path)
    check = subs.add_parser("verify", help="Recompute the mission to verify a saved trace.")
    check.add_argument("record", type=Path)
    studio = subs.add_parser("serve", help="Open the local studio and simulation API.")
    studio.add_argument("--port", type=int, default=8765)
    studio.add_argument("--plan", type=Path, help="Load a private local acceptance plan.")
    studio.add_argument("--evidence-root", type=Path, help="Verify attachments under this local directory.")
    studio.add_argument("--ledger", type=Path, help="Enable explicit local archiving and repair retests.")
    studio.add_argument("--registry", type=Path, help="Read the locally frozen trial registrations for batch checks.")
    suite = subs.add_parser("suite", help="Capture and compare navigation runs for a regression gate.")
    actions = suite.add_subparsers(dest="action", required=True)
    capture = actions.add_parser("capture", help="Freeze results from a case matrix or existing run JSON files.")
    capture.add_argument("spec", type=Path, help="JSON file using simtrail.suite/1.")
    capture.add_argument("--out", type=Path, required=True, help="New output directory.")
    capture.add_argument("--planner", help="Override every case's planner.")
    capture.add_argument("--revision", help="Optional operator-supplied source revision or release label.")
    capture.add_argument("--from-records", type=Path, help="Import previously exported <case-id>.json files.")
    compare = actions.add_parser("compare", help="Return 0 for no regressions, 1 for regressions, 2 for input errors.")
    compare.add_argument("baseline", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--out", type=Path, required=True, help="New report directory.")
    compare.add_argument("--max-time-increase-pct", type=float, help="Maximum time increase on completed pairs.")
    args = parser.parse_args(argv)
    try:
        if args.command == "weighing":
            from .weighing_cli import execute
            return execute(args)
        if args.command == "tool-contract":
            from .tool_contract_cli import execute
            return execute(args)
        if args.command == "endurance":
            from .endurance_cli import execute
            return execute(args)
        if args.command == "dossier":
            from .dossier_cli import execute
            return execute(args)
        if args.command == "servo":
            from .servo_cli import execute
            return execute(args)
        if args.command == "mesh-delivery":
            from .mesh_delivery import execute
            return execute(args)
        if args.command == "mesh":
            from .mesh_cli import execute
            return execute(args)
        if args.command == "dimensions":
            from .dimension_cli import execute
            return execute(args)
        if args.command == "video":
            from .quality_video import execute
            return execute(args)
        if args.command == "readers":
            from .reader_cli import execute
            return execute(args)
        if args.command == "intake":
            from .intake import execute
            return execute(args)
        if args.command == "suite":
            from .regression import capture_suite, compare_suites
            if args.action == "capture":
                manifest = capture_suite(args.spec, args.out, args.planner, args.from_records, args.revision)
                print(f"Captured {len(manifest['cases'])} cases in {args.out}")
            else:
                report = compare_suites(args.baseline, args.candidate, args.out, args.max_time_increase_pct)
                counts = ", ".join(f"{count} {name}" for name, count in report["counts"].items())
                print(f"{report['gate'].upper()}: {counts}. Report: {args.out / 'index.html'}")
                return int(report["gate"] != "pass")
        elif args.command == "serve":
            from .server import serve
            if not 1 <= args.port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            from .station import Station
            serve(args.port, station=Station.open(args.plan, args.evidence_root, args.ledger, args.registry))
        elif args.command == "verify":
            if args.record.stat().st_size > 8_000_000:
                raise ValueError("Run record exceeds 8 MB.")
            print(verify(json.loads(args.record.read_text(encoding="utf-8"))))
        else:
            record = run_mission(args.prompt, args.seed, args.robot, args.planner)
            encoded = json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            if args.out:
                args.out.write_text(encoded + "\n", encoding="utf-8")
                print(json.dumps(record["metrics"], ensure_ascii=False))
            else:
                print(encoded)
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        print(f"simtrail: {exc}", file=sys.stderr)
        return 2 if args.command in ("suite", "readers", "video", "dimensions", "mesh", "mesh-delivery", "servo", "dossier", "endurance", "tool-contract", "weighing") else 1
    return 0
