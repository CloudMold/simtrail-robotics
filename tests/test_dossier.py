import copy

import pytest

from simtrail import dossier, dossier_evidence


def item(name, source="hardware", **patch):
    return {
        "id": name,
        "label": "Inspection " + name,
        "source": source,
        "stage": "release",
        "scope": "unit",
        "piece_id": None,
        "owner": "Assembly inspector",
        "action": "Check the original file and retest.",
        "pending_reason": None,
        "binding": {
            "station": "bench",
            "profile": "gauge",
            "plan_sha256": "a" * 64,
            "check_id": name,
            "firmware": "@unit",
            "evidence_unit_id": None,
        },
        **patch,
    }


def plan(*items, **patch):
    return {
        "schema": dossier.PLAN,
        "model": "sample",
        "hardware_revision": "r1",
        "configuration": "production",
        "firmware": {"mode": "exact", "value": "fw-1"},
        "unit_id": "u-1",
        "requirements": list(items),
        **patch,
    }


def station(state="PASS", target="1"):
    rid = target * 64
    return {
        "status": state,
        "station_status": state,
        "selected_status": state,
        "reason": "replayed",
        "record_id": rid,
        "chain": [
            {
                "record_id": rid,
                "run_id": "original-run",
                "parent_id": None,
                "status": state,
            }
        ],
    }


def assembly():
    subject = {"piece_id": "p-1", "lot_id": "lot", "part_id": "type-A", "side": "left"}
    return {
        "schema": "simtrail.as-built-report/1",
        "expected_configuration": {
            "model": "sample",
            "hardware_revision": "r1",
            "configuration": "production",
        },
        "source": "hardware",
        "unit_id": "u-1",
        "model": "sample",
        "hardware_revision": "r1",
        "configuration": "production",
        "firmware": "fw-1",
        "configuration_sha256": "b" * 64,
        "run_id": "original-run",
        "status": "PASS",
        "reason": "documented_slots_match",
        "installed_piece_ids": ["p-1"],
        "slots": [{"status": "PASS", "observed": subject}],
    }


def review(monkeypatch, p, rows):
    monkeypatch.setattr(
        dossier_evidence, "review_requirements", lambda frozen, *, stations: rows
    )
    return dossier.evaluate(p, stations={}, expected_plan_sha256=dossier.plan_digest(p))


def test_unresolved_requirements_and_absent_unit_keep_owner_action_and_scope(
    monkeypatch,
):
    p = plan(
        item("lab", binding=None, pending_reason="Test fixture is awaiting approval."),
        item("test"),
        unit_id=None,
        firmware={"mode": "pending", "value": None},
    )
    report = review(monkeypatch, p, {"lab": station(), "test": station()})
    assert report["status"] == report["physical_status"] == "HOLD" and report[
        "blockers"
    ] == ["lab", "test"]
    assert [r["reason"] for r in report["requirements"]] == [
        "method_pending",
        "awaiting_unit",
    ]
    assert (
        report["requirements"][0]["pending_reason"]
        == "Test fixture is awaiting approval."
    )
    assert report["requirements"][0]["owner"] and report["requirements"][0]["action"]


def test_clear_physical_evidence_can_only_advance_to_human_review(monkeypatch):
    p = plan(
        item("install"),
        item("fit", scope="piece", piece_id="p-1"),
        configuration_requirement_id="install",
        configuration_sha256="b" * 64,
    )
    audit = assembly()
    evidence = {
        "install": station() | {"as_built": audit},
        "fit": station(target="2")
        | {"identity": copy.deepcopy(audit["slots"][0]["observed"])},
    }
    report = review(monkeypatch, p, evidence)
    assert report["status"] == report["physical_status"] == "READY_FOR_HUMAN_REVIEW"
    assert report["disposition"] == "human_review_only" and report["blockers"] == []
    assert report["requirements"][1]["chain"][0]["record_id"] == "2" * 64
    # The current assembly can identify the same model while carrying another individual piece.
    for k in ("piece_id", "part_id", "side", "lot_id"):
        stale = copy.deepcopy(evidence)
        stale["fit"]["identity"][k] = "other"
        report = review(monkeypatch, p, stale)
        assert (
            report["physical_status"] == "HOLD"
            and report["requirements"][1]["reason"] == "piece_not_in_verified_assembly"
        )


@pytest.mark.parametrize(
    "field",
    [
        "source",
        "schema",
        "unit_id",
        "model",
        "configuration",
        "configuration_sha256",
        "run_id",
        "firmware",
    ],
)
def test_plain_green_check_cannot_claim_other_as_built_identity(monkeypatch, field):
    p = plan(
        item("install"),
        configuration_requirement_id="install",
        configuration_sha256="b" * 64,
    )
    report = review(
        monkeypatch,
        p,
        {"install": station() | {"as_built": assembly() | {field: "mismatch"}}},
    )
    assert (
        report["status"] == "HOLD"
        and report["requirements"][0]["reason"] == "configuration_unverified"
    )
    assert report["requirements"][0]["selected_status"] == "PASS"
    assert review(monkeypatch, p, {"install": station()})["physical_status"] == "HOLD"


