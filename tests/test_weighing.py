import math
from decimal import Decimal
from fractions import Fraction
from itertools import product

import pytest

from simtrail import weighing as w


def fixture(source="hardware"):
    ids = ["sw", "se", "ne", "nw"]
    coords = [(-100, -100), (100, -100), (100, 100), (-100, 100)]
    reg = {
        "schema": w.REGISTRATION,
        "source": source,
        "profile": "fixture",
        "model": "test-assembly",
        "configuration": "loaded",
        "hardware_revision": "rev",
        "firmware": "fw",
        "fixture_id": "deck",
        "fixture_revision": "grid",
        "frame_id": "survey-frame",
        "unit_id": "unit",
        "run_id": "run",
        "supports": [
            {
                "id": key,
                "x_um": x,
                "y_um": y,
                "xy_error_um": 0,
                "net_error_mg": 0,
                "zero_limit_mg": 2,
            }
            for key, (x, y) in zip(ids, coords)
        ],
        "criteria": {
            "mass_mg": {"use": "required", "lower": 80, "upper": 80},
            "cop_x_um": {"use": "required", "lower": 50, "upper": 50},
            "margin_um": {"use": "required", "lower": 10, "upper": None},
        },
    }
    capture = w.template(reg)
    for row, f in zip(capture["readings"], (10, 30, 30, 10)):
        row.update(tare_mg=15, loaded_mg=15 + f, zero_after_mg=17)
    capture["footprint"] = {
        "kind": "measured",
        "frame_id": "survey-frame",
        "vertex_error_um": 0,
        "vertices_um": [[-60, -40], [60, -40], [60, 40], [-60, 40]],
    }
    kwargs = {
        "expected_registration_sha256": w.plan_digest(reg),
        "verified_conditions": w.CONDITIONS,
        "calibrated_supports": ids,
        "coordinates_verified": True,
        "footprint_verified": True,
        "approved_criteria": list(reg["criteria"]),
    }
    return reg, capture, kwargs


def repin(reg, capture, args):
    args["expected_registration_sha256"] = w.plan_digest(reg)
    capture["plan_sha256"] = args["expected_registration_sha256"]


def test_tare_applied_per_channel_and_margin_from_actual_contact_polygon():
    reg, capture, opts = fixture()
    r = w.evaluate(reg, capture, **opts)
    assert (
        r["status"] == r["physical_status"] == "PASS"
        and r["disposition"] == "static_criterion_only"
    )
    assert r["mass"] == {"value_mg": 80, "interval_mg": [80, 80]}
    assert (r["projection"]["x_exact_um"], r["projection"]["y_exact_um"]) == ("50", "0")
    assert r["projection"]["x_interval_um"] == [50, 50]
    assert r["footprint"]["margin_um"] == 10 and r["footprint"][
        "margin_interval_um"
    ] == [10, 10]
    assert r["footprint"]["closest_point_exact_um"] == ["60", "0"]
    assert all(c["zero_drift_mg"] == 2 for c in r["supports"])
    assert not r["height_observable"] and not r["motion_evaluated"]
    # The same weighing result cannot yield the same margin for another contact domain.
    capture["footprint"]["vertices_um"] = [[0, -30], [40, -30], [40, -10], [0, -10]]
    r = w.evaluate(reg, capture, **opts)
    assert r["footprint"]["margin_um"] == pytest.approx(-math.sqrt(200))
    assert (
        r["footprint"]["margin_interval_um"] == [-15, -14]
        and r["criteria"]["margin_um"]["status"] == "FAIL"
    )
    capture["footprint"]["vertices_um"].reverse()
    assert w.evaluate(reg, capture, **opts)["footprint"]["margin_interval_um"] == [
        -15,
        -14,
    ]


