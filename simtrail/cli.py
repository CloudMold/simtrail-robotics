import argparse
import json
import sys
from pathlib import Path

from .records import run_mission, verify
from .runner import PLANNERS, ROBOTS


def main(argv=None):
    parser = argparse.ArgumentParser(prog="simtrail", description="A language-to-physics robot mission lab.")
    subs = parser.add_subparsers(dest="command", required=True)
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
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            from .server import serve
            if not 1 <= args.port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            serve(args.port)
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
        return 1
    return 0
