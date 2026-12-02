"""Exercise archived reader batches. All fixtures, including hardware contracts, are fictional."""

import copy
import json
from datetime import UTC, datetime, timedelta

import pytest
from test_reader_batch_evidence import build, freeze, setup_batch, write_json

from simtrail import cli, quality, quality_evidence, reader_registry
from simtrail.intake_store import history
from simtrail.reader_batch import policy_digest


def acquisition(
    root,
    registry,
    run_id,
    *,
    source="synthetic",
    period=40_000_000,
    pixels=0,
    missing=False,
):
    root.mkdir()
    pin, sheets = setup_batch(
        root,
        source=source,
        run_id=run_id,
        frame_period_ns=period,
        pixel_offset=pixels,
        missing_trial=missing,
    )
    index, _ = build(root, pin, sheets, run_id=run_id)
    ref = freeze(root, index)
    raw = (root / "registered/batch.json").read_bytes()
    receipt = reader_registry.register(registry, raw)
    reg = receipt["registration"]
    rule = {
        "id": "response",
        "kind": "reader_batch",
        "label": "Observed response",
        "basis": "Fictional bench protocol",
        "source": source,
        "batch_policy_sha256": policy_digest(reg),
    }
    plan = {
        "schema": quality.PLAN_SCHEMA,
        "profile": "test-device",
        "stage": "verification",
        **{k: reg[k] for k in ("hardware_revision", "fixture_id", "fixture_revision")},
        "checks": [rule],
    }
    form = quality.template(plan)
    form.update(
        run_id=run_id,
        unit_id=reg["unit_id"],
        firmware=reg["firmware"],
        recorded_at=datetime.now(UTC).isoformat(),
    )
    form["observations"]["response"].update(
        run_id=run_id,
        evidence={"ref": ref["index_ref"], "sha256": ref["expected_index_sha256"]},
    )
    write_json(root, "station-plan.json", plan)
    write_json(root, "capture.json", form)
    return plan, form


def test_intake_replays_independent_batches_and_rejects_reusing_any_ancestor(
    tmp_path, capsys
):
    registry, db = (tmp_path / f"{s}.sqlite" for s in ("registrations", "inspections"))

    def archive(name, period, pixels, result, parent=None):
        root = tmp_path / name
        acquisition(root, registry, name, period=period, pixels=pixels)
        cmd = [
            "intake",
            "run" if parent is None else "retest",
            str(root / "capture.json"),
            "--plan",
            str(root / "station-plan.json"),
            "--evidence-root",
            str(root),
            "--registry",
            str(registry),
            "--db",
            str(db),
        ]
        if parent is not None:
            cmd += ["--against", parent["record_id"]]
        assert cli.main(cmd) == result
        output = capsys.readouterr()
        return output.err if result == 2 else json.loads(output.out)

    first = archive("first", 300_000_000, 1, 1)
    repaired = archive("second", 40_000_000, 2, 0, first)
    assert (
        first["report"]["status"] == "FAIL" and repaired["report"]["status"] == "PASS"
    )
    assert repaired["comparison"]["resolved"] == ["response"]
    check = repaired["report"]["checks"][0]
    assert check["value_provenance"] == "replayed_registered_reader_batch"
    assert check["measured"]["statistic"] == "p95" and check["measured"]["rank"] == 1
    assert repaired["identity"]["recipe_sha256"] == first["identity"]["recipe_sha256"]
    batch = check["evidence"]["batch"]
    assert batch["registered_at"] and batch["registration_sha256"]
    assert batch["acquisitions"][0]["pixel_sha256"]

    # Reusing the earlier failed run's frames, rewrapped for a third run,
    # is detectable even though its index and registration are newly frozen.
    assert "reused acquisition" in archive("repackaged", 300_000_000, 1, 2, repaired)
    assert len(history(db, "demo")) == 2

    root = tmp_path / "second"
    recheck = [
        repaired["record_id"],
        "--db",
        str(db),
        "--evidence-root",
        str(root),
        "--registry",
        str(registry),
    ]
    assert quality_evidence.main(recheck) == 0
    rebuilt_registry = tmp_path / "rebuilt.sqlite"
    reader_registry.register(
        rebuilt_registry, (root / "registered/batch.json").read_bytes()
    )
    assert quality_evidence.main([*recheck[:-1], str(rebuilt_registry)]) == 3
    assert "independent_registration_receipt_changed" in capsys.readouterr().out
    (root / "sheets/r1-1.json").unlink()
    assert quality_evidence.main(recheck) == 3
    assert (
        cli.main(
            [
                "intake",
                "evaluate",
                str(root / "capture.json"),
                "--plan",
                str(root / "station-plan.json"),
                "--registry",
                str(registry),
            ]
        )
        == 3
    )