@pytest.mark.parametrize("shift", [0, 12345678])
def test_weight_and_coordinate_bounds_against_all_force_endpoint_combinations(shift):
    reg, cap, opts = fixture()
    for idx, s in enumerate(reg["supports"]):
        s.update(
            net_error_mg=idx + 1,
            xy_error_um=idx,
            x_um=s["x_um"] + shift,
            y_um=s["y_um"] - shift,
        )
    repin(reg, cap, opts)
    report = w.evaluate(reg, cap, **opts)
    assert report["mass"]["interval_mg"] == [70, 90]
    for axis in ("x_um", "y_um"):
        lows, highs = [], []
        for signs in product((-1, 1), repeat=4):
            weights = [
                s["net_mg"] + sign * s["net_error_mg"]
                for s, sign in zip(report["supports"], signs)
            ]
            for acc, direction in ((lows, -1), (highs, 1)):
                acc.append(
                    Fraction(
                        sum(
                            f * (s[axis] + direction * s["xy_error_um"])
                            for f, s in zip(weights, report["supports"])
                        ),
                        sum(weights),
                    )
                )
        bounds = report["projection"][axis[0] + "_interval_um"]
        assert bounds == [math.floor(min(lows)), math.ceil(max(highs))]
    assert report["criteria"]["mass_mg"]["status"] == "INCONCLUSIVE"


def test_footprint_position_error_and_projection_uncertainty_expand_margin():
    reg, cap, opts = fixture()
    for s in reg["supports"]:
        s["xy_error_um"] = 2
    cap["footprint"]["vertex_error_um"] = 3
    repin(reg, cap, opts)
    report = w.evaluate(reg, cap, **opts)
    # The output point may move by sqrt(2^2+2^2) um; each foot point by a further 3 um.
    assert report["projection"]["x_interval_um"] == [48, 52]
    assert report["footprint"]["margin_interval_um"] == [4, 16]
    assert report["criteria"]["margin_um"]["status"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "missing",
    [
        "negative",
        "zero",
        "zero_recheck",
        "lost_support",
        "duplicate",
        "external",
        "level",
        "rigid",
        "no_calibration",
        "unknown_error",
        "sign_uncertain",
        "unknown_limit",
        "not_approved",
        "identity",
    ],
)
def test_unqualified_measurements_do_not_pass(missing):
    reg, cap, opts = fixture()
    row = cap["readings"][0]
    if missing == "negative":
        row["loaded_mg"] = 0
    elif missing == "zero":
        for obs in cap["readings"]:
            obs["loaded_mg"] = obs["tare_mg"]
    elif missing == "zero_recheck":
        row["zero_after_mg"] = 18
    elif missing == "lost_support":
        cap["readings"].pop()
    elif missing == "duplicate":
        cap["readings"].append(dict(row))
    elif missing in ("external", "level", "rigid"):
        name = {
            "external": "no_external_load",
            "level": "level",
            "rigid": "rigid_platform",
        }[missing]
        opts["verified_conditions"] = [k for k in w.CONDITIONS if k != name]
    elif missing == "no_calibration":
        opts["calibrated_supports"] = opts["calibrated_supports"][1:]
    elif missing == "unknown_error":
        reg["supports"][0]["net_error_mg"] = None
    elif missing == "sign_uncertain":
        reg["supports"][0]["net_error_mg"] = 11
    elif missing == "unknown_limit":
        reg["criteria"]["mass_mg"].update(lower=None, upper=None)
    elif missing == "not_approved":
        opts["approved_criteria"] = ["margin_um", "cop_x_um"]
    else:
        cap["unit_id"] = "foreign"
    repin(reg, cap, opts)
    report = w.evaluate(reg, cap, **opts)
    assert report["status"] == "INCONCLUSIVE" and report["inconclusive_criteria"]
    if missing == "lost_support":
        assert report["mass"]["value_mg"] is None
    if missing == "zero_recheck":
        assert (
            report["supports"][0]["zero_drift_mg"] == 3
            and report["mass"]["value_mg"] == 80
        )


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "cad",
        "other_frame",
        "uncertified",
        "unknown_error",
        "concave",
        "bow_tie",
        "duplicate",
        "uncertain_polygon",
    ],
)
def test_mass_survives_unusable_footprint_but_margin_remains_unconfirmed(issue):
    reg, cap, opts = fixture()
    foot = cap["footprint"]
    if issue == "missing":
        cap["footprint"] = None
    elif issue == "cad":
        foot["kind"] = "cad-reference"
    elif issue == "other_frame":
        foot["frame_id"] = "unrelated"
    elif issue == "uncertified":
        opts["footprint_verified"] = False
    elif issue == "unknown_error":
        foot["vertex_error_um"] = None
    elif issue == "uncertain_polygon":
        foot["vertex_error_um"] = 1000
    elif issue == "concave":
        foot["vertices_um"] = [[0, 0], [8, 0], [2, 1], [8, 8], [0, 8]]
    elif issue == "bow_tie":
        foot["vertices_um"] = [[0, 0], [8, 8], [0, 8], [8, 0]]
    else:
        foot["vertices_um"].insert(2, foot["vertices_um"][0])
    report = w.evaluate(reg, cap, **opts)
    assert report["criteria"]["mass_mg"]["status"] == "PASS"
    assert (
        report["criteria"]["margin_um"]["status"] == "INCONCLUSIVE"
        and report["status"] == "INCONCLUSIVE"
    )
    if issue == "cad":
        assert (
            report["footprint"]["margin_um"] == 10
            and not report["footprint"]["verified"]
        )
    if issue == "other_frame":
        assert report["footprint"]["margin_um"] is None


