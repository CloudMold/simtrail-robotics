"""Run a bounded episode and record the robot's measured physics trajectory."""

from __future__ import annotations

import math

from .navigation import GridPlanner, steering
from .learning import LearnedPlanner
from .rover import Rover
from .world import make_world

ROBOTS = ("rover", "rover-wide", "go2")
PLANNERS = ("astar", "direct", "qlearn")
LANDMARKS = ("blue", "amber", "home")
CONTROL_DT = 0.02
REACH_RADIUS_M = 0.16


def _check_request(seed: int, robot: str, goals: list[str], planner: str) -> None:
    if type(seed) is not int or not 0 <= seed <= 9999:
        raise ValueError("seed must be an integer between 0 and 9999")
    if robot not in ROBOTS or planner not in PLANNERS:
        raise ValueError(f"robot must be one of {ROBOTS}; planner must be one of {PLANNERS}")
    if not isinstance(goals, list) or not 1 <= len(goals) <= 6 or any(g not in LANDMARKS for g in goals):
        raise ValueError("goals must be an ordered list of 1–6 blue, amber or home landmarks")


def _robot(world: dict, name: str):
    if name == "go2":
        from .go2 import Go2
        return Go2(world)
    return Rover(world, profile="compact" if name == "rover" else "wide")


def run_episode(*, seed: int, robot: str, goals: list[str], planner: str = "astar") -> dict:
    """Run the same closed-loop controller with either a direct or an A* route.

    Frames are sampled at 10 Hz plus the terminal state. Time is simulated time,
    distance is horizontal arc length measured at 50 Hz, and obstacle collisions
    are contact events from the simulator. The run stops at the first collision.
    """
    _check_request(seed, robot, goals, planner)
    world = make_world(seed)
    body = _robot(world, robot)
    try:
        return _simulate(seed, robot, goals, planner, world, body)
    finally:
        close = getattr(body, "close", None)
        if close:
            close()


def _simulate(seed, robot, goals, planner, world, body):
    grid = None
    if planner == "astar":
        grid = GridPlanner(world, clearance=body.radius + 0.07)
    elif planner == "qlearn":
        grid = LearnedPlanner(world, clearance=body.radius + 0.07, seed=seed)
    reached, frames, routes = [], [], []
    route = []
    distance = 0.0
    tick = 0
    deadline = round(40 * len(goals) / CONTROL_DT)
    replan_at = 0
    pose = body.pose()
    reason = "timeout"
    read_joints = getattr(body, "joint_positions", None)

    def capture(target):
        frame = {"t": round(tick * CONTROL_DT, 3), "x": round(pose[0], 5),
                 "y": round(pose[1], 5), "yaw": round(pose[2], 5),
                 "target": target, "collisions": int(body.collision_count)}
        if read_joints is not None:
            frame["joints_rad"] = [round(angle, 5) for angle in read_joints()]
        if frames and frames[-1]["t"] == frame["t"]:
            frames[-1] = frame
        else:
            frames.append(frame)

    while True:
        xy = pose[:2]
        goal_name = goals[len(reached)]
        goal = tuple(world["landmarks"][goal_name])
        if tick % 5 == 0:
            capture(goal_name)
        if body.fallen:
            reason = "fell"
            break
        if body.collision_count:
            reason = "collision"
            break
        if math.dist(xy, goal) <= REACH_RADIUS_M:
            reached.append(goal_name)
            if len(reached) == len(goals):
                reason = "completed"
                break
            route = []
            continue
        if tick >= deadline:
            break
        if not route or (grid is not None and tick >= replan_at):
            route = grid.route(xy, goal) if grid is not None else [goal]
            if not route:
                reason = "policy_stalled" if planner == "qlearn" else "no_path"
                break
            record = {"t": round(tick * CONTROL_DT, 3), "target": goal_name,
                      "waypoints": [[round(x, 4), round(y, 4)] for x, y in route]}
            if not routes or record["waypoints"] != routes[-1]["waypoints"] or goal_name != routes[-1]["target"]:
                routes.append(record)
            replan_at = tick + 75

        # Never cut an inflated corner to skip a waypoint. The visibility check
        # uses the current physical position, not the last planned position.
        if grid is not None:
            while len(route) > 1 and grid.visible(xy, route[1]):
                route.pop(0)
        v, w = steering(pose, route[0])
        body.step(v, w)
        pose = body.pose()
        if not all(math.isfinite(value) for value in pose):
            raise RuntimeError("Non-finite pose from physics backend")
        distance += math.dist(xy, pose[:2])
        tick += 1

    capture(goal_name)
    metrics = {"success": reason == "completed", "reached": reached,
               "collisions": int(body.collision_count), "distance_m": round(distance, 4),
               "sim_seconds": round(tick * CONTROL_DT, 3), "reason": reason}
    result = {"seed": seed, "robot": robot, "planner": planner, "goals": list(goals),
              "world": world, "frames": frames, "route_events": routes, "metrics": metrics}
    if read_joints is not None:
        result["joint_names"] = list(body.joint_names)
    if isinstance(grid, LearnedPlanner):
        result["learning"] = {"algorithm": "tabular-q-learning", "environment": "discrete-proxy",
                              "targets": grid.reports}
        if grid.failure_detail:
            result["learning"]["failure_detail"] = grid.failure_detail
    return result
