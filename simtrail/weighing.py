"""Static mass and horizontal vertical-resultant projection on a level force platform."""

import math
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from itertools import combinations

from .inspection import _digest
from .quality_readers import _integer, _keys, _sha, _text

REGISTRATION = "simtrail.weighing-registration/1"
CAPTURE = "simtrail.weighing-capture/1"
REPORT = "simtrail.weighing-report/1"
IDENTITY = (
    "source",
    "profile",
    "model",
    "configuration",
    "hardware_revision",
    "firmware",
    "fixture_id",
    "fixture_revision",
    "frame_id",
    "unit_id",
    "run_id",
)
DRAFT_FIELDS = (
    "firmware",
    "fixture_id",
    "fixture_revision",
    "frame_id",
    "unit_id",
    "run_id",
)
CONDITIONS = ("rigid_platform", "level", "static", "no_external_load", "phase_sequence")
METRICS = ("mass_mg", "cop_x_um", "cop_y_um", "margin_um")
PHASES = ("tare_mg", "loaded_mg", "zero_after_mg")
LIMIT = 2**62 - 1


def _valid_int(x):
    return _integer(x, -LIMIT, LIMIT)


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _noncollinear(points, errors):
    # Moving each coordinate by at most e changes two edge vectors by at most
    # ea+eb and ea+ec per component. One guaranteed triangle is sufficient.
    for i, j, k in combinations(range(len(points)), 3):
        a, b, c = points[i], points[j], points[k]
        u = errors[i] + errors[j]
        v = errors[i] + errors[k]
        error = (
            (abs(b[0] - a[0]) + abs(b[1] - a[1])) * v
            + (abs(c[0] - a[0]) + abs(c[1] - a[1])) * u
            + 2 * u * v
        )
        if abs(_cross(a, b, c)) > error:
            return True
    return False


def validate_registration(reg):
    if (
        not _keys(reg, {"schema", *IDENTITY, "supports", "criteria"})
        or reg["schema"] != REGISTRATION
    ):
        raise ValueError("Invalid weighing registration schema or fields.")
    if not all(
        _text(reg[k], 256) or k in DRAFT_FIELDS and reg[k] is None for k in IDENTITY
    ) or reg["source"] not in ("hardware", "synthetic"):
        raise ValueError(
            "Declare the source, assembly configuration, unit and station identity."
        )
    supports = reg["supports"]
    if not isinstance(supports, list) or (supports and not 3 <= len(supports) <= 32):
        raise ValueError("Register 3–32 independent vertical force supports.")
    ids, points = set(), []
    for s in supports:
        if (
            not _keys(
                s,
                {"id", "x_um", "y_um", "xy_error_um", "net_error_mg", "zero_limit_mg"},
            )
            or not _text(s["id"], 256)
            or s["id"].casefold() in ids
            or not _valid_int(s["x_um"])
            or not _valid_int(s["y_um"])
            or any(
                s[k] is not None and not _integer(s[k], 0, LIMIT)
                for k in ("xy_error_um", "net_error_mg", "zero_limit_mg")
            )
        ):
            raise ValueError(
                "Specify unique support identifiers, integer micrometre coordinates and nonnegative error bounds or null."
            )
        ids.add(s["id"].casefold())
        points.append((s["x_um"], s["y_um"]))
    if (
        len(set(points)) != len(points)
        or points
        and not _noncollinear(points, [0] * len(points))
    ):
        raise ValueError("The support locations must be distinct and span a plane.")
    criteria = reg["criteria"]
    if not isinstance(criteria, dict) or not criteria or set(criteria) - set(METRICS):
        raise ValueError("Select at least one supported static weighing criterion.")
    for name, rule in criteria.items():
        if (
            not _keys(rule, {"use", "lower", "upper"})
            or rule["use"] not in ("required", "reference")
            or any(
                v is not None and (not _valid_int(v) or name == "mass_mg" and v < 0)
                for v in (rule["lower"], rule["upper"])
            )
            or rule["lower"] is not None
            and rule["upper"] is not None
            and rule["lower"] > rule["upper"]
        ):
            raise ValueError(
                "Use inclusive integer bounds in the registered unit, or null."
            )
    return deepcopy(reg)


