"""Fictional recordings exercise the actual station, retest and whole-unit review commands."""

import copy
import json

import pytest
from test_endurance_evidence import make_station

from simtrail import cli, dossier, quality, quality_evidence
from simtrail.endurance_evidence import station_policy_digest
from simtrail.intake_store import save, show


def prepare(root, run, **options):
    reg, pin, capture_ref = make_station(root, run_id=run, **options)
    registered = root / f"reg-{run}.json"
    common = ["--registration", str(registered), "--expect-registration-sha256", pin]
    plan = root / f"station-{run}.json"
    capture = root / f"capture-{run}.json"
    assert cli.main(["endurance", "station-plan", *common, "--out", str(plan)]) == 0
    assert (
        cli.main(
            [
                "endurance",
                "receive",
                *common,
                "--station-plan",
                str(plan),
                "--acquisition",
                capture_ref,
                "--evidence-root",
                str(root),
                "--out",
                str(capture),
            ]
        )
        == 0
    )
    return reg, json.loads(plan.read_bytes()), json.loads(capture.read_bytes())


def requirement(reg, plan):
    check = plan["checks"][0]
    return {
        "schema": "simtrail.dossier-plan/1",
        "model": reg["model"],
        "configuration": reg["configuration"],
        "unit_id": reg["unit_id"],
        "hardware_revision": reg["hardware_revision"],
        "firmware": {"mode": "exact", "value": reg["firmware"]},
        "requirements": [
            {
                "id": "continuous",
                "label": "Continuous operation",
                "stage": plan["stage"],
                "source": reg["source"],
                "scope": "unit",
                "piece_id": None,
                "pending_reason": None,
                "owner": "Bench operator",
                "action": "Check the raw counters and coverage gaps.",
                "binding": {
                    "station": "burn-in",
                    "profile": plan["profile"],
                    "plan_sha256": quality.plan_digest(plan),
                    "check_id": check["id"],
                    "firmware": "@unit",
                    "evidence_unit_id": None,
                },
            }
        ],
    }


def test_endurance_real_cli_retest_dossier_and_changed_original(tmp_path, capsys):
    root = tmp_path / "evidence"
    db = tmp_path / "ledger.sqlite"
    base_tick = 1_000_000

    def archive(run, date, case, result, parent=None):
        reg, plan, _ = prepare(
            root,
            run,
            case=case,
            start_ns=base_tick * (1 + 100_000_000 * date),
            recorded_at=f"2026-01-{date:02d}T00:00:00Z",
        )
        args = [
            "intake",
            "run" if parent is None else "retest",
            str(root / f"capture-{run}.json"),
            "--plan",
            str(root / f"station-{run}.json"),
            "--db",
            str(db),
            "--evidence-root",
            str(root),
        ]
        if parent:
            args += ["--against", parent["record_id"]]
        capsys.readouterr()
        assert cli.main(args) == result
        return reg, plan, json.loads(capsys.readouterr().out)

    reg, plan, first = archive("fault", 1, "fault-gap", 1)
    stage = first["report"]["checks"][0]
    assert stage["status"] == "FAIL" and stage["evidence"]["status"] == "VERIFIED"
    assert stage["measured"]["coverage"]["complete"] is False
    assert stage["measured"]["coverage"]["gap_count"] > 0
    assert any(
        c["status"] == "FAIL" and c["event_count"] > 0
        for c in stage["measured"]["channels"]
    )
    _, same, repaired = archive("repair", 2, "pass", 0, first)
    assert same == plan and repaired["parent_id"] == first["record_id"]
    assert repaired["comparison"]["resolved"] == [plan["checks"][0]["id"]]
    healthy = repaired["report"]["checks"][0]["measured"]
    count = next(
        c
        for c in healthy["channels"]
        if c["kind"] == "counter" and c["use"] == "required"
    )
    assert count["first_value"] == count["last_value"] and count["first_value"] > 0
    assert count["delta_lower"] == count["delta_upper"] == count["event_count"] == 0
    assert healthy["coverage"]["complete"]
    context = {"burn-in": {"ledger": db, "evidence_root": root}}
    spec = requirement(reg, plan)

    def evaluate(chosen):
        return dossier.evaluate(
            chosen, stations=context, expected_plan_sha256=dossier.plan_digest(chosen)
        )

    assert evaluate(spec)["requirements"][0]["status"] == "PASS"
    for key in ("configuration", "model"):
        row = evaluate(dict(spec, **{key: "different"}))["requirements"][0]
        assert (
            row["status"] == "INCONCLUSIVE"
            and row["reason"] == "endurance_assembly_mismatch"
        )

    altered_fw = copy.deepcopy(spec)
    altered_fw["firmware"] = {"mode": "pending", "value": None}
    altered_fw["requirements"][0]["binding"]["firmware"] = reg["firmware"]
    assert (
        evaluate(altered_fw)["requirements"][0]["reason"]
        == "endurance_assembly_mismatch"
    )
    _, _, short = archive("short", 3, "short", 3, repaired)
    row = evaluate(spec)["requirements"][0]
    assert (
        row["record_id"] == short["record_id"]
        and row["status"] == "INCONCLUSIVE"
        and len(row["chain"]) == 3
    )
    assert not short["report"]["checks"][0]["measured"]["coverage"]["complete"]

    recheck = [repaired["record_id"], "--db", str(db), "--evidence-root", str(root)]
    assert quality_evidence.main(recheck) == 0
    (root / "repair/samples.jsonl").write_bytes(b"{}\n")
    assert (
        quality_evidence.main(recheck) == 3
        and show(db, repaired["record_id"]) == repaired
    )
    assert evaluate(spec)["requirements"][0]["status"] == "INCONCLUSIVE"