def test_only_registered_complete_matching_batches_can_establish_a_finding(tmp_path):
    registry = tmp_path / "registry.sqlite"
    root = tmp_path / "bench"
    plan, form = acquisition(root, registry, "batch-a")

    def assess(document, *, policy=plan, store=registry):
        return quality.evaluate(policy, document, evidence_root=root, registry=store)[
            "checks"
        ][0]

    assert assess(form, store=None)["status"] == "INCONCLUSIVE"
    assert assess(form, store=tmp_path / "other.sqlite")["status"] == "INCONCLUSIVE"

    # A rule with different trial count, threshold, selection or source policy
    # has a different digest even if its input and its registry are internally consistent.
    reg = json.loads((root / "registered/batch.json").read_bytes())
    for change in (
        {"deadline_ns": 900_000_000},
        {"statistic": "p90"},
        {"trial_ids": ["one", "two"]},
    ):
        revised = copy.deepcopy(plan)
        revised["checks"][0]["batch_policy_sha256"] = policy_digest(dict(reg, **change))
        assert (
            assess(
                dict(form, plan_sha256=quality.plan_digest(revised)), policy=revised
            )["evidence"]["reason"]
            == "reader_batch_policy_mismatch"
        )

    asserted = copy.deepcopy(form)
    asserted["observations"]["response"]["values"] = [True]
    assert assess(asserted)["status"] == "INCONCLUSIVE"
    wrong_firmware = dict(form, firmware="different")
    assert (
        assess(wrong_firmware)["evidence"]["reason"]
        == "reader_batch_capture_identity_mismatch"
    )

    other = tmp_path / "other-registry.sqlite"
    reader_registry.register(
        other, json.dumps(dict(reg, deadline_ns=900_000_000)).encode()
    )
    assert assess(form, store=other)["status"] == "INCONCLUSIVE"
    # A report carrying an operator-written conclusion cannot substitute for the input index.
    false_index = write_json(
        root,
        "report.json",
        {"schema": "simtrail.reader-batch-report/1", "status": "PASS"},
    )
    replaced = copy.deepcopy(form)
    replaced["observations"]["response"]["evidence"] = {
        "ref": "report.json",
        "sha256": false_index,
    }
    assert assess(replaced)["status"] == "INCONCLUSIVE"

    absent = tmp_path / "short"
    incomplete_plan, incomplete = acquisition(absent, registry, "short", missing=True)
    pending = quality.evaluate(
        incomplete_plan, incomplete, evidence_root=absent, registry=registry
    )["checks"][0]
    assert (
        pending["status"] == "INCONCLUSIVE"
        and pending["evidence"]["batch"]["eligible_trials"] == 1
    )
    assert pending["evidence"]["batch"]["expected_trials"] == 2


def test_hardware_requires_clock_calibration_and_registration_before_capture(tmp_path):
    registry = tmp_path / "registry.sqlite"
    root = tmp_path / "physical-contract"
    plan, capture = acquisition(root, registry, "unit-a", source="hardware")

    def assess(data):
        return quality.evaluate(plan, data, evidence_root=root, registry=registry)

    assert assess(capture)["status"] == "PASS"
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    assert (
        assess(dict(capture, recorded_at=past))["checks"][0]["evidence"]["reason"]
        == "capture_predates_independent_registration"
    )
    assert assess(dict(capture, source="synthetic"))["status"] == "INCONCLUSIVE"
    (root / "certificate.txt").write_text("Replacement")
    assert assess(capture)["status"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "override",
    [
        {"source": "digital-design"},
        {"expected": True},
        {"evidence_pointer": "/status"},
        {"batch_policy_sha256": "ABCD"},
    ],
)
def test_reject_invalid_reader_batch_bindings(tmp_path, override):
    plan, _ = acquisition(tmp_path / "inputs", tmp_path / "registry.sqlite", "sample")
    plan["checks"][0].update(override)
    with pytest.raises(ValueError, match="reader batches"):
        quality.validate_plan(plan)


