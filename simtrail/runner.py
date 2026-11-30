"""Run a bounded episode and record the robot's measured physics trajectory."""

from __future__ import annotations

import math

from .navigation import ClearanceReentry, GridPlanner, steering
from .learning import LearnedPlanner
from .rover import Rover
from .world import make_world

ROBOTS = ("rover", "rover-wide", "go2")
PLANNERS = ("astar", "direct", "qlearn", "qlearn-tracked")
LANDMARKS = ("blue", "amber", "home")
CONTROL_DT = 0.02
REACH_RADIUS_M = 0.16
PLANNING_BUFFER_M = 0.07


def _check_scenario(seed: int, robot: str, goals: list[str]) -> None:
    if type(seed) is not int or not 0 <= seed <= 9999:
        raise ValueError("seed must be an integer between 0 and 9999")
    if robot not in ROBOTS:
        raise ValueError(f"robot must be one of {ROBOTS}")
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
    if planner not in PLANNERS:
        raise ValueError(f"planner must be one of {PLANNERS}")
    return _execute(seed, robot, goals, planner)


def _execute(seed, robot, goals, planner, external_route=None):
    _check_scenario(seed, robot, goals)
    world = make_world(seed)
    body = _robot(world, robot)
    try:
        return _simulate(seed, robot, goals, planner, world, body, external_route)
    finally:
        close = getattr(body, "close", None)
        if close:
            close()


def _simulate(seed, robot, goals, planner, world, body, external_route=None):
    grid = None
    if planner == "astar":
        grid = GridPlanner(world, clearance=body.radius + PLANNING_BUFFER_M)
    elif planner in ("qlearn", "qlearn-tracked"):
        grid = LearnedPlanner(world, clearance=body.radius + PLANNING_BUFFER_M, seed=seed)
    recovery = ClearanceReentry(grid) if planner == "qlearn-tracked" else None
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
            if recovery is not None:
                recovery.finish("goal_reached", tick * CONTROL_DT)
            reached.append(goal_name)
            if len(reached) == len(goals):
                reason = "completed"
                break
            route = []
            continue
        if tick >= deadline:
            break
        if recovery and recovery.waypoint is not None:
            action = recovery.update(xy, tick * CONTROL_DT)
            if action == "stop":
                reason = "policy_stalled"
                break
            if action == "replan":
                route = []
        if not route or ((grid is not None or external_route is not None) and tick >= replan_at and
                         (recovery is None or recovery.waypoint is None)):
            if external_route is not None:
                route = external_route(world, body.radius, pose, goal, goal_name, tick * CONTROL_DT)
            else:
                route = grid.route(xy, goal) if grid is not None else [goal]
            if (not route and recovery and grid.failure_detail == "pose_or_target_outside_proxy_clearance"
                    and recovery.start(pose, tick * CONTROL_DT, goal_name)):
                route = [recovery.waypoint]
            if not route:
                reason = "policy_stalled" if isinstance(grid, LearnedPlanner) else "no_path"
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
        elif external_route is not None:
            # Preserve the planner's route. Discard a waypoint only after the
            # measured body has approached it, without cutting untested corners.
            while len(route) > 1 and math.dist(xy, route[0]) <= REACH_RADIUS_M / 2:
                route.pop(0)
        v, w = steering(pose, route[0])
        if recovery and recovery.waypoint is not None:
            v = min(v, recovery.MAX_SPEED)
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
    if recovery is not None:
        recovery.finish(reason, tick * CONTROL_DT)
        result["tracking"] = {"footprint_radius_m": body.radius, "planning_buffer_m": PLANNING_BUFFER_M,
                              "events": recovery.events}
    if isinstance(grid, LearnedPlanner):
        result["learning"] = {"algorithm": "tabular-q-learning", "environment": "discrete-proxy",
                              "targets": grid.reports}
        if grid.failure_detail:
            result["learning"]["failure_detail"] = grid.failure_detail
    return result