def test_endurance_does_not_borrow_other_runs_limits_or_workloads(tmp_path):
    root = tmp_path / "evidence"
    reg, plan, capture = prepare(root, "check")

    def assess(p, doc):
        return quality.evaluate(p, doc, evidence_root=root)["checks"][0]

    check_id = plan["checks"][0]["id"]
    assert assess(plan, capture)["status"] == "PASS"
    wrong = copy.deepcopy(capture)
    wrong["run_id"] = wrong["observations"][check_id]["run_id"] = "different"
    assert (
        assess(plan, wrong)["evidence"]["reason"]
        == "endurance_capture_identity_mismatch"
    )
    for key in ("firmware", "unit_id"):
        assert assess(plan, dict(capture, **{key: "other"}))["status"] == "INCONCLUSIVE"
    for changes in [
        {"duration_ns": 7200_000_000_000},
        {"workload_id": "a-different-duty-cycle"},
        {"power_id": "other-power"},
    ]:
        amended = dict(reg, **changes)
        if amended == reg:
            amended["duration_ns"] += 1
        altered = copy.deepcopy(plan)
        altered["checks"][0]["endurance_policy_sha256"] = station_policy_digest(amended)
        row = assess(altered, dict(capture, plan_sha256=quality.plan_digest(altered)))
        assert (
            row["status"] == "INCONCLUSIVE"
            and row["evidence"]["reason"] == "endurance_policy_mismatch"
        )
    wrong = copy.deepcopy(capture)
    wrong["observations"][check_id]["values"] = [True]
    assert assess(plan, wrong)["status"] == "INCONCLUSIVE"
    assert (
        quality.evaluate(plan, dict(capture, source="synthetic"), evidence_root=root)[
            "status"
        ]
        == "INCONCLUSIVE"
    )


def test_reboot_and_reused_capture_cannot_certify_a_fresh_endurance_run(tmp_path):
    root = tmp_path / "evidence"
    ledger = tmp_path / "inspections.sqlite"
    _, plan, first = prepare(root, "before")
    baseline = save(ledger, first, plan=plan, evidence_root=root)
    original = baseline["report"]["checks"][0]["evidence"]["endurance"]
    _, p, new = prepare(
        root,
        "reused",
        acquisition_id=original["acquisition_id"],
        recorded_at="2026-01-02T00:00:00Z",
    )
    with pytest.raises(ValueError, match="reused an existing acquisition"):
        save(ledger, new, plan=p, evidence_root=root)
    _, p, new = prepare(root, "overlap", recorded_at="2026-01-01T00:00:01Z")
    with pytest.raises(
        ValueError, match="(before the previous|earlier sampling window)"
    ):
        save(ledger, new, plan=p, evidence_root=root, against=baseline["record_id"])
    _, p, reused_clock = prepare(root, "same-clock", recorded_at="2026-01-02T00:00:00Z")
    with pytest.raises(ValueError, match="earlier sampling window"):
        save(
            ledger,
            reused_clock,
            plan=p,
            evidence_root=root,
            against=baseline["record_id"],
        )
    _, p, bounced = prepare(
        root,
        "reboot",
        case="reboot",
        start_ns=500_000_000_000_000,
        recorded_at="2026-01-03T00:00:00Z",
    )
    r = quality.evaluate(p, bounced, evidence_root=root)["checks"][0]
    assert r["status"] != "PASS" and not r["measured"]["coverage"]["complete"]


def test_real_two_hour_window_needs_full_frozen_coverage(tmp_path):
    root = tmp_path / "evidence"
    reg, plan, form = prepare(
        root, "two-hours", source="synthetic", intervals=120, period_ns=60_000_000_000
    )
    assert (
        reg["duration_ns"] == 7_200_000_000_000 and reg["max_gap_ns"] == 90_000_000_000
    )
    row = quality.evaluate(plan, form, evidence_root=root)["checks"][0]
    assert (
        row["status"] == "PASS"
        and row["measured"]["coverage"]["covered_ns"] == reg["duration_ns"]
    )
    assert (
        row["measured"]["sample_count"] == 121
        and row["measured"]["physical_status"] == "INCONCLUSIVE"
    )
    _, same, short = prepare(
        root,
        "two-hours-short",
        source="synthetic",
        case="short",
        intervals=120,
        period_ns=60_000_000_000,
    )
    assert same == plan
    partial = quality.evaluate(same, short, evidence_root=root)["checks"][0]
    assert (
        partial["status"] == "INCONCLUSIVE" and partial["measured"]["sample_count"] == 3
    )
    assert partial["measured"]["coverage"]["covered_ns"] < reg["duration_ns"]
    assert partial["measured"]["coverage"]["gap_count"] > 0


def test_unqualified_record_retains_measurements_without_passing(tmp_path):
    root = tmp_path / "evidence"
    _, plan, capture = prepare(root, "unqualified", qualify=False)
    report = quality.evaluate(plan, capture, evidence_root=root)
    check = report["checks"][0]
    assert check["status"] == "INCONCLUSIVE" and check["measured"]["sample_count"] > 0
    for edit in (
        {"expected": True},
        {"source": "digital-design"},
        {"evidence_pointer": "/status"},
        {"endurance_policy_sha256": "invalid"},
    ):
        proposed = copy.deepcopy(plan)
        proposed["checks"][0].update(edit)
        with pytest.raises(ValueError, match="endurance inspections"):
            quality.validate_plan(proposed)
