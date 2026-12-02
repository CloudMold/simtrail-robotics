import json
import sqlite3

import pytest
from test_quality_ledger import bench_plan, measurement

from simtrail import dossier_evidence as audit
from simtrail import intake_store, quality


def setup_station(root, policy=None):
    policy = policy or bench_plan(source="hardware")
    req = {
        "id": "optical",
        "source": "hardware",
        "stage": policy["stage"],
        "scope": "unit",
        "piece_id": None,
        "binding": {
            "station": "line",
            "profile": policy["profile"],
            "check_id": policy["checks"][0]["id"],
            "plan_sha256": quality.plan_digest(policy),
            "firmware": "@unit",
            "evidence_unit_id": None,
        },
    }
    plan = {
        "unit_id": "sample-1",
        "model": "sample",
        "configuration": "A",
        "hardware_revision": policy["hardware_revision"],
        "firmware": {"mode": "exact", "value": "test"},
        "requirements": [req],
    }
    stations = {
        "line": {
            "ledger": root / "ledger.sqlite",
            "evidence_root": root,
            "registry": None,
        }
    }
    return policy, plan, stations


def record(
    root, policy, n, value, *, against=None, unit="sample-1", firmware="test", date=None
):
    capture = measurement(root, policy, n, value, unit)
    capture.update(firmware=firmware)
    if date:
        capture["recorded_at"] = date
    return intake_store.save(
        root / "ledger.sqlite",
        capture,
        plan=policy,
        evidence_root=root,
        against=against,
        action_note="Adjusted indicator" if against else None,
    )


def review(plan, stations):
    return audit.review_requirements(plan, stations=stations)["optical"]


def test_reopens_and_follows_the_actual_latest_repair_chain(tmp_path):
    policy, plan, stations = setup_station(tmp_path)
    bad = record(tmp_path, policy, 1, False)
    before = review(plan, stations)
    assert (before["status"], before["reason"]) == ("FAIL", "selected_check_failed")
    good = record(tmp_path, policy, 2, True, against=bad["record_id"])
    after = review(plan, stations)
    assert (
        after["status"] == after["selected_status"] == after["station_status"] == "PASS"
    )
    assert after["record_id"] == good["record_id"]
    assert [r["record_id"] for r in after["chain"]] == [
        bad["record_id"],
        good["record_id"],
    ]
    assert [r["replayed_status"] for r in after["chain"]] == ["FAIL", "PASS"]
    assert after["chain"][-1]["action_note"] == "Adjusted indicator"
    assert after["value_provenance"] == "matched_attachment_json"
    assert after["evidence_ref"] == "trace-2.json"
    assert str(tmp_path) not in json.dumps(after)
    (tmp_path / "trace-2.json").write_text("{}")
    stale = review(plan, stations)
    assert stale["record_id"] == good["record_id"] and stale["status"] == "INCONCLUSIVE"
    assert (
        stale["archived_selected_status"] == "PASS"
        and stale["reason"] == "original_evidence_unavailable"
    )


def test_current_fail_replaces_old_pass_and_independent_fail_cannot_be_cleared(
    tmp_path,
):
    policy, plan, stations = setup_station(tmp_path)
    good = record(tmp_path, policy, 1, True)
    bad = record(tmp_path, policy, 2, False, against=good["record_id"])
    assert review(plan, stations)["record_id"] == bad["record_id"]
    record(tmp_path, policy, 3, True)
    result = review(plan, stations)
    assert (
        result["status"] == "INCONCLUSIVE"
        and result["reason"] == "competing_inspection_chain"
    )
    assert bad["record_id"] in result["conflicting_record_ids"]


def test_older_damaged_evidence_prevents_claim_of_a_verified_retest(tmp_path):
    policy, plan, stations = setup_station(tmp_path)
    first = record(tmp_path, policy, 1, False)
    record(tmp_path, policy, 2, True, against=first["record_id"])
    (tmp_path / "trace-1.json").unlink()
    result = review(plan, stations)
    assert (
        result["selected_status"] == "PASS"
        and result["reason"] == "prior_evidence_unavailable"
    )


@pytest.mark.parametrize("change", ["firmware", "revision", "plan", "time"])
def test_do_not_select_older_matching_revision_after_later_record(tmp_path, change):
    policy, plan, stations = setup_station(tmp_path)
    first = record(tmp_path, policy, 1, True)
    if change == "firmware":
        newer = record(tmp_path, policy, 2, True, firmware="2.1")
    elif change == "time":
        newer = record(tmp_path, policy, 2, True, date=first["capture"]["recorded_at"])
    else:
        newer_plan = bench_plan(
            source="hardware", hardware_revision="B" if change == "revision" else "A"
        )
        newer_plan["checks"][0]["basis"] = "Revised procedure"
        newer = record(tmp_path, newer_plan, 2, True)
    result = review(plan, stations)
    assert result["status"] == "INCONCLUSIVE"
    assert result["reason"] == (
        "ambiguous_latest" if change == "time" else "current_record_incompatible"
    )
    if change != "time":
        assert result["record_id"] == newer["record_id"]


