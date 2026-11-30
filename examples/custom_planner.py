"""Two revisions of a local route planner on a single simulated delivery.

Run from an installed checkout, using a new output directory:

    out=/tmp/my-planner-demo
    uv run python examples/custom_planner.py "$out"
    uv run simtrail suite capture "$out/suite.json" --from-records "$out/v1" --out "$out/baseline"
    uv run simtrail suite capture "$out/suite.json" --from-records "$out/v2" --out "$out/candidate"
    uv run simtrail suite compare "$out/baseline" "$out/candidate" --out "$out/report"

Swap the two capture directories to exercise an intentional regression in a
local CI job. In an existing project, pass a function from each checkout
and use the Git commit and any config digest as the revision.
"""
import argparse
import json
from pathlib import Path

from simtrail.integration import PlanningRequest, run_custom_mission


def straight(request: PlanningRequest):
    return [request.goal]


def delivery_lane(request: PlanningRequest):
    """Take the lane above the shelf on the way to the blue station."""
    shelf = request.world["obstacles"][0]
    buffer = request.footprint_radius_m + 0.22
    lane_y = shelf["y"] + shelf["h"] / 2 + buffer
    exit_x = shelf["x"] + shelf["w"] / 2 + buffer
    x, y, _ = request.pose
    waypoints = []
    if x < exit_x - 0.08:
        if y < lane_y - 0.08:
            waypoints.append((x, lane_y))
        waypoints.append((exit_x, lane_y))
    return [*waypoints, request.goal]


def export_example(directory: Path):
    directory.mkdir(parents=True, exist_ok=False)
    task = {"prompt": "Visit blue", "robot": "rover", "seed": 7}
    case_id = "blue-delivery"
    planner_id = "warehouse-demo"
    suite = {"schema": "simtrail.suite/1", "cases": [
        {"id": case_id, "planner": "external:" + planner_id, **task},
    ]}
    (directory / "suite.json").write_text(json.dumps(suite, indent=2) + "\n", encoding="utf-8")
    for revision, callback in (("v1", straight), ("v2", delivery_lane)):
        run = run_custom_mission(**task, planner_id=planner_id, revision=revision, plan=callback)
        version_dir = directory / revision
        version_dir.mkdir()
        (version_dir / f"{case_id}.json").write_text(json.dumps(run) + "\n", encoding="utf-8")
        print(revision, run["metrics"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export both external planner revisions and a suite manifest.")
    parser.add_argument("directory", type=Path)
    export_example(parser.parse_args().directory)
