"""Portable run records. A digest detects edits; a rerun checks the physics."""

import hashlib
import json
import math
from importlib.metadata import version

from . import __version__
from .language import compile_prompt
from .runner import PLANNERS, ROBOTS, run_episode


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def fingerprint(record):
    content = {key: val for key, val in record.items() if key != "fingerprint"}
    return hashlib.sha256(canonical(content).encode()).hexdigest()


def run_mission(prompt, seed=7, robot="rover", planner="astar"):
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 240:
        raise ValueError("Enter a mission between 1 and 240 characters.")
    if robot not in ROBOTS or planner not in PLANNERS:
        raise ValueError("Unknown robot or planner.")
    if type(seed) is not int or not 0 <= seed <= 9999:
        raise ValueError("Seed must be an integer from 0 to 9999.")
    mission = compile_prompt(prompt)
    result = run_episode(seed=seed, robot=robot, goals=mission["goals"], planner=planner)
    return finalize_record(result, prompt, mission)


def finalize_record(result, prompt, mission):
    """Attach identical provenance and integrity metadata to a completed physics trial."""
    result.update({
        "schema": "simtrail.run/1",
        "version": __version__,
        "physics": {"engine": "mujoco", "version": version("mujoco")},
        "mission": {"prompt": prompt, **mission},
    })
    if result["robot"] == "go2":
        from .go2 import FILES
        result["artifacts"] = {
            name: {"url": FILES[name][0], "sha256": FILES[name][1]}
            for name in ("go2.xml", "policy.pt")
        }
    result["fingerprint"] = fingerprint(result)
    return result


def verify(record):
    if not isinstance(record, dict) or record.get("schema") != "simtrail.run/1":
        raise ValueError("Unsupported run record.")
    if fingerprint(record) != record.get("fingerprint"):
        raise ValueError("Run record has changed (SHA-256 mismatch).")
    if isinstance(record.get("planner"), str) and record["planner"].startswith("external:"):
        raise ValueError("Rerun the trusted Python script at its recorded planner revision, then compare the two captures with 'simtrail suite compare'.")
    recorded_version = record.get("version")
    same_engine = record.get("physics") == {"engine": "mujoco", "version": version("mujoco")}
    legacy_planners = {"0.1.0": ("astar", "direct", "qlearn"), "0.2.0": PLANNERS, "0.3.0": PLANNERS, "0.4.0": PLANNERS, "0.5.0": PLANNERS, "0.6.0": PLANNERS, "0.7.0": PLANNERS, "0.8.0": PLANNERS, "0.9.0": PLANNERS, "0.10.0": PLANNERS, "0.11.0": PLANNERS, "0.12.0": PLANNERS, "0.13.0": PLANNERS, "0.14.0": PLANNERS, "0.15.0": PLANNERS, "0.15.1": PLANNERS, "0.16.0": PLANNERS, "0.17.0": PLANNERS}
    legacy = isinstance(recorded_version, str) and record.get("planner") in legacy_planners.get(recorded_version, ())
    if not same_engine or (recorded_version != __version__ and not legacy):
        raise ValueError("Install the SimTrail and MuJoCo versions recorded in this file to verify it.")
    try:
        actual = run_mission(record["mission"]["prompt"], record["seed"], record["robot"], record["planner"])
        if legacy:
            actual["version"] = recorded_version
            actual["fingerprint"] = fingerprint(actual)
        if actual["fingerprint"] == record["fingerprint"]:
            return "Verified: identical run and trace."
        if record.keys() != actual.keys():
            raise ValueError("Rerun differs in record fields.")
        for key in actual.keys() - {"frames", "route_events", "metrics", "fingerprint"}:
            if canonical(record[key]) != canonical(actual[key]):
                raise ValueError(f"Rerun differs in {key}.")
        left, right = record["metrics"], actual["metrics"]
        if left.keys() != right.keys():
            raise ValueError("Rerun differs in metric fields.")
        for key in right.keys() - {"distance_m", "sim_seconds"}:
            if canonical(left[key]) != canonical(right[key]):
                raise ValueError(f"Rerun differs in {key}.")
        for key, margin in (("distance_m", 0.02), ("sim_seconds", 0.021)):
            if not math.isclose(left[key], right[key], rel_tol=0, abs_tol=margin):
                raise ValueError(f"Rerun differs in {key}.")
        if len(record["frames"]) != len(actual["frames"]):
            raise ValueError("Rerun differs in trace length.")
        for stored, fresh in zip(record["frames"], actual["frames"]):
            if stored.keys() != fresh.keys() or any(
                canonical(stored[k]) != canonical(fresh[k]) for k in fresh.keys() - {"x", "y", "yaw", "t", "joints_rad"}
            ):
                raise ValueError("Rerun differs in frame annotations.")
            if "joints_rad" in fresh and (
                len(stored["joints_rad"]) != len(fresh["joints_rad"]) or any(
                    abs(a - b) > 0.02 for a, b in zip(stored["joints_rad"], fresh["joints_rad"])
                )
            ):
                raise ValueError("Rerun differs in limb joint measurements.")
            error_xy = math.hypot(stored["x"] - fresh["x"], stored["y"] - fresh["y"])
            error_yaw = math.remainder(stored["yaw"] - fresh["yaw"], 2 * math.pi)
            if not (error_xy <= 0.02 and abs(error_yaw) <= 0.02 and abs(stored["t"] - fresh["t"]) <= 0.001):
                raise ValueError("Rerun differs in the sampled trajectory.")
        if len(record["route_events"]) != len(actual["route_events"]):
            raise ValueError("Rerun differs in planned routes.")
        for stored, fresh in zip(record["route_events"], actual["route_events"]):
            if (stored.keys() != fresh.keys() or stored["target"] != fresh["target"]
                or abs(stored["t"] - fresh["t"]) > 0.021
                or len(stored["waypoints"]) != len(fresh["waypoints"])
                or any(math.dist(a, b) > 0.02 for a, b in zip(stored["waypoints"], fresh["waypoints"]))):
                raise ValueError("Rerun differs in a planned route.")
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError("Malformed run record.") from exc
    return "Verified within tolerance: goals, contacts, elapsed time and sampled base trajectory."