def test_declared_other_unit_failure_or_damage_does_not_block_this_unit(tmp_path):
    policy, plan, stations = setup_station(tmp_path)
    first = record(tmp_path, policy, 1, True)
    other = record(tmp_path, policy, 2, False, unit="unrelated")
    assert review(plan, stations)["record_id"] == first["record_id"]
    db = sqlite3.connect(tmp_path / "ledger.sqlite")
    with db:
        db.execute(
            "UPDATE inspections SET envelope=replace(envelope,?,?) WHERE record_id=?",
            ('"signal":', '"changed_signal":', other["record_id"]),
        )
    db.close()
    assert review(plan, stations)["status"] == "PASS"


def test_sql_unit_or_source_change_cannot_conceal_a_newer_failure(tmp_path):
    policy, plan, stations = setup_station(tmp_path)
    first = record(tmp_path, policy, 1, True)
    latest = record(tmp_path, policy, 2, False, against=first["record_id"])
    db = sqlite3.connect(tmp_path / "ledger.sqlite")
    with db:
        db.execute(
            "UPDATE inspections SET unit_id='other',source='synthetic' WHERE record_id=?",
            (latest["record_id"],),
        )
    db.close()
    result = review(plan, stations)
    assert (
        result["status"] == "INCONCLUSIVE"
        and result["reason"] == "station_archive_unverified"
    )


def test_stations_and_replays_are_shared_but_roots_are_not_interchangeable(
    tmp_path, monkeypatch
):
    policy, plan, stations = setup_station(tmp_path)
    record(tmp_path, policy, 1, True)
    req = plan["requirements"][0]
    plan["requirements"].extend(
        [
            {**req, "id": "duplicate"},
            {
                **req,
                "id": "other_root",
                "binding": {**req["binding"], "station": "alternate"},
            },
        ]
    )
    alt = tmp_path / "empty"
    alt.mkdir()
    stations["alternate"] = {**stations["line"], "evidence_root": alt}
    evaluate = quality.evaluate
    load = audit._load_station
    calls = []

    def inspected(*a, **kw):
        calls.append(kw["evidence_root"])
        return evaluate(*a, **kw)

    def scanned(*a):
        calls.append("scanned")
        return load(*a)

    monkeypatch.setattr(quality, "evaluate", inspected)
    monkeypatch.setattr(audit, "_load_station", scanned)
    results = audit.review_requirements(plan, stations=stations)
    assert results["duplicate"]["status"] == results["optical"]["status"] == "PASS"
    assert results["other_root"]["status"] == "INCONCLUSIVE"
    assert calls == ["scanned", tmp_path, alt]


def test_partial_station_other_failed_channel_does_not_convert_to_selected_fail(
    tmp_path,
):
    policy = bench_plan(source="hardware")
    second = {**policy["checks"][0], "id": "other", "expected": False}
    policy["checks"].append(second)
    policy, plan, stations = setup_station(tmp_path, policy)
    cap = measurement(tmp_path, policy, 1, True)
    cap["observations"]["other"] = dict(cap["observations"]["signal"])
    intake_store.save(
        tmp_path / "ledger.sqlite", cap, plan=policy, evidence_root=tmp_path
    )
    result = review(plan, stations)
    assert (result["selected_status"], result["station_status"], result["status"]) == (
        "PASS",
        "FAIL",
        "INCONCLUSIVE",
    )


def test_no_station_and_no_identity_are_actionable_without_host_paths(tmp_path):
    _, plan, stations = setup_station(tmp_path)
    assert review(plan, stations)["reason"] == "station_unavailable"
    assert str(tmp_path) not in json.dumps(review(plan, stations))
    plan["unit_id"] = None
    assert review(plan, stations)["reason"] == "awaiting_unit"


