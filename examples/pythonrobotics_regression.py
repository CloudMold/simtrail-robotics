"""Test the effect of a robot-radius configuration change on an upstream planner.

This optional CPU example runs Atsushi Sakai and Nikos Kanargias's original
PythonRobotics AStarPlanner. Supply a trusted local copy of the pinned file.
The upstream library uses the MIT license. Its code is not bundled here:
https://github.com/AtsushiSakai/PythonRobotics/blob/ef64608ceb0012f2a0b3d532fddc80243e807cfa/LICENSE

From a SimTrail checkout, with Git, curl and uv installed:

    work=$(mktemp -d)
    rev=ef64608ceb0012f2a0b3d532fddc80243e807cfa
    curl -fLsS "https://raw.githubusercontent.com/AtsushiSakai/PythonRobotics/$rev/PathPlanning/AStar/a_star.py" -o "$work/a_star.py"
    uv run --with matplotlib python examples/pythonrobotics_regression.py "$work/a_star.py" "$work/runs"
    uv run simtrail suite capture "$work/runs/suite.json" --from-records "$work/runs/footprint" --out "$work/good"
    uv run simtrail suite capture "$work/runs/suite.json" --from-records "$work/runs/point" --out "$work/suspect"
    uv run simtrail suite compare "$work/good" "$work/suspect" --out "$work/report"

The comparison intentionally exits 1 when removing the radius introduces a
collision. Both variants use the same planner, rasterization and physics.
"""

import argparse
from contextlib import redirect_stdout
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import io
import json
import math
import os
from pathlib import Path

from simtrail.integration import PlanningRequest, run_custom_mission


UPSTREAM_REV = "ef64608ceb0012f2a0b3d532fddc80243e807cfa"
UPSTREAM_SHA256 = "387293061a8509557bb80a02a0f279b0b2b4629c0189db661a93fee5d9e0b74a"
PLANNER_ID = "pythonrobotics.astar"
CELL_CM = 10


def load_upstream(source):
    if source.is_dir():
        source = source / "PathPlanning/AStar/a_star.py"
    if hashlib.sha256(source.read_bytes()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError(f"Expected unmodified a_star.py from PythonRobotics {UPSTREAM_REV}")
    os.environ.setdefault("MPLBACKEND", "Agg")
    spec = spec_from_file_location("simtrail_example_upstream_astar", source)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot import the upstream module at {source}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    # This is the upstream module's public display switch; no source patch.
    module.show_animation = False
    return module.AStarPlanner


def occupied_points(world):
    # The upstream grid rounds its world bounds to whole length units. Use
    # integer centimetres throughout the upstream call for this 4.4 m arena.
    xmin, ymin, xmax, ymax = (round(m * 100) for m in world["bounds"])
    points = []
    for x in range(xmin, xmax + 1, CELL_CM):
        for y in range(ymin, ymax + 1, CELL_CM):
            boundary = x in (xmin, xmax) or y in (ymin, ymax)
            occupied = any(abs(x / 100 - o["x"]) <= o["w"] / 2 and
                           abs(y / 100 - o["y"]) <= o["h"] / 2 for o in world["obstacles"])
            if boundary or occupied:
                points.append((x, y))
    return zip(*points)


def make_route(planner_type, use_footprint):
    grid = None

    def plan(request: PlanningRequest):
        nonlocal grid
        # PythonRobotics prints its grid and each replanning event.
        with redirect_stdout(io.StringIO()):
            if grid is None:
                ox, oy = occupied_points(request.world)
                rr = 100 * request.footprint_radius_m if use_footprint else 0.0
                grid = planner_type(ox, oy, CELL_CM, rr)
            x, y, _ = request.pose
            gx, gy = request.goal
            xs, ys = grid.planning(100 * x, 100 * y, 100 * gx, 100 * gy)

        # The upstream API returns the goal first. A failed search can return
        # a singleton goal. Only accept a path connected to the measured start.
        path = list(reversed([(px / 100, py / 100) for px, py in zip(xs, ys)]))
        half_cell_diagonal = CELL_CM / 100 / math.sqrt(2)
        if not path or math.dist(path[0], (x, y)) > half_cell_diagonal + 1e-9:
            return []
        return [*path[1:], request.goal]

    return plan


def export(source: Path, destination: Path):
    planner_type = load_upstream(source)
    destination.mkdir(parents=True, exist_ok=False)
    cases = []
    for robot in ("rover", "rover-wide"):
        case_id = f"{robot}-blue-s7"
        task = {"prompt": "Visit blue", "seed": 7, "robot": robot}
        cases.append({"id": case_id, "planner": "external:" + PLANNER_ID, **task})
        for mode in ("footprint", "point"):
            run = run_custom_mission(**task, planner_id=PLANNER_ID,
                                     revision=f"{UPSTREAM_REV}/grid-{CELL_CM}cm/radius-{mode}",
                                     plan=make_route(planner_type, mode == "footprint"))
            target = destination / mode
            target.mkdir(exist_ok=True)
            (target / f"{case_id}.json").write_text(json.dumps(run) + "\n", encoding="utf-8")
            print(case_id, mode, run["metrics"])
    suite = {"schema": "simtrail.suite/1", "cases": cases}
    (destination / "suite.json").write_text(json.dumps(suite, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="Pinned upstream a_star.py or PythonRobotics checkout")
    parser.add_argument("out", type=Path, help="New output directory")
    args = parser.parse_args()
    export(args.source, args.out)
