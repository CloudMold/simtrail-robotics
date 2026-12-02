"""Single-piece, axis-aligned external dimension checks in integer nanometres."""

import math
import re
from copy import deepcopy
from fractions import Fraction

from .inspection import _aware_time, _digest
from .quality_evidence import _portable_ref
from .quality_readers import _integer, _keys, _sha, _text

PLAN = "simtrail.dimensional-plan/1"
CAPTURE = "simtrail.dimensional-capture/1"
REPORT = "simtrail.dimensional-report/1"
AXES = ("x", "y", "z")
UNITS = {"mm": 1_000_000, "in": 25_400_000}
IDENTITY = (
    "profile",
    "part_id",
    "side",
    "hardware_revision",
    "fixture_id",
    "fixture_revision",
    "source",
    "instrument_id",
)
SAMPLE = ("unit_id", "piece_id", "lot_id", "run_id", "recorded_at")
MAX_NM = 2**63 - 1


def _decimal(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,16})?", value
    ):
        raise ValueError(
            "Use a nonnegative plain decimal string for dimensions and scale."
        )
    return Fraction(value)


def to_nm(value, unit):
    if unit not in ("mm", "in"):
        raise ValueError("Select mm or in for each reading.")
    length = _decimal(value) * UNITS[unit]
    if length.denominator != 1 or length > MAX_NM:
        raise ValueError("Reading must resolve to whole nanometres within range.")
    return int(length)


def validate_plan(plan):
    if (
        not _keys(plan, {"schema", *IDENTITY, "cad", "uncertainty_nm", "axes"})
        or plan["schema"] != PLAN
    ):
        raise ValueError("Invalid dimensional plan schema or fields.")
    if (
        not all(
            _text(plan[k]) for k in ("profile", "part_id", "side", "hardware_revision")
        )
        or plan["source"] not in ("hardware", "synthetic")
        or any(
            plan[k] is not None and not _text(plan[k])
            for k in ("fixture_id", "fixture_revision", "instrument_id")
        )
    ):
        raise ValueError(
            "Specify the part, side, revision and applicable station identity."
        )
    cad = plan["cad"]
    if (
        not _keys(cad, {"ref", "sha256", "unit", "axis_scale"})
        or not _portable_ref(cad["ref"])
        or not _sha(cad["sha256"])
        or cad["unit"] not in (None, "mm", "in")
    ):
        raise ValueError("Specify the exact input STL, digest and declared unit.")
    scale = cad["axis_scale"]
    if scale is not None and (
        not _keys(scale, AXES) or any(_decimal(scale[a]) <= 0 for a in AXES)
    ):
        raise ValueError(
            "Supply positive print scale factors for all three source axes or null."
        )
    uncertainty = plan["uncertainty_nm"]
    if uncertainty is not None and not _integer(uncertainty, 0, MAX_NM):
        raise ValueError(
            "Instrument uncertainty must be a nonnegative integer in nm or null."
        )
    axes = plan["axes"]
    if not isinstance(axes, list) or not 1 <= len(axes) <= 3:
        raise ValueError("Select 1–3 external bounding-box axes.")
    seen = set()
    for rule in axes:
        fields = {"axis", "lower_nm", "upper_nm", "min_setups", "basis"}
        if not (
            _keys(rule, fields) or _keys(rule, fields | {"measurement_instruction"})
        ):
            raise ValueError("Invalid axis rule schema.")
        a = rule["axis"]
        if (
            a not in AXES
            or a in seen
            or not _integer(rule["min_setups"], 2, 128)
            or not _text(rule["basis"], 2048)
            or "measurement_instruction" in rule
            and not _text(rule["measurement_instruction"], 2048)
        ):
            raise ValueError(
                "Each axis needs a unique name, its basis and at least two independent setups."
            )
        seen.add(a)
        lo, hi = rule["lower_nm"], rule["upper_nm"]
        if (
            any(v is not None and not _integer(v, 0, MAX_NM) for v in (lo, hi))
            or lo is not None
            and hi is not None
            and lo > hi
        ):
            raise ValueError(
                "Approved inclusive limits are absolute spans in nm or null."
            )
    return deepcopy(plan)


def plan_digest(plan):
    return _digest(validate_plan(plan))