def plan_digest(reg):
    return _digest(validate_registration(reg))


def policy_digest(reg):
    policy = validate_registration(reg)
    for key in ("unit_id", "run_id"):
        del policy[key]
    return _digest(policy)


def template(reg):
    reg = validate_registration(reg)
    return {
        "schema": CAPTURE,
        "plan_sha256": _digest(reg),
        **{k: reg[k] for k in IDENTITY},
        "readings": [
            {"support_id": s["id"], **dict.fromkeys(PHASES)} for s in reg["supports"]
        ],
        "footprint": None,
    }


def project_vertical_resultant(total, weighted_x, weighted_y):
    """Divide two supplied horizontal first moments by the positive vertical total.

    The adapter supplies consistent units and the correct signs for its coordinate frame.
    """
    for n in (total, weighted_x, weighted_y):
        if (
            type(n) not in (int, Decimal, Fraction)
            or isinstance(n, Decimal)
            and not n.is_finite()
        ):
            raise ValueError("Supply finite exact integer, rational or decimal totals.")
    if total <= 0:
        raise ValueError("The vertical resultant must be positive.")
    return Fraction(weighted_x) / Fraction(total), Fraction(weighted_y) / Fraction(
        total
    )


def _checked_flags(flags, allowed):
    if not isinstance(flags, (list, tuple, set, frozenset)) or not all(
        isinstance(k, str) and k in allowed for k in flags
    ):
        raise ValueError("Trusted checks must name registered evidence roles.")
    return set(flags)


def _capture(reg, capture):
    if capture is None:
        return {}, None, ["missing_capture"]
    if (
        not _keys(
            capture, {"schema", *IDENTITY, "plan_sha256", "readings", "footprint"}
        )
        or capture["schema"] != CAPTURE
        or capture["plan_sha256"] != _digest(reg)
        or any(capture[k] != reg[k] for k in IDENTITY)
    ):
        return {}, None, ["capture_identity_mismatch"]
    readings = capture["readings"]
    if not isinstance(readings, list) or len(readings) > 128:
        return {}, None, ["invalid_readings"]
    allowed = {s["id"] for s in reg["supports"]}
    result = {}
    issues = set()
    for row in readings:
        if (
            not _keys(row, {"support_id", *PHASES})
            or not _text(row["support_id"], 256)
            or row["support_id"] not in allowed
        ):
            issues.add("unregistered_or_malformed_reading")
            continue
        key = row["support_id"]
        if key in result:
            issues.add("duplicate_support_reading")
            result[key] = {}
        else:
            result[key] = row
    return result, capture["footprint"], sorted(issues)


def _support(s, row, calibrated):
    issues = []
    readings = {k: row[k] if _valid_int(row.get(k)) else None for k in PHASES}
    tare, load, zero = (readings[k] for k in PHASES)
    net = load - tare if load is not None and tare is not None else None
    drift = zero - tare if zero is not None and tare is not None else None
    error = s["net_error_mg"]
    interval = (
        [net - error, net + error] if net is not None and error is not None else None
    )
    if net is None:
        issues.append("missing_or_invalid_force_reading")
    elif net < 0:
        issues.append("negative_net_reaction")
    if s["id"] not in calibrated:
        issues.append("unverified_support_calibration")
    if error is None:
        issues.append("unknown_net_force_error")
    if drift is None:
        issues.append("missing_zero_recheck")
    if s["zero_limit_mg"] is None:
        issues.append("unknown_zero_drift_limit")
    elif drift is not None and abs(drift) > s["zero_limit_mg"]:
        issues.append("zero_recheck_out_of_range")
    return {
        **s,
        **readings,
        "net_mg": net,
        "net_interval_mg": interval,
        "zero_drift_mg": drift,
        "calibration_verified": s["id"] in calibrated,
        "net_interval_qualified": not issues,
        "issues": issues,
    }


