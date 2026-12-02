import struct

import pytest

from simtrail import dimensional as dim
from simtrail.quality_mesh import audit


def setup(tmp_path, *, source="hardware"):
    # Small made-up asymmetric triangle whose X extent is exactly 1 source unit.
    path = tmp_path / "part.stl"
    points = (-0.25, 2, 0, 0.75, 2, 0, 0.25, 4, 3)
    path.write_bytes(
        b"sample".ljust(80, b" ") + struct.pack("<I12fH", 1, 0, 0, 1, *points, 0)
    )
    mesh = audit(path)
    rule = {
        "axis": "x",
        "lower_nm": 999_990,
        "upper_nm": 1_000_010,
        "min_setups": 2,
        "basis": "Test bounds, inclusive.",
    }
    plan = {
        "schema": dim.PLAN,
        "profile": "station",
        "part_id": "bracket",
        "side": "left",
        "hardware_revision": "a",
        "fixture_id": "support",
        "fixture_revision": "rev",
        "source": source,
        "cad": {
            "ref": path.name,
            "sha256": mesh["sha256"],
            "unit": "mm",
            "axis_scale": dict.fromkeys("xyz", "1"),
        },
        "instrument_id": "instrument",
        "uncertainty_nm": 2,
        "axes": [rule],
    }
    capture = dim.template(plan) | {
        "unit_id": "assembly",
        "piece_id": "piece",
        "lot_id": "lot",
        "recorded_at": "2026-01-01T00:00:00Z",
        "run_id": "run",
    }
    capture["readings"] = [
        {"axis": "x", "setup_id": seat, "reading_id": str(i), "value": v, "unit": "mm"}
        for i, (seat, v) in enumerate([("one", "0.999992"), ("two", "1.000008")])
    ]
    flags = {
        "mesh_report": mesh,
        "print_verified": True,
        "calibration_verified": True,
        "verified_setups": ["one", "two"],
        "tolerance_verified": True,
    }
    return plan, capture, flags


def test_inclusive_exact_bounds_and_original_trace(tmp_path):
    plan, capture, flags = setup(tmp_path)
    report = dim.evaluate(plan, capture, **flags)
    assert (
        report["status"] == report["physical_status"] == "PASS"
        and report["piece_id"] == "piece"
    )
    axis = report["axes"][0]
    assert (
        axis["nominal_nm"] == axis["design_span_nm"] == 1_000_000
        and axis["setup_count"] == 2
    )
    assert (
        axis["spread_nm"] == 16 and axis["readings"][0]["lower_nm"] == axis["lower_nm"]
    )
    assert axis["readings"][1]["upper_nm"] == axis["upper_nm"]
    assert [r["deviation_nm"] for r in axis["readings"]] == [-8, 8]
    assert report["cad_sha256"] == flags["mesh_report"]["sha256"]


@pytest.mark.parametrize(
    ("values", "status", "reason"),
    [
        (("1.00002", "1.00003"), "FAIL", "outside_limits"),
        (("0.99990", "0.99995"), "FAIL", "outside_limits"),
        (("0.99990", "1.00003"), "INCONCLUSIVE", "inconsistent_repeats"),
        (("1.00000", "1.00003"), "INCONCLUSIVE", "inconsistent_repeats"),
        (("1.00001", "1.00003"), "INCONCLUSIVE", "uncertainty_overlaps_limit"),
        (("1.0000001", "1"), "INCONCLUSIVE", "invalid_numeric_reading"),
    ],
)
def test_read_intervals_and_repeats_do_not_average_away_dispersion(
    tmp_path, values, status, reason
):
    plan, capture, flags = setup(tmp_path)
    for row, v in zip(capture["readings"], values):
        row["value"] = v
    axis = dim.evaluate(plan, capture, **flags)["axes"][0]
    assert axis["status"] == status and reason in (axis["issues"] or [axis["reason"]])
    assert len(axis["readings"]) == 2


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        ("1", "in", 25_400_000),
        ("0.000005", "in", 127),
        ("0.000001", "mm", 1),
        ("0", "mm", 0),
    ],
)
def test_unit_conversion(value, unit, expected):
    assert dim.to_nm(value, unit) == expected


@pytest.mark.parametrize(
    ("value", "unit"),
    [("1.0000001", "mm"), (1.0, "mm"), ("1e0", "mm"), ("NaN", "in"), ("1", "cm")],
)
def test_never_rounds_raw_measurements(value, unit):
    with pytest.raises(ValueError):
        dim.to_nm(value, unit)


