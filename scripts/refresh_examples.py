"""Regenerate the published replays using the same entry point as the CLI."""
import argparse
from pathlib import Path

from simtrail.records import canonical, run_mission, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-go2", action="store_true", help="Requires the CPU Torch extra and cached Go2 files.")
    args = parser.parse_args()
    dest = Path(__file__).resolve().parents[1] / "simtrail" / "web"
    names = {"rover": "example", "rover-wide": "example-wide"}
    if args.with_go2:
        names["go2"] = "example-go2"
    for robot, base in names.items():
        # These nine stable replay slots back the public three-way comparison.
        for planner in ("astar", "direct", "qlearn"):
            record = run_mission("Visit blue, then amber, and return home", 7, robot, planner)
            verify(record)
            suffix = ("-run" if robot == "rover" else "") if planner == "astar" else "-" + planner
            path = dest / (base + suffix + ".json")
            path.write_text(canonical(record) + "\n", encoding="utf-8")
            print(path.name, record["metrics"], flush=True)


if __name__ == "__main__":
    main()