def _extreme(supports, axis, maximum):
    # At an optimum, weights on the high (low) side of the weighted mean
    # take their upper endpoints for maximization (minimization). Enumerate
    # all transitions in that sorted order, without rounding or division by zero.
    rows = sorted(
        (
            (s[axis] + (1 if maximum else -1) * s["xy_error_um"], *s["net_interval_mg"])
            for s in supports
        ),
        reverse=maximum,
    )
    total = sum(lo for _, lo, _ in rows)
    moment = sum(lo * x for x, lo, _ in rows)
    values = [Fraction(moment, total)]
    for x, lo, hi in rows:
        total += hi - lo
        moment += (hi - lo) * x
        values.append(Fraction(moment, total))
    return (max if maximum else min)(values)


def _out(a, b):
    return [math.floor(a), math.ceil(b)]


def _root_interval(q):
    lo = math.isqrt(q.numerator // q.denominator)
    return lo, lo if lo * lo * q.denominator == q.numerator else lo + 1


def _nearest(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    q = (a[0] + t * dx, a[1] + t * dy)
    return (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2, q


def _footprint(raw, reg, nominal, xy_bounds, verified):
    if raw is None:
        return None
    summary = {
        "kind": None,
        "frame_id": None,
        "vertices_um": [],
        "vertex_error_um": None,
        "verified": False,
        "observation_verified": False,
        "margin_um": None,
        "margin_interval_um": None,
        "reason": "invalid_footprint",
    }
    if not _keys(raw, {"kind", "frame_id", "vertices_um", "vertex_error_um"}):
        return summary
    vertices = raw["vertices_um"]
    e = raw["vertex_error_um"]
    if (
        raw["kind"] not in ("measured", "cad-reference")
        or not _text(raw["frame_id"], 256)
        or not isinstance(vertices, list)
        or not 3 <= len(vertices) <= 65
        or not all(
            isinstance(v, list) and len(v) == 2 and all(_valid_int(n) for n in v)
            for v in vertices
        )
        or e is not None
        and not _integer(e, 0, LIMIT)
    ):
        return summary
    summary.update(
        kind=raw["kind"],
        frame_id=raw["frame_id"],
        vertices_um=deepcopy(vertices),
        vertex_error_um=e,
    )
    if raw["frame_id"] != reg["frame_id"]:
        summary["reason"] = "footprint_frame_mismatch"
        return summary
    pts = list(map(tuple, vertices))
    if pts[0] == pts[-1]:
        pts.pop()  # A conventional explicitly closed ring has one copy of its first point at the end.
    if not 3 <= len(pts) <= 64:
        return summary
    # All vertices must lie on or inside each directed edge, with at least
    # one noncollinear turn. Collinear edge samples are allowed; unordered
    # or self-intersecting rings and collinear reversals are rejected.
    edges = list(zip(pts, pts[1:] + pts[:1]))
    if len(set(pts)) != len(pts):
        return summary
    turns = {
        (_cross(a, b, c) > 0) - (_cross(a, b, c) < 0)
        for a, b in edges
        for c in pts
        if c not in (a, b)
    }
    turns.discard(0)
    if turns not in ({1}, {-1}):
        return summary
    summary["observation_verified"] = raw["kind"] == "measured" and verified
    if nominal is None:
        summary["reason"] = "projection_unavailable"
        return summary
    winding = turns.pop()
    inside = all(winding * _cross(a, b, nominal) >= 0 for a, b in edges)
    square, edge, closest = min(
        (d, i, q)
        for i, (a, b) in enumerate(edges)
        for d, q in [_nearest(nominal, a, b)]
    )
    sign = (1 if inside else -1) if square else 0
    summary.update(
        margin_um=sign * math.sqrt(float(square)),
        signed_side=sign,
        distance_squared_um2=str(square),
        closest_edge_index=edge,
        closest_point_exact_um=list(map(str, closest)),
    )
    if raw["kind"] == "cad-reference":
        summary["reason"] = "cad_reference_only"
    elif not verified:
        summary["reason"] = "unverified_measured_footprint"
    elif e is None:
        summary["reason"] = "unknown_footprint_error"
    elif not _noncollinear(pts, [e] * len(pts)):
        summary["reason"] = "footprint_geometry_uncertain"
    elif xy_bounds is None:
        summary["reason"] = "projection_interval_unavailable"
    else:
        # A convex hull moves by at most e in Hausdorff distance when every
        # registered contact vertex moves by at most e (Euclidean units).
        # The signed Euclidean boundary distance for a convex set is 1-Lipschitz
        # in both point position and support-function / Hausdorff perturbations.
        deviation2 = sum(
            max(abs(lo - v), abs(hi - v)) ** 2
            for v, (lo, hi) in zip(nominal, xy_bounds)
        )
        radius = _root_interval(deviation2)[1] + e
        low, high = _root_interval(square)
        if sign < 0:
            low, high = -high, -low
        summary.update(
            verified=True,
            reason="measured_footprint_and_projection",
            margin_interval_um=[low - radius, high + radius],
            projection_and_footprint_error_um=radius,
        )
    return summary


def _criterion(rule, interval, issues):
    issues = list(dict.fromkeys(issues))
    status = "INCONCLUSIVE"
    lo, hi = rule["lower"], rule["upper"]
    if lo is None and hi is None:
        issues.append("criterion_limits_unknown")
    if interval is None and not issues:
        issues.append("metric_interval_unavailable")
    if not issues:
        a, b = interval
        if (lo is None or a >= lo) and (hi is None or b <= hi):
            status = "PASS"
        elif lo is not None and b < lo or hi is not None and a > hi:
            status = "FAIL"
        else:
            issues.append("uncertainty_overlaps_limit")
    return {
        **rule,
        "status": status,
        "reason": issues[0]
        if issues
        else "within_limits"
        if status == "PASS"
        else "outside_limits",
        "issues": issues,
        "interval": interval,
    }


def evaluate(
    reg,
    capture,
    *,
    expected_registration_sha256,
    verified_conditions=(),
    calibrated_supports=(),
    coordinates_verified=False,
    footprint_verified=False,
    approved_criteria=(),
):
    reg = validate_registration(reg)
    pin = _digest(reg)
    if not _sha(expected_registration_sha256) or expected_registration_sha256 != pin:
        raise ValueError(
            "Weighing registration differs from the independently selected digest."
        )
    conditions = _checked_flags(verified_conditions, CONDITIONS)
    calibrated = _checked_flags(calibrated_supports, {s["id"] for s in reg["supports"]})
    approved = _checked_flags(approved_criteria, reg["criteria"])
    if type(coordinates_verified) is not bool or type(footprint_verified) is not bool:
        raise ValueError("Evidence verification flags must be booleans.")
    raw, foot, common = _capture(reg, capture)
    if any(reg[k] is None for k in DRAFT_FIELDS):
        common.append("incomplete_unit_or_fixture_identity")
    common.extend("unverified_" + k for k in CONDITIONS if k not in conditions)
    supports = [_support(s, raw.get(s["id"], {}), calibrated) for s in reg["supports"]]
    for s in supports:
        common.extend(s["issues"])
    if not supports:
        common.append("support_layout_unregistered")
    common = list(dict.fromkeys(common))
    total = (
        sum(s["net_mg"] for s in supports)
        if supports and all(s["net_mg"] is not None for s in supports)
        else None
    )
    if total is not None and total <= 0:
        common.append("nonpositive_total")
    mass_bounds = None
    nominal = None
    if total and total > 0 and all(s["net_mg"] >= 0 for s in supports):
        nominal = project_vertical_resultant(
            total,
            *[
                sum(s["net_mg"] * s[axis] for s in supports)
                for axis in ("x_um", "y_um")
            ],
        )
    if not common:
        mass_bounds = [sum(s["net_interval_mg"][i] for s in supports) for i in range(2)]
        if mass_bounds[0] <= 0:
            common.append("positive_total_unconfirmed")
            mass_bounds = None
    if any(
        s["net_interval_mg"] is not None and s["net_interval_mg"][0] < 0
        for s in supports
    ):
        common.append("nonnegative_reactions_unconfirmed")
    xy_issues = list(common)
    if not coordinates_verified:
        xy_issues.append("unverified_support_coordinates")
    xy_errors = [s["xy_error_um"] for s in supports]
    if any(x is None for x in xy_errors):
        xy_issues.append("unknown_support_position_error")
    elif not _noncollinear([(s["x_um"], s["y_um"]) for s in supports], xy_errors):
        xy_issues.append("noncollinear_supports_unconfirmed")
    xy_bounds = None
    if not xy_issues:
        xy_bounds = [
            (_extreme(supports, axis, False), _extreme(supports, axis, True))
            for axis in ("x_um", "y_um")
        ]
    proj = {
        "x_um": float(nominal[0]) if nominal else None,
        "y_um": float(nominal[1]) if nominal else None,
        "x_exact_um": str(nominal[0]) if nominal else None,
        "y_exact_um": str(nominal[1]) if nominal else None,
        "x_interval_um": _out(*xy_bounds[0]) if xy_bounds else None,
        "y_interval_um": _out(*xy_bounds[1]) if xy_bounds else None,
        "issues": xy_issues,
    }
    footprint = _footprint(foot, reg, nominal, xy_bounds, footprint_verified)
    intervals = {
        "mass_mg": mass_bounds,
        "cop_x_um": proj["x_interval_um"],
        "cop_y_um": proj["y_interval_um"],
        "margin_um": footprint["margin_interval_um"] if footprint else None,
    }
    verdicts = {}
    for k, rule in reg["criteria"].items():
        reasons = list(common if k == "mass_mg" else xy_issues)
        if k == "margin_um" and intervals[k] is None:
            reasons.append(
                footprint["reason"] if footprint else "measured_footprint_missing"
            )
        if k not in approved:
            reasons.append("criterion_unapproved")
        verdicts[k] = _criterion(rule, intervals[k], reasons)
    required = {v["status"] for v in verdicts.values() if v["use"] == "required"}
    if not required:
        common.append("no_required_criterion")
    status = (
        "FAIL"
        if "FAIL" in required
        else "PASS"
        if required == {"PASS"}
        else "INCONCLUSIVE"
    )
    return {
        "schema": REPORT,
        **{k: reg[k] for k in IDENTITY},
        "registration_sha256": pin,
        "policy_sha256": policy_digest(reg),
        "conditions": {k: k in conditions for k in CONDITIONS},
        "supports": supports,
        "mass": {"value_mg": total, "interval_mg": mass_bounds},
        "projection": proj,
        "footprint": footprint,
        "criteria": verdicts,
        "issues": list(
            dict.fromkeys(
                [
                    *common,
                    *(
                        msg
                        for c in verdicts.values()
                        if c["use"] == "required"
                        for msg in c["issues"]
                    ),
                ]
            )
        ),
        "failed_criteria": [
            k
            for k, c in verdicts.items()
            if c["use"] == "required" and c["status"] == "FAIL"
        ],
        "inconclusive_criteria": [
            k
            for k, c in verdicts.items()
            if c["use"] == "required" and c["status"] == "INCONCLUSIVE"
        ],
        "status": status,
        "physical_status": status if reg["source"] == "hardware" else "INCONCLUSIVE",
        "disposition": "static_criterion_only",
        "height_observable": False,
        "motion_evaluated": False,
    }