def template(plan):
    plan = validate_plan(plan)
    return {
        "schema": CAPTURE,
        **{k: plan[k] for k in IDENTITY},
        "plan_sha256": _digest(plan),
        **dict.fromkeys(SAMPLE),
        "readings": [],
    }


def _cad(plan, mesh):
    cad = plan["cad"]
    if (
        not isinstance(mesh, dict)
        or mesh.get("schema") != "simtrail.quality-mesh/1"
        or mesh.get("sha256") != cad["sha256"]
        or not _keys(mesh.get("bounds"), {"min", "max"})
    ):
        return None, "unverified_cad"
    low, high = mesh["bounds"]["min"], mesh["bounds"]["max"]
    if not all(isinstance(v, list) and len(v) == 3 for v in (low, high)):
        return None, "invalid_cad_bounds"
    spans = {}
    for axis, lo, hi in zip(AXES, low, high):
        # STL bounds are exact finite binary32 coordinates, decoded to Python floats.
        if (
            not all(
                type(v) in (float, int) and abs(v) <= 3.403e38 and math.isfinite(v)
                for v in (lo, hi)
            )
            or hi < lo
        ):
            return None, "invalid_cad_bounds"
        spans[axis] = Fraction(hi) - Fraction(lo)
    return spans, None


def _capture(plan, capture):
    if capture is None:
        return [], ["missing_capture"]
    if (
        not _keys(capture, {"schema", *IDENTITY, *SAMPLE, "plan_sha256", "readings"})
        or capture["schema"] != CAPTURE
        or capture["plan_sha256"] != _digest(plan)
        or any(capture[k] != plan[k] for k in IDENTITY)
    ):
        return [], ["capture_identity_mismatch"]
    errors = []
    if not all(_text(capture[k], 256) for k in SAMPLE) or not _aware_time(
        capture["recorded_at"]
    ):
        errors.append("missing_piece_or_run_identity")
    rows = capture["readings"]
    if not isinstance(rows, list) or len(rows) > 10000:
        return [], [*errors, "invalid_reading_list"]
    axes = {a["axis"] for a in plan["axes"]}
    seen = set()
    valid = []
    for row in rows:
        if (
            not _keys(row, {"axis", "setup_id", "reading_id", "value", "unit"})
            or row["axis"] not in AXES
            or row["axis"] not in axes
            or not all(_text(row[k]) for k in ("setup_id", "reading_id"))
        ):
            errors.append("invalid_or_unregistered_reading")
            continue
        rid = row["reading_id"].casefold()
        if rid in seen:
            errors.append("duplicate_reading_id")
        seen.add(rid)
        try:
            nm = to_nm(row["value"], row["unit"])
        except ValueError:
            nm = None
        valid.append({**row, "value_nm": nm})
    return valid, list(dict.fromkeys(errors))


def _side(lower, upper, rule):
    if lower is None or rule["lower_nm"] is None or rule["upper_nm"] is None:
        return "unknown"
    if upper < rule["lower_nm"]:
        return "below"
    if lower > rule["upper_nm"]:
        return "above"
    if rule["lower_nm"] <= lower and upper <= rule["upper_nm"]:
        return "within"
    return "overlap"