def test_stl_reference_and_actual_print_are_distinct(tmp_path):
    plan, _, flags = setup(tmp_path)
    plan["cad"].update(unit="in", axis_scale={"x": "0.5", "y": "1", "z": "1"})
    report = dim.evaluate(plan, None, **(flags | {"print_verified": False}))
    axis = report["axes"][0]
    assert (
        axis["design_span_nm"] == 25_400_000
        and axis["declared_print_span_nm"] == 12_700_000
    )
    assert axis["nominal_nm"] is None and "missing_capture" in axis["issues"]
    assert dim.evaluate(plan, None, **flags)["axes"][0]["nominal_nm"] == 12_700_000
    plan["cad"]["axis_scale"] = None
    axis = dim.evaluate(plan, None, **flags)["axes"][0]
    assert axis["design_span_nm"] == 25_400_000 and axis["nominal_nm"] is None
    plan["cad"]["unit"] = None
    assert dim.evaluate(plan, None, **flags)["axes"][0]["design_span_nm"] is None
    plan["cad"]["unit"] = "mm"
    report = dim.evaluate(
        plan,
        None,
        **(flags | {"mesh_report": flags["mesh_report"] | {"sha256": "0" * 64}}),
    )
    assert report["axes"][0]["design_span_nm"] is None and not report["cad_verified"]


@pytest.mark.parametrize(
    ("field", "why"),
    [
        ("calibration_verified", "unverified_calibration"),
        ("tolerance_verified", "unverified_tolerance"),
        ("print_verified", "unverified_print_job"),
    ],
)
def test_unapproved_evidence_preserves_readings(tmp_path, field, why):
    plan, capture, flags = setup(tmp_path)
    axis = dim.evaluate(plan, capture, **(flags | {field: False}))["axes"][0]
    assert why in axis["issues"] and axis["status"] == "INCONCLUSIVE"
    assert all(r["value_nm"] is not None for r in axis["readings"])


def test_approved_and_unapproved_axes_remain_distinct(tmp_path):
    plan, capture, flags = setup(tmp_path, source="synthetic")
    plan["axes"].append(
        {
            "axis": "y",
            "lower_nm": None,
            "upper_nm": None,
            "min_setups": 2,
            "basis": "Await approval.",
        }
    )
    capture["plan_sha256"] = dim.plan_digest(plan)
    report = dim.evaluate(plan, capture, **flags)
    assert [r["status"] for r in report["axes"]] == ["PASS", "INCONCLUSIVE"]
    assert report["physical_status"] == "INCONCLUSIVE"
    plan["axes"].pop()
    capture["plan_sha256"] = dim.plan_digest(plan)
    report = dim.evaluate(plan, capture, **flags)
    assert report["status"] == "PASS" and report["physical_status"] == "INCONCLUSIVE"


def test_repeating_in_one_unverified_or_aliased_setup_never_passes(tmp_path):
    plan, capture, flags = setup(tmp_path)
    for sid in ("one", "ONE", "two"):
        capture["readings"][1]["setup_id"] = sid
        axis = dim.evaluate(
            plan, capture, **(flags | {"verified_setups": ["one", "ONE"]})
        )["axes"][0]
        assert (
            axis["setup_count"] == 1
            and "insufficient_independent_setups" in axis["issues"]
        )
    capture["readings"][1]["reading_id"] = capture["readings"][0]["reading_id"]
    assert (
        "duplicate_reading_id"
        in dim.evaluate(plan, capture, **flags)["axes"][0]["issues"]
    )


def test_missing_tolerance_uncertainty_identity_and_wrong_side(tmp_path):
    plan, capture, flags = setup(tmp_path)
    plan["axes"][0]["upper_nm"] = None
    plan["uncertainty_nm"] = None
    capture["plan_sha256"] = dim.plan_digest(plan)
    axis = dim.evaluate(plan, capture, **flags)["axes"][0]
    assert {"unknown_tolerance", "unknown_uncertainty"} <= set(axis["issues"])
    assert (
        axis["readings"][0]["value_nm"] == 999_992
        and axis["readings"][0]["upper_nm"] is None
    )
    for key in ("piece_id", "recorded_at", "lot_id", "unit_id", "run_id"):
        assert (
            "missing_piece_or_run_identity"
            in dim.evaluate(plan, capture | {key: None}, **flags)["axes"][0]["issues"]
        )
    for key in ("side", "profile", "source", "instrument_id", "plan_sha256"):
        assert (
            dim.evaluate(plan, capture | {key: "wrong"}, **flags)["axes"][0]["reason"]
            == "capture_identity_mismatch"
        )


def test_trusted_geometry_and_gates_fail_closed(tmp_path):
    plan, capture, flags = setup(tmp_path)
    malformed = flags["mesh_report"] | {
        "bounds": {"min": [0, 0, float("inf")], "max": [1, 1, 1]}
    }
    assert (
        dim.evaluate(plan, capture, **(flags | {"mesh_report": malformed}))["status"]
        == "INCONCLUSIVE"
    )
    assert (
        dim.evaluate(plan, capture, mesh_report=flags["mesh_report"])["status"]
        == "INCONCLUSIVE"
    )
    for rule in (
        {"axis": "hole"},
        {"optional": True},
        {"min_setups": True},
        {"upper_nm": 0},
    ):
        with pytest.raises(ValueError):
            dim.validate_plan(plan | {"axes": [plan["axes"][0] | rule]})


def test_long_registered_sample_identifiers_survive_report(tmp_path):
    plan, capture, flags = setup(tmp_path)
    capture["piece_id"] = "piece-" + "x" * 160
    report = dim.evaluate(plan, capture, **flags)
    assert report["status"] == "PASS" and report["piece_id"] == capture["piece_id"]
