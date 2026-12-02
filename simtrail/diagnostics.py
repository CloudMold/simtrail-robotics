"""Read observations from a saved mission. No simulation or model downloads."""

import math

from . import __version__


# v0.1.0 run files do not embed planner dimensions. Freeze the contract that
# produced those traces instead of applying future default dimensions to them.
_PROFILE_RADII = {"rover": 0.15, "rover-wide": 0.225, "go2": 0.38}


def _dimensions(run):
    robot, planner = run.get("robot"), run.get("planner")
    if robot not in _PROFILE_RADII or planner not in ("astar", "qlearn", "qlearn-tracked"):
        return None
    tracking = run.get("tracking", {})
    if "footprint_radius_m" in tracking and "planning_buffer_m" in tracking:
        sizes = (tracking["footprint_radius_m"], tracking["planning_buffer_m"])
        if all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in sizes):
            return (*sizes, "recorded tracking parameters")
        return None
    if run.get("version") in ("0.1.0", "0.2.0", "0.3.0", "0.4.0", "0.5.0", "0.6.0", "0.7.0", "0.8.0", "0.9.0", "0.10.0", "0.11.0", "0.12.0", "0.13.0", "0.14.0", "0.15.0", "0.15.1", "0.16.0", "0.17.0", __version__):
        return (_PROFILE_RADII[robot], 0.07, "built-in profile for " + run["version"])
    return None


def _features(world, frame, inflation):
    """Yield (name, signed proxy gap, center-to-original-boundary distance, valid)."""
    x, y = frame["x"], frame["y"]
    xmin, ymin, xmax, ymax = world["bounds"]
    off_x = max(xmin - x, 0, x - xmax)
    off_y = max(ymin - y, 0, y - ymax)
    walls = (("left", x - xmin, off_y), ("right", xmax - x, off_y),
             ("bottom", y - ymin, off_x), ("top", ymax - y, off_x))
    for side, normal, overhang in walls:
        gap = normal - inflation
        # NavigationGrid.visible includes the contracted outer boundary.
        yield ("boundary:" + side, gap, math.hypot(normal, overhang), gap >= -1e-9)
    for index, rectangle in enumerate(world["obstacles"]):
        dx = abs(x - rectangle["x"]) - rectangle["w"] / 2
        dy = abs(y - rectangle["y"]) - rectangle["h"] / 2
        # The planner expands rectangles along each axis. At a corner the
        # limiting gap and the Euclidean distance to the original box differ.
        linf = max(dx, dy)
        gap = linf - inflation
        euclidean = math.hypot(max(dx, 0), max(dy, 0)) if linf > 0 else -linf
        # _crosses_box treats touching an expanded obstacle as intersection.
        yield (f"obstacle[{index}]", gap, euclidean, gap > 0)


def _clearance(run, frames):
    dimensions = _dimensions(run)
    if dimensions is None:
        return None
    radius, buffer, basis = dimensions
    world = run["world"]
    features = list(_features(world, frames[-1], radius + buffer))
    limiter = min(features, key=lambda v: (v[1], v[3]))
    nearest = min(features, key=lambda v: v[2])
    window = None
    if not all(f[3] for f in features):
        first_outside = frames[-1]["t"]
        last_safe = None
        for sample in reversed(frames[:-1]):
            if all(f[3] for f in _features(world, sample, radius + buffer)):
                last_safe = sample["t"]
                break
            first_outside = sample["t"]
        window = {"last_safe_sample_s": last_safe, "first_outside_sample_s": first_outside}
    return {
        "assumed_footprint_radius_m": radius, "planning_buffer_m": buffer,
        "geometry_basis": basis, "limiter": limiter[0],
        "signed_proxy_margin_m": round(limiter[1], 8),
        "center_to_geometry_m": round(limiter[2], 8),
        "nearest_raw_geometry": {"feature": nearest[0], "center_distance_m": round(nearest[2], 8)},
        "inside_proxy": window is None, "violation_window": window,
    }


def _probe_counts(learning):
    targets = learning.get("targets", [])
    if not targets:
        return None
    by_target = [{"target": item["target"], "before": item["before_successes"],
                  "after": item["after_successes"], "total": item["probe_starts"]} for item in targets]
    return {**{key: sum(item[key] for item in by_target) for key in ("before", "after", "total")},
            "by_target": by_target}


def analyze_run(record):
    """Diagnose one complete, integrity-checked SimTrail run record.

    Margins describe the planner's XY proxy at recorded base poses. Geometric
    distances are measured from the base center, not from a leg or chassis.
    Times in the violation window are sampled evidence, not interpolated hits.
    """
    frames, metrics = record["frames"], record["metrics"]
    if not frames:
        raise ValueError("Run has no measured frames")
    terminal = {key: frames[-1][key] for key in ("t", "x", "y", "yaw", "target")}
    learning = record.get("learning", {})
    detail = learning.get("failure_detail")
    probes = _probe_counts(learning)
    clearance = _clearance(record, frames)
    reason = metrics["reason"]
    kind = {"collision": "contact", "completed": "completed", "fell": "fell",
            "policy_stalled": "policy_stalled", "no_path": "no_path", "timeout": "timeout"}.get(reason, "unknown")
    observations = [
        f"Reached {len(metrics['reached'])}/{len(record['goals'])} requested stops. "
        f"Recorded {metrics['collisions']} barrier contact event(s)."
    ]
    if probes is not None:
        observations.append(f"After training, {probes['after']}/{probes['total']} grid probes reached their targets.")
    # The recorded cause covers both a disconnected target and a base-pose
    # violation. Attribute a pose-side violation only when geometry supports it.
    if (kind == "policy_stalled" and detail == "pose_or_target_outside_proxy_clearance"
            and clearance is not None and clearance["signed_proxy_margin_m"] < -0.00001):
        kind = "proxy_clearance_exit"
        depth_mm = -clearance["signed_proxy_margin_m"] * 1000
        observations.append(f"The terminal base pose is {depth_mm:.2f} mm inside the planner's excluded region at "
                            f"{clearance['limiter']}. The episode recorded a failed route lookup toward {terminal['target']}.")
    routes = record.get("route_events", [])
    return {
        "kind": kind, "recorded_detail": detail, "terminal": terminal, "last_route": routes[-1] if routes else None,
        "goals": {"requested": record["goals"], "reached": metrics["reached"]}, "probes": probes,
        "clearance": clearance, "observations": observations, "fingerprint": record.get("fingerprint"),
    }