def test_selected_passing_station_can_have_failing_assembly_or_other_gate(monkeypatch):
    p = plan(
        item("install"),
        configuration_requirement_id="install",
        configuration_sha256="b" * 64,
    )
    evidence = {
        "install": station()
        | {"as_built": assembly() | {"status": "FAIL", "reason": "wrong_model_in_slot"}}
    }
    report = review(monkeypatch, p, evidence)
    assert (
        report["physical_status"] == "BLOCKED"
        and report["requirements"][0]["reason"] == "as_built_mismatch"
    )
    assert report["requirements"][0]["station_status"] == "PASS"
    for station_status in ("FAIL", "INCONCLUSIVE"):
        report = review(
            monkeypatch,
            p,
            {
                "install": station()
                | {"station_status": station_status, "as_built": assembly()}
            },
        )
        assert report["status"] in ("HOLD", "BLOCKED")
        assert report["requirements"][0]["status"] == "INCONCLUSIVE"


def test_reference_failure_neither_replaces_nor_blocks_real_acceptance(monkeypatch):
    reference = item("tutorial", "synthetic", use="reference")
    p = plan(
        item("install"),
        reference,
        configuration_requirement_id="install",
        configuration_sha256="b" * 64,
    )
    result = {
        "install": station() | {"as_built": assembly()},
        "tutorial": station("FAIL", target="2"),
    }
    report = review(monkeypatch, p, result)
    assert (
        report["physical_status"] == "READY_FOR_HUMAN_REVIEW"
        and report["blockers"] == []
    )
    assert report["counts"]["PASS"] == 1 and report["counts"]["FAIL"] == 0
    assert report["reference_counts"]["FAIL"] == 1 and report["reference_issues"] == [
        "tutorial"
    ]
    p["requirements"][1]["use"] = "required"
    report = review(monkeypatch, p, result)
    assert report["status"] == "BLOCKED" and report["physical_status"] == "HOLD"
    assert report["blockers"] == ["tutorial"]


def test_pure_rehearsal_completes_without_physical_verdict(monkeypatch):
    r = item("sandbox", "synthetic")
    r["binding"].update(evidence_unit_id="synthetic-example", firmware="demo")
    p = plan(r, unit_id=None)
    report = review(monkeypatch, p, {"sandbox": station()})
    assert report["status"] == "EVIDENCE_ONLY" and report["physical_status"] == "HOLD"
    p = plan(item("receipt", scope="piece", piece_id="p-1"))
    report = review(monkeypatch, p, {"receipt": station()})
    assert (
        report["physical_status"] == "HOLD"
        and "no_unit_hardware_requirement" in report["readiness_reasons"]
    )


def test_latest_record_identity_and_whole_station_are_mandatory(monkeypatch):
    p = plan(item("first"))
    for row in (
        station() | {"chain": []},
        station() | {"record_id": "2" * 64},
        station() | {"station_status": "INCONCLUSIVE"},
        station() | {"selected_status": None},
    ):
        assert review(monkeypatch, p, {"first": row})["counts"]["PASS"] == 0


def test_dossier_pin_changes_when_deleting_or_relabelling_requirements():
    p = plan(item("first"), item("second"))
    pin = dossier.plan_digest(p)
    p["requirements"].pop()
    with pytest.raises(ValueError, match="SHA-256"):
        dossier.evaluate(p, expected_plan_sha256=pin, stations={})
    for patch in (
        {"configuration": "other"},
        {"model": "other"},
        {"hardware_revision": "old"},
        {"firmware": {"mode": "pending", "value": None}},
        {"unit_id": "other"},
    ):
        assert dossier.plan_digest(p) != dossier.plan_digest(p | patch)


@pytest.mark.parametrize(
    "bad",
    [
        "empty",
        "duplicate",
        "binding_reused",
        "waive",
        "reference_only",
        "reference_hardware",
        "hardware_surrogate",
        "firmware",
        "config_ref",
        "config_hash",
        "no_reason",
        "unknown_check",
    ],
)
def test_invalid_plans_cannot_turn_into_fewer_checks(bad):
    r = item("gate")
    p = plan(r)
    if bad == "empty":
        p["requirements"] = []
    elif bad in ("duplicate", "binding_reused"):
        other = copy.deepcopy(r)
        other["id"] = "GATE" if bad == "duplicate" else "new-name"
        p["requirements"].append(other)
    elif bad == "waive":
        r["optional"] = True
    elif bad == "reference_only":
        r.update(source="synthetic", use="reference")
    elif bad == "reference_hardware":
        r["use"] = "reference"
    elif bad == "hardware_surrogate":
        r["binding"]["evidence_unit_id"] = "pretend"
    elif bad == "firmware":
        p["firmware"]["value"] = ""
    elif bad == "config_ref":
        p["configuration_requirement_id"] = "unknown"
    elif bad == "config_hash":
        p["configuration_sha256"] = "unverified"
    elif bad == "no_reason":
        r["binding"] = None
    else:
        r["binding"]["check_id"] = "capture.validation"
    with pytest.raises(ValueError):
        dossier.validate_plan(p)


def test_proven_wrong_build_is_a_failure_but_a_foreign_drawing_is_unresolved(
    monkeypatch,
):
    p = plan(
        item("install"),
        configuration_requirement_id="install",
        configuration_sha256="b" * 64,
    )
    bad = assembly() | {
        "model": "different-assembly",
        "status": "FAIL",
        "reason": "recorded_configuration_mismatch",
    }
    result = review(monkeypatch, p, {"install": station() | {"as_built": bad}})
    assert result["physical_status"] == "BLOCKED"
    foreign = bad | {
        "expected_configuration": bad["expected_configuration"]
        | {"configuration": "another-build"}
    }
    result = review(monkeypatch, p, {"install": station() | {"as_built": foreign}})
    assert (
        result["physical_status"] == "HOLD"
        and result["requirements"][0]["reason"] == "configuration_unverified"
    )
