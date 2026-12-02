import copy
import hashlib
import json

import pytest

from simtrail.quality import evaluate, plan_digest, template, validate_plan


def numeric():
    return {
        "kind": "numeric",
        "id": "response",
        "label": "First response",
        "basis": "Example bench specification A",
        "source": "synthetic",
        "stat": "p95",
        "min_samples": 20,
        "unit": "ms",
        "upper": {"value": 20.0, "inclusive": True},
    }


def example(rules):
    return {
        "schema": "simtrail.quality-plan/1",
        "profile": "test-module",
        "hardware_revision": "A",
        "fixture_id": "fixture",
        "fixture_revision": "2",
        "stage": "bench",
        "checks": rules,
    }


def run(tmp, plan, values):
    captured = template(plan)
    captured.update(
        unit_id="test-unit",
        run_id="run-1",
        firmware="example",
        recorded_at="2026-01-01T00:00:00Z",
    )
    doc = json.dumps(values).encode()
    (tmp / "source.json").write_bytes(doc)
    ref = {"sha256": hashlib.sha256(doc).hexdigest(), "ref": "source.json"}
    for key, data in values.items():
        captured["observations"][key].update(run_id="run-1", values=data, evidence=ref)
    return captured


def test_percentile_nearest_rank_compares_the_actual_statistic(tmp_path):
    rule = numeric() | {"evidence_pointer": "/response"}
    plan = example([rule])
    values = [900, 20] + [10] * 18
    capture = run(tmp_path, plan, {"response": values})
    report = evaluate(plan, capture, evidence_root=tmp_path)
    assert report["status"] == "PASS"
    assert report["disposition"] == "shadow_only"
    row = report["checks"][0]
    assert row["measured"] == {"stat": "p95", "value": 20, "samples": 20, "unit": "ms"}
    assert row["value_provenance"] == "matched_attachment_json"
    assert report["recipe_sha256"] == plan_digest(plan)


@pytest.mark.parametrize(
    ("stat", "expected"),
    [("min", 1), ("max", 20), ("mean", 10.5), ("p90", 18), ("p95", 19)],
)
def test_stats(tmp_path, stat, expected):
    plan = example([numeric() | {"stat": stat}])
    capture = run(tmp_path, plan, {"response": list(range(1, 21))})
    row = evaluate(plan, capture, evidence_root=tmp_path)["checks"][0]
    assert row["measured"]["value"] == expected
    assert row["value_provenance"] == "operator_reported"


@pytest.mark.parametrize(
    ("value", "expected"), [(0, "FAIL"), (1, "PASS"), (2, "PASS"), (3, "FAIL")]
)
def test_all_and_open_endpoints(tmp_path, value, expected):
    rule = numeric() | {
        "stat": "all",
        "min_samples": 1,
        "lower": {"value": 0, "inclusive": False},
        "upper": {"value": 2, "inclusive": True},
    }
    plan = example([rule])
    capture = run(tmp_path, plan, {"response": [1, value]})
    assert evaluate(plan, capture, evidence_root=tmp_path)["status"] == expected


@pytest.mark.parametrize(
    "change",
    [
        {"source": "hardware"},
        {"run_id": "another-run"},
        {"unit": "seconds"},
        {"values": []},
        {"values": [True] * 20},
        {"values": [1] * 19},
        {"evidence": {"sha256": "0" * 64, "ref": "source.json"}},
        {"reason": "not_applicable"},
    ],
)
def test_unqualified_observations_remain_inconclusive(tmp_path, change):
    plan = example([numeric()])
    capture = run(tmp_path, plan, {"response": [1] * 20})
    capture["observations"]["response"].update(change)
    result = evaluate(plan, capture, evidence_root=tmp_path)
    assert result["status"] == "INCONCLUSIVE"


def test_pointer_and_digest_are_separate_requirements(tmp_path):
    plan = example([numeric() | {"evidence_pointer": "/response"}])
    capture = run(tmp_path, plan, {"response": [9] * 20})
    capture["observations"]["response"]["values"] = [12] * 20
    assert evaluate(plan, capture, evidence_root=tmp_path)["status"] == "INCONCLUSIVE"
    capture["observations"]["response"]["values"] = [9] * 20
    assert evaluate(plan, capture)["status"] == "INCONCLUSIVE"


def test_identity_and_criterion_revision_are_bound(tmp_path):
    plan = example([numeric()])
    capture = run(tmp_path, plan, {"response": [20] * 20})
    for key in (
        "profile",
        "hardware_revision",
        "fixture_id",
        "fixture_revision",
        "stage",
        "plan_sha256",
        "source",
        "recorded_at",
    ):
        assert (
            evaluate(plan, capture | {key: "wrong"}, evidence_root=tmp_path)["status"]
            == "INCONCLUSIVE"
        )
    revised = copy.deepcopy(plan)
    revised["checks"][0]["upper"]["value"] = 40
    assert (
        evaluate(revised, capture, evidence_root=tmp_path)["status"] == "INCONCLUSIVE"
    )