def test_registered_piece_replaced_at_same_slot_masks_earlier_pass(tmp_path, capsys):
    from test_dimensional_station import prepare

    first_dir = tmp_path / "first"
    reg, policy, capture = prepare(first_dir)
    db = tmp_path / "ledger.sqlite"
    first = intake_store.save(db, capture, plan=policy, evidence_root=first_dir)
    _, plan, stations = setup_station(tmp_path, policy)
    plan.update(
        unit_id=reg["unit_id"], firmware={"mode": "exact", "value": capture["firmware"]}
    )
    req = plan["requirements"][0]
    req.update(scope="piece", piece_id=reg["piece_id"])
    stations["line"]["evidence_root"] = first_dir
    original = review(plan, stations)
    assert (
        original["status"] == "PASS" and original["identity"]["lot_id"] == reg["lot_id"]
    )
    second_dir = tmp_path / "replacement"
    _, rev, new_capture = prepare(
        second_dir,
        run="replacement-2",
        piece_id="piece-2",
        lot_id="lot-2",
        recorded_at="2026-01-02T10:00:00Z",
    )
    replacement = intake_store.save(db, new_capture, plan=rev, evidence_root=second_dir)
    assert replacement["record_id"] != first["record_id"]
    updated = review(plan, stations)
    assert updated["reason"] == "current_record_incompatible"
    assert (
        updated["record_id"] == replacement["record_id"]
        and "piece_or_lot" in updated["mismatches"]
    )
    capsys.readouterr()


def test_verified_installation_replays_photos_instead_of_trusting_boolean(tmp_path):
    from test_as_built import put, station

    cfg, doc, _ = station.__wrapped__(tmp_path)
    doc["source"] = "hardware"
    link = put(tmp_path, "installation.json", doc)
    policy = bench_plan(source="hardware", hardware_revision=doc["hardware_revision"])
    policy["checks"][0]["evidence_pointer"] = "/inspection_complete"
    _, plan, stations = setup_station(tmp_path, policy)
    plan.update(
        unit_id=doc["unit_id"],
        model=doc["model"],
        configuration=doc["configuration"],
        configuration_requirement_id="optical",
        configuration_sha256=cfg["sha256"],
        firmware={"mode": "exact", "value": doc["firmware"]},
    )
    capture = quality.template(policy)
    capture.update(
        **{k: doc[k] for k in ("unit_id", "run_id", "recorded_at", "firmware")}
    )
    capture["observations"]["signal"].update(
        run_id=doc["run_id"], values=[True], evidence=link
    )
    intake_store.save(
        tmp_path / "ledger.sqlite", capture, plan=policy, evidence_root=tmp_path
    )
    result = review(plan, stations)
    assert (
        result["as_built"]["status"] == "PASS"
        and result["as_built"]["configuration_sha256"] == cfg["sha256"]
    )
    (tmp_path / doc["placements"][0]["installed_photo"]["ref"]).unlink()
    fresh = review(plan, stations)
    assert fresh["status"] == "PASS" and fresh["as_built"]["status"] == "INCONCLUSIVE"
    wrong = review({**plan, "configuration_sha256": "a" * 64}, stations)
    assert wrong["as_built"]["status"] == "INCONCLUSIVE"


def test_archive_format_addition_is_tolerated_but_changed_recorded_measurement_is_not(
    tmp_path,
):
    policy, plan, stations = setup_station(tmp_path)
    r = record(tmp_path, policy, 1, True)

    def change(rid, mutate):
        db = sqlite3.connect(tmp_path / "ledger.sqlite")
        with db:
            envelope = json.loads(
                db.execute(
                    "SELECT envelope FROM inspections WHERE record_id=?", (rid,)
                ).fetchone()[0]
            )
            mutate(envelope["report"]["checks"][0])
            rid2 = intake_store._sha(envelope)
            db.execute(
                "UPDATE inspections SET record_id=?,envelope=? WHERE record_id=?",
                (rid2, intake_store._dump(envelope), rid),
            )
        db.close()
        return rid2

    old_id = change(r["record_id"], lambda c: c["measured"].pop("false"))
    assert review(plan, stations)["status"] == "PASS"
    change(old_id, lambda c: c["measured"].update(samples=307))
    assert review(plan, stations)["reason"] == "archived_replay_disagreement"


def test_reader_batch_receipt_is_independently_reopened(tmp_path):
    from test_reader_batch_station import acquisition

    registry = tmp_path / "registry.sqlite"
    root = tmp_path / "records"
    policy, cap = acquisition(root, registry, "trial-run", source="hardware")
    _ = intake_store.save(
        tmp_path / "ledger.sqlite",
        cap,
        plan=policy,
        evidence_root=root,
        registry=registry,
    )
    _, plan, stations = setup_station(tmp_path, policy)
    plan.update(
        unit_id=cap["unit_id"], firmware={"mode": "exact", "value": cap["firmware"]}
    )
    stations["line"].update(evidence_root=root, registry=registry)
    assert review(plan, stations)["status"] == "PASS"
    registry.unlink()
    assert review(plan, stations)["status"] == "INCONCLUSIVE"