def evaluate(
    plan,
    capture,
    *,
    mesh_report=None,
    calibration_verified=False,
    verified_setups=(),
    print_verified=False,
    tolerance_verified=False,
):
    """Apply frozen rules to original readings after a trusted caller verifies their attachments."""
    plan = validate_plan(plan)
    spans, cad_error = _cad(plan, mesh_report)
    rows, common = _capture(plan, capture)
    if not isinstance(verified_setups, (set, frozenset, list, tuple)) or not all(
        _text(s) for s in verified_setups
    ):
        raise ValueError(
            "Verified setups must be explicit, independently corroborated setup IDs."
        )
    verified = set(verified_setups)
    cad = plan["cad"]
    if cad_error:
        common.append(cad_error)
    if cad["unit"] is None:
        common.append("unknown_cad_unit")
    if cad["axis_scale"] is None:
        common.append("unknown_print_scale")
    if print_verified is not True:
        common.append("unverified_print_job")
    if plan["fixture_id"] is None or plan["fixture_revision"] is None:
        common.append("unknown_fixture")
    if plan["instrument_id"] is None:
        common.append("unknown_instrument")
    uncertainty = plan["uncertainty_nm"]
    if uncertainty is None:
        common.append("unknown_uncertainty")
    if calibration_verified is not True:
        common.append("unverified_calibration")
    if tolerance_verified is not True:
        common.append("unverified_tolerance")
    axes = []
    for rule in plan["axes"]:
        axis = rule["axis"]
        exact_design = (
            spans[axis] * UNITS[cad["unit"]]
            if spans is not None and cad["unit"]
            else None
        )
        design = round(exact_design) if exact_design is not None else None
        declared_print = (
            round(exact_design * _decimal(cad["axis_scale"][axis]))
            if exact_design is not None and cad["axis_scale"]
            else None
        )
        nominal = declared_print if print_verified is True else None
        issues = list(common)
        if rule["lower_nm"] is None or rule["upper_nm"] is None:
            issues.append("unknown_tolerance")
        read = []
        setups = set()
        values = []
        positions = set()
        for row in rows:
            if row["axis"] != axis:
                continue
            nm = row["value_nm"]
            if nm is None:
                issues.append("invalid_numeric_reading")
            else:
                values.append(nm)
                if row["setup_id"] in verified:
                    setups.add(row["setup_id"].casefold())
            if row["setup_id"] not in verified:
                issues.append("unverified_setup")
            lower = (
                max(0, nm - uncertainty)
                if nm is not None and uncertainty is not None
                else None
            )
            upper = nm + uncertainty if lower is not None else None
            side = _side(lower, upper, rule)
            positions.add(side)
            status = {"below": "FAIL", "above": "FAIL", "within": "PASS"}.get(
                side, "INCONCLUSIVE"
            )
            if (
                calibration_verified is not True
                or tolerance_verified is not True
                or row["setup_id"] not in verified
                or print_verified is not True
                or common
                or nm is None
            ):
                status = "INCONCLUSIVE"
            read.append(
                {
                    **row,
                    "deviation_nm": nm - nominal
                    if nm is not None and nominal is not None
                    else None,
                    "lower_nm": lower,
                    "upper_nm": upper,
                    "interval_position": side,
                    "status": status,
                }
            )
        if not read:
            issues.append("missing_readings")
        if len(setups) < rule["min_setups"]:
            issues.append("insufficient_independent_setups")
        decisive = positions & {"above", "below", "within"}
        if len(decisive) > 1:
            issues.append("inconsistent_repeats")
        if "overlap" in positions:
            issues.append("uncertainty_overlaps_limit")
        issues = list(dict.fromkeys(issues))
        status = (
            "INCONCLUSIVE" if issues else "PASS" if positions == {"within"} else "FAIL"
        )
        axes.append(
            {
                **rule,
                "status": status,
                "reason": issues[0]
                if issues
                else "within_limits"
                if status == "PASS"
                else "outside_limits",
                "issues": issues,
                "design_span_nm": design,
                "declared_print_span_nm": declared_print,
                "nominal_nm": nominal,
                "setup_count": len(setups),
                "readings": read,
                "spread_nm": max(values) - min(values) if values else None,
            }
        )
    outcomes = {a["status"] for a in axes}
    status = (
        "FAIL"
        if "FAIL" in outcomes
        else "INCONCLUSIVE"
        if "INCONCLUSIVE" in outcomes
        else "PASS"
    )
    sample = capture if isinstance(capture, dict) else {}
    return {
        "schema": REPORT,
        **{k: plan[k] for k in IDENTITY},
        **{k: sample[k] if _text(sample.get(k), 256) else None for k in SAMPLE},
        "plan_sha256": _digest(plan),
        "policy_sha256": _digest(plan),
        "cad_sha256": cad["sha256"],
        "cad_source_ref": cad["ref"],
        "cad_verified": cad_error is None,
        "print_verified": print_verified is True,
        "calibration_verified": calibration_verified is True,
        "tolerance_verified": tolerance_verified is True,
        "cad_unit": cad["unit"],
        "axis_scale": cad["axis_scale"],
        "uncertainty_nm": uncertainty,
        "axes": axes,
        "status": status,
        "physical_status": status if plan["source"] == "hardware" else "INCONCLUSIVE",
        "disposition": "criterion_only",
    }