def test_unknown_support_metrology_preserves_nominal_but_not_projection_or_margin():
    reg, cap, opts = fixture()
    reg["supports"][0]["xy_error_um"] = None
    repin(reg, cap, opts)
    r = w.evaluate(reg, cap, **opts)
    assert (
        r["mass"]["interval_mg"] == [80, 80] and r["projection"]["x_exact_um"] == "50"
    )
    assert (
        r["projection"]["x_interval_um"] is None
        and r["footprint"]["margin_interval_um"] is None
    )


def test_synthetic_bounds_do_not_certify_a_physical_unit_and_policy_is_frozen():
    reg, cap, opts = fixture("synthetic")
    report = w.evaluate(reg, cap, **opts)
    assert report["status"] == "PASS" and report["physical_status"] == "INCONCLUSIVE"
    assert w.policy_digest(reg) == w.policy_digest(
        reg | {"run_id": "new", "unit_id": "other"}
    )
    assert w.policy_digest(reg) != w.policy_digest(reg | {"frame_id": "moved"})
    with pytest.raises(ValueError):
        w.evaluate(reg | {"frame_id": "moved"}, cap, **opts)
    for invalid in (
        reg["supports"][:2],
        [s | {"y_um": 0} for s in reg["supports"]],
        reg["supports"] * 2,
    ):
        with pytest.raises(ValueError):
            w.validate_registration(reg | {"supports": invalid})


def test_fixture_draft_and_zero_data_are_never_zero_mass_observations():
    reg, _, _ = fixture()
    reg = reg | {"supports": [], "unit_id": None, "run_id": None, "fixture_id": None}
    report = w.evaluate(reg, None, expected_registration_sha256=w.plan_digest(reg))
    assert report["status"] == "INCONCLUSIVE" and report["mass"]["value_mg"] is None
    assert (
        "support_layout_unregistered" in report["issues"]
        and report["projection"]["x_um"] is None
    )
    assert w.template(reg)["readings"] == []


def test_exact_resultant_for_external_moment_adapter():
    assert w.project_vertical_resultant(Decimal("12.5"), Fraction(-1, 3), 0) == (
        Fraction(-2, 75),
        Fraction(0),
    )
    for total in (-1, 0, True, Decimal("NaN"), 2.5):
        with pytest.raises(ValueError):
            w.project_vertical_resultant(total, 1, 2)


def test_contact_polygon_can_include_collinear_samples_and_an_explicit_closing_vertex():
    reg, cap, opts = fixture()
    points = cap["footprint"]["vertices_um"]
    points.insert(1, [0, -40])
    points.append(points[0])
    report = w.evaluate(reg, cap, **opts)
    assert (
        report["footprint"]["margin_interval_um"] == [10, 10]
        and report["status"] == "PASS"
    )
    assert report["footprint"]["vertices_um"] == points


def test_unknown_zero_reading_and_possible_zero_denominator_preserve_nominal_mass():
    reg, cap, opts = fixture()
    cap["readings"][0]["zero_after_mg"] = None
    assert w.evaluate(reg, cap, **opts)["mass"] == {"value_mg": 80, "interval_mg": None}
    cap["readings"][0]["zero_after_mg"] = 15
    for s in reg["supports"]:
        s["net_error_mg"] = 20
    repin(reg, cap, opts)
    report = w.evaluate(reg, cap, **opts)
    assert (
        report["status"] == "INCONCLUSIVE"
        and "positive_total_unconfirmed" in report["issues"]
    )
    assert (
        report["projection"]["x_interval_um"] is None
        and report["mass"]["value_mg"] == 80
    )