def test_complete_scope_and_observed_failure_take_precedence(tmp_path):
    manual = {
        "id": "manual",
        "kind": "boolean",
        "source": "synthetic",
        "label": "Indicator lit",
        "basis": "Inspect event record",
        "expected": False,
    }
    plan = example(
        [
            numeric(),
            manual,
            {
                "id": "pending",
                "kind": "unresolved",
                "source": "synthetic",
                "label": "Operating time",
                "basis": "Limit pending approval",
            },
        ]
    )
    capture = run(tmp_path, plan, {"manual": [False]})
    report = evaluate(plan, capture, evidence_root=tmp_path)
    assert report["counts"] == {"PASS": 1, "FAIL": 0, "INCONCLUSIVE": 2}
    # A real failing boolean is visible even alongside unmeasured/pending rows.
    capture = run(tmp_path, plan, {"manual": [True]})
    report = evaluate(plan, capture, evidence_root=tmp_path)
    assert report["status"] == "FAIL" and report["counts"]["INCONCLUSIVE"] == 2
    capture["observations"]["manual"]["values"] = [0]
    assert evaluate(plan, capture, evidence_root=tmp_path)["status"] == "INCONCLUSIVE"


def test_undeclared_evidence_override_cannot_pass(tmp_path):
    plan = example([numeric()])
    capture = run(tmp_path, plan, {"response": [1] * 20})
    capture["observations"]["response"]["evidence"]["waived"] = True
    assert evaluate(plan, capture, evidence_root=tmp_path)["status"] == "INCONCLUSIVE"


def test_template_and_unknown_rows_cannot_turn_green(tmp_path):
    plan = example([numeric()])
    assert evaluate(plan, template(plan))["status"] == "INCONCLUSIVE"
    capture = run(tmp_path, plan, {"response": [1] * 20})
    capture["observations"]["foreign"] = {}
    assert evaluate(plan, capture, evidence_root=tmp_path)["status"] == "INCONCLUSIVE"
    del capture["observations"]["response"]
    assert evaluate(plan, capture, evidence_root=tmp_path)["counts"]["PASS"] == 0


@pytest.mark.parametrize(
    "rules",
    [
        [],
        [numeric(), numeric()],
        [numeric(), numeric() | {"id": "Response"}],
        [numeric(), numeric() | {"id": "second", "source": "hardware"}],
        [numeric() | {"kind": "shell"}],
        [numeric() | {"optional": True}],
        [numeric() | {"min_samples": True}],
        [numeric() | {"stat": "minimum?"}],
        [numeric() | {"upper": {"inclusive": False, "value": float("nan")}}],
        [numeric() | {"lower": {"inclusive": False, "value": 20}}],
        [numeric() | {"evidence_pointer": "not-a-pointer"}],
        [numeric() | {"id": "capture.validation"}],
        [numeric() | {"evidence_schema": "simtrail.timing-summary/1"}],
        [
            numeric()
            | {
                "evidence_schema": "simtrail.timing-summary/1",
                "evidence_pointer": "/values/0",
            }
        ],
        [
            numeric()
            | {
                "evidence_schema": "simtrail.timing-summary/1",
                "evidence_pointer": "/values",
                "unit": "s",
            }
        ],
        [
            numeric()
            | {"evidence_schema": "unrecognized", "evidence_pointer": "/values"}
        ],
    ],
)
def test_invalid_schema_rejects_whole_plan(rules):
    with pytest.raises(ValueError):
        validate_plan(example(rules))


def test_blank_capture_lists_all_required_checks_without_measuring(tmp_path):
    pending = {
        k: v
        for k, v in numeric().items()
        if k in {"id", "kind", "basis", "label", "source"}
    }
    pending.update(id="calibration", kind="unresolved")
    selected = example([numeric(), pending])
    result = evaluate(selected, template(selected), evidence_root=tmp_path)
    rows = result["checks"]
    assert [row["id"] for row in rows] == [
        "capture.validation",
        "response",
        "calibration",
    ]
    assert all(
        row["status"] == "INCONCLUSIVE" and row["measured"] is None for row in rows
    )


def test_typed_deadline_requires_explicit_pinned_window():
    rule = {
        "id": "response",
        "label": "Responded within window",
        "basis": "Synthetic acquisition protocol",
        "source": "synthetic",
        "kind": "boolean",
        "expected": True,
        "evidence_schema": "simtrail.timing-summary/1",
        "evidence_pointer": "/responded_by_deadline",
    }
    for window in ({}, {"observation_ms": True}, {"observation_ms": 0}):
        with pytest.raises(ValueError):
            validate_plan(example([rule | window]))
    assert (
        validate_plan(example([rule | {"observation_ms": 1}]))["checks"][0][
            "observation_ms"
        ]
        == 1
    )