def test_legacy_unscoped_snapshot_cannot_satisfy_a_specific_station_check(tmp_path):
    from simtrail.inspection_fixture import example_captures

    legacy = example_captures()["repaired"]
    intake_store.save(tmp_path / "ledger.sqlite", legacy)
    _, plan, stations = setup_station(tmp_path, bench_plan(source=legacy["source"]))
    plan.update(unit_id=legacy["unit_id"])
    plan["requirements"][0]["source"] = legacy["source"]
    assert review(plan, stations)["reason"] == "legacy_archive_unbound"


def test_individual_measurement_cannot_be_declared_whole_unit_to_bypass_installation(
    tmp_path,
):
    from test_as_built import put, station
    from test_dimensional_station import prepare

    from simtrail import dossier

    part_root = tmp_path / "piece"
    reg, part_policy, part_capture = prepare(
        part_root, piece_id="measured-but-not-installed"
    )
    ledger = tmp_path / "history.sqlite"
    original = intake_store.save(
        ledger, part_capture, plan=part_policy, evidence_root=part_root
    )
    assert original["report"]["status"] == "PASS"
    install_root = tmp_path / "installation"
    install_root.mkdir()
    cfg_link, doc, _ = station.__wrapped__(install_root)
    cfg = json.loads((install_root / cfg_link["ref"]).read_bytes())
    cfg["hardware_revision"] = part_policy["hardware_revision"]
    cfg_link = put(install_root, cfg_link["ref"], cfg)
    doc.update(
        source="hardware",
        unit_id=reg["unit_id"],
        firmware=part_capture["firmware"],
        hardware_revision=cfg["hardware_revision"],
        configuration_document=cfg_link,
    )
    install_link = put(install_root, "assembly.json", doc)
    policy = bench_plan(source="hardware", hardware_revision=cfg["hardware_revision"])
    policy["checks"][0]["evidence_pointer"] = "/inspection_complete"
    cap = quality.template(policy)
    cap.update(**{k: doc[k] for k in ("unit_id", "run_id", "recorded_at", "firmware")})
    cap["observations"]["signal"].update(
        run_id=doc["run_id"], values=[True], evidence=install_link
    )
    intake_store.save(ledger, cap, plan=policy, evidence_root=install_root)

    _, plan, stations = setup_station(tmp_path, policy)
    plan.update(
        schema=dossier.PLAN,
        unit_id=reg["unit_id"],
        model=cfg["model"],
        configuration=cfg["configuration"],
        firmware={"mode": "exact", "value": doc["firmware"]},
        configuration_requirement_id="optical",
        configuration_sha256=cfg_link["sha256"],
    )
    first = plan["requirements"][0]
    first.update(
        label="Assembly witness",
        owner="operator",
        action="Recheck assembly",
        pending_reason=None,
    )
    wrongly_scoped = {
        **first,
        "id": "external-size",
        "stage": part_policy["stage"],
        "label": "External size",
        "binding": {
            **first["binding"],
            "station": "piece",
            "profile": part_policy["profile"],
            "plan_sha256": quality.plan_digest(part_policy),
            "check_id": part_policy["checks"][0]["id"],
        },
    }
    plan["requirements"].append(wrongly_scoped)
    stations["line"].update(ledger=ledger, evidence_root=install_root)
    stations["piece"] = {"ledger": ledger, "evidence_root": part_root}

    def assess():
        report = dossier.evaluate(
            plan, stations=stations, expected_plan_sha256=dossier.plan_digest(plan)
        )
        assert report["requirements"][0]["evidence"]["as_built"]["status"] == "PASS"
        assert report["status"] != "READY_FOR_HUMAN_REVIEW"
        return report["requirements"][1]

    assert assess()["reason"] == "piece_scope_required"
    wrongly_scoped.update(scope="piece", piece_id=reg["piece_id"])
    assert assess()["reason"] == "piece_not_in_verified_assembly"


def test_servo_identity_also_requires_piece_scope(tmp_path):
    from test_servo_station import prepare

    root = tmp_path / "servo"
    reg, policy, cap, _ = prepare(root, "test-run")
    _, plan, stations = setup_station(tmp_path, policy)
    stations["line"]["evidence_root"] = root
    plan.update(
        unit_id=reg["unit_id"], firmware={"mode": "exact", "value": cap["firmware"]}
    )
    saved = intake_store.save(
        stations["line"]["ledger"], cap, plan=policy, evidence_root=root
    )
    assert (
        saved["report"]["status"] == "PASS"
        and review(plan, stations)["reason"] == "piece_scope_required"
    )
    plan["requirements"][0].update(scope="piece", piece_id=reg["piece_id"])
    assert review(plan, stations)["status"] == "PASS"
