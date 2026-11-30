"""Run a trusted Python planner in the same trials as SimTrail's built-ins.

See examples/custom_planner.py for a runnable two-revision comparison.
"""
import math
import re
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import dataclass
from itertools import islice
from numbers import Real

from .language import compile_prompt
from .navigation import Point
from .records import finalize_record
from .runner import _execute


@dataclass(frozen=True)
class PlanningRequest:
    """A snapshot in arena coordinates (+x right, +y up; metres and radians)."""

    robot: str
    seed: int
    world: dict
    pose: tuple[float, float, float]
    goal: Point
    goal_name: str
    sim_seconds: float
    footprint_radius_m: float


def _waypoints(points: Iterable[Point]) -> list[Point]:
    try:
        path = list(islice(iter(points), 1025))
        if isinstance(points, (str, bytes, dict)) or len(path) > 1024:
            raise ValueError
        result = []
        for point in path:
            x, y = point
            if any(isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v)
                   for v in (x, y)):
                raise ValueError
            result.append((float(x), float(y)))
        return result
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Planner must return up to 1024 finite (x, y) waypoints in metres.") from exc


def run_custom_mission(
    prompt: str, *, planner_id: str, revision: str,
    plan: Callable[[PlanningRequest], Iterable[Point]], seed: int = 7, robot: str = "rover",
) -> dict:
    """Execute a locally supplied planner and return a fingerprinted run record.

    The callback receives the measured pose when a goal changes or at the next
    1.5-second replan. Return waypoints in order or an empty sequence for no
    path. SimTrail handles the 50 Hz steering & physics loop, terminal checks
    and trace recording. The supplied world snapshot can be edited privately.

    Use a unique revision per implementation/configuration, e.g. a Git commit
    and config digest. Rerun the same script to reproduce an external record.
    The record contains the declared identity and trajectory, never executable
    code. Only call this function with a planner you already trust locally.
    """
    if not callable(plan):
        raise ValueError("plan must be a callable supplied by the local experiment.")
    if not isinstance(planner_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,62}", planner_id):
        raise ValueError("planner_id must contain 1–63 lowercase letters, digits, dots or hyphens.")
    if not isinstance(revision, str) or not 1 <= len(revision) <= 128 or not revision.strip() or not revision.isprintable():
        raise ValueError("revision must be a non-empty printable label up to 128 characters.")
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 240:
        raise ValueError("Enter a mission between 1 and 240 characters.")

    def route(world, radius, pose, goal, goal_name, time):
        request = PlanningRequest(robot=robot, seed=seed, world=deepcopy(world), pose=tuple(pose),
                                  goal=goal, goal_name=goal_name, sim_seconds=time, footprint_radius_m=radius)
        return _waypoints(plan(request))

    mission = compile_prompt(prompt)
    run = _execute(seed, robot, mission["goals"], "external:" + planner_id, route)
    run["planner_source"] = {"kind": "python-callback", "id": planner_id, "revision": revision}
    return finalize_record(run, prompt, mission)