def test_verified_partial_submission_reports_specific_trials_and_rechecks_intact_archive(
    tmp_path, capsys
):
    from simtrail.intake_store import save

    root, registry, ledger = (
        tmp_path / "inputs",
        tmp_path / "registry.sqlite",
        tmp_path / "ledger.sqlite",
    )
    plan, capture = acquisition(root, registry, "partial", missing=True)
    record = save(ledger, capture, plan=plan, evidence_root=root, registry=registry)
    check = record["report"]["checks"][0]
    assert record["report"]["status"] == check["status"] == "INCONCLUSIVE"
    assert check["code"] == "reader_batch_incomplete" and "two" in check["reason"]
    assert check["evidence"]["status"] == "VERIFIED"
    assert check["evidence"]["batch"]["registration_receipt_sha256"]
    m = check["measured"]
    assert (m["eligible_trials"], m["expected_trials"]) == (1, 2)
    assert (m["scored_reads"], m["expected_reads"]) == (4, 8)
    assert (m["scored_reader_count"], m["reader_count"], m["rounds"]) == (2, 2, 2)
    assert (m["lower_ns"], m["upper_ns"]) == (None, None)
    assert m["pending_trials"] == [
        {
            "trial_id": "two",
            "reason": "missing_trial",
            "scored_reads": 0,
            "expected_reads": 4,
        }
    ]
    assert "reader_id" not in json.dumps(m) and "case_token" not in json.dumps(m)

    command = [
        record["record_id"],
        "--db",
        str(ledger),
        "--registry",
        str(registry),
        "--evidence-root",
        str(root),
    ]
    assert quality_evidence.main(command) == 0
    result = json.loads(capsys.readouterr().out)["attachments"]["response"]
    assert (
        result["status"] == "VERIFIED" and result["batch"]["status"] == "INCONCLUSIVE"
    )
    (root / "acq/sequence.json").write_text("{}")
    assert quality_evidence.main(command) == 3
    result = json.loads(capsys.readouterr().out)["attachments"]["response"]
    assert (
        result["status"] == "UNVERIFIED"
        and result["reason"] == "reader_batch_source_or_binding_invalid"
    )
    now = quality.evaluate(plan, capture, registry=registry, evidence_root=root)[
        "checks"
    ][0]
    assert now["code"] == "unverified_artifact" and now["measured"] is None


def test_partial_reader_returns_aggregate_counts_without_identifying_the_reader(
    tmp_path,
):
    root, registry = tmp_path / "inputs", tmp_path / "registry.sqlite"
    plan, capture = acquisition(root, registry, "partial")
    old = json.loads((root / "archives/index.json").read_bytes())
    submitted = [s["ref"] for s in old["sheets"] if "r1-" in s["ref"]]
    index, _ = build(
        root, old["registration"]["sha256"], submitted, run_id=capture["run_id"]
    )
    capture["observations"]["response"]["evidence"]["sha256"] = freeze(root, index)[
        "expected_index_sha256"
    ]
    row = quality.evaluate(plan, capture, registry=registry, evidence_root=root)[
        "checks"
    ][0]
    assert (
        row["code"] == "reader_batch_incomplete"
        and row["evidence"]["status"] == "VERIFIED"
    )
    m = row["measured"]
    assert (m["scored_reader_count"], m["reader_count"]) == (1, 2)
    assert (m["scored_reads"], m["expected_reads"]) == (2, 4)
    assert m["pending_trials"] == [
        {
            "trial_id": "one",
            "reason": "incomplete_readings",
            "scored_reads": 2,
            "expected_reads": 4,
        }
    ]
