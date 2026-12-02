"""Check the station contract with fictional isolated receipts. No serial port is opened."""

import copy
import json

import pytest
from test_servo_evidence import make_receipt

from simtrail import cli, quality, quality_evidence
from simtrail.intake_store import history, save, show


def prepare(root, run_id, *, edit_trace=None, **kwargs):
    root.mkdir()
    reg, pin, trace = make_receipt(root, run_id=run_id, **kwargs)
    if edit_trace:
        document = json.loads((root / trace).read_bytes())
        edit_trace(document)
        (root / trace).write_text(json.dumps(document))
    registration = [
        "--registration",
        str(root / f"reg-{run_id}.json"),
        "--expect-registration-sha256",
        pin,
    ]
    plan = root / "station.json"
    capture = root / "capture.json"
    assert cli.main(["servo", "station-plan", *registration, "--out", str(plan)]) == 0
    assert (
        cli.main(
            [
                "servo",
                "receive",
                *registration,
                "--station-plan",
                str(plan),
                "--evidence-root",
                str(root),
                "--trace",
                trace,
                "--out",
                str(capture),
            ]
        )
        == 0
    )
    return reg, json.loads(plan.read_bytes()), json.loads(capture.read_bytes()), trace


def test_isolated_cli_initial_retest_and_same_reply_fresh_query(tmp_path, capsys):
    db = tmp_path / "inspections.sqlite"

    def archive(root, result, parent=None):
        cmd = [
            "intake",
            "run" if parent is None else "retest",
            str(root / "capture.json"),
            "--plan",
            str(root / "station.json"),
            "--db",
            str(db),
        ]
        if parent:
            cmd += ["--against", parent["record_id"]]
        capsys.readouterr()
        assert cli.main(cmd) == result
        return json.loads(capsys.readouterr().out)

    first_root = tmp_path / "first"
    reg, plan, form, _ = prepare(first_root, "first", timeout=True, bus_id=None)
    assert reg["bus_id"] is None  # The final assembly bus can be unassigned.
    assert "expected_id" not in reg
    first = archive(first_root, 3)
    check = first["report"]["checks"][0]
    assert check["measured"]["expected_model_number"] == 1200
    assert (
        check["measured"]["observed_model_number"] is None
        and check["measured"]["reason"] == "no_response"
    )
    assert check["measured"]["scope"] == "individual_isolated_servo_identity"
    assert (
        check["measured"]["piece_id"] == reg["piece_id"]
        and check["measured"]["observed_id"] is None
    )

    better = tmp_path / "second"
    _, same, _, trace2 = prepare(
        better, "second", recorded_at="2026-01-02T00:00:00Z", bus_id=None
    )
    assert same == plan
    repaired = archive(better, 0, first)
    assert repaired["comparison"]["changes"] == [
        {"id": plan["checks"][0]["id"], "before": "INCONCLUSIVE", "after": "PASS"}
    ]
    repeated = tmp_path / "third"
    _, _, _, trace3 = prepare(
        repeated, "third", recorded_at="2026-01-03T00:00:00Z", bus_id=None
    )
    previous_trace = json.loads((better / trace2).read_bytes())
    fresh = json.loads((repeated / trace3).read_bytes())
    for field in ("tx_hex", "rx_hex"):
        assert [op[field] for op in previous_trace["operations"]] == [
            op[field] for op in fresh["operations"]
        ]
    assert (
        previous_trace["identity"]["acquisition_id"]
        != fresh["identity"]["acquisition_id"]
    )
    last = archive(repeated, 0, repaired)
    assert show(db, last["record_id"]) == last
    assert (
        history(db, form["unit_id"])[-1]["servo_piece"]["piece_id"] == reg["piece_id"]
    )

    recheck = [last["record_id"], "--db", str(db), "--evidence-root", str(repeated)]
    assert quality_evidence.main(recheck) == 0
    (repeated / trace3).write_text("{}")
    assert quality_evidence.main(recheck) == 3
    assert show(db, last["record_id"])["report"]["status"] == "PASS"


def test_timeout_crc_and_label_missing_are_inconclusive(tmp_path):
    def change_crc(trace):
        packet = bytearray.fromhex(trace["operations"][-1]["rx_hex"])
        packet[-1] ^= 1
        trace["operations"][-1]["rx_hex"] = packet.hex()

    def device_error(trace):
        from simtrail.servo_probe import _frame

        trace["operations"][-1]["rx_hex"] = _frame(
            trace["target_id"], bytes([0x55, 2])
        ).hex()

    def omit_tag(trace):
        trace["identity"]["tag_evidence"] = None

    for name, edit, options, reason in [
        ("silent", None, {"timeout": True}, "no_response"),
        ("checksum", change_crc, {}, "crc_mismatch"),
        ("status-error", device_error, {}, "device_status_error"),
        ("unlabeled", omit_tag, {}, "missing_specimen_label_evidence"),
    ]:
        root = tmp_path / name
        _, plan, capture, _ = prepare(root, name, edit_trace=edit, **options)
        saved = save(
            tmp_path / "history.sqlite", capture, plan=plan, evidence_root=root
        )
        check = saved["report"]["checks"][0]
        assert saved["report"]["status"] == check["status"] == "INCONCLUSIVE"
        assert (
            check["evidence"]["status"] == "VERIFIED"
            and check["measured"]["reason"] == reason
        )


def test_ledger_rejects_enrolling_the_same_servo_twice_but_allows_a_new_assembly_revision(
    tmp_path,
):
    db = tmp_path / "history.sqlite"

    def record(folder, name, **options):
        root = tmp_path / folder
        _, plan, capture, _ = prepare(root, name, **options)
        return save(db, capture, plan=plan, evidence_root=root)

    baseline = record("one", "left-1")
    first = baseline["report"]["checks"][0]["evidence"]["servo"]
    with pytest.raises(ValueError, match="another part, side or lot"):
        record("renamed", "right-1", side="right")
    with pytest.raises(ValueError, match="reused an earlier acquisition"):
        record("replay", "new-run", acquisition_id=first["acquisition_id"])
    with pytest.raises(ValueError, match="reused an earlier acquisition"):
        record(
            "other-assembly",
            "repurposed",
            unit_id="second-assembly",
            acquisition_id=first["acquisition_id"],
        )
    revised = record("revision", "right-revision", side="right", hardware_revision="B")
    assert revised["report"]["status"] == "PASS" and revised["parent_id"] is None
    assert revised["identity"]["hardware_revision"] == "B"
    # Distinct pieces may legitimately answer at the same factory address on an isolated fixture.
    other = record("other", "right-2", side="right", piece_id="specimen-b")
    assert other["report"]["status"] == "PASS"
    assert len(history(db, baseline["unit_id"])) == 3


def test_servo_bindings_and_individual_scope(tmp_path):
    root = tmp_path / "bench"
    _, plan, capture, _ = prepare(root, "r1", source="synthetic")
    r = quality.evaluate(plan, capture, evidence_root=root)
    assert (
        r["status"] == "PASS"
        and r["checks"][0]["measured"]["physical_status"] == "INCONCLUSIVE"
    )
    for change in [{"servo_policy_sha256": "a" * 64}, {"side": "opposite"}]:
        other = copy.deepcopy(plan)
        other["checks"][0].update(change)
        rejected = quality.evaluate(
            other,
            dict(capture, plan_sha256=quality.plan_digest(other)),
            evidence_root=root,
        )
        assert (
            rejected["status"] == "INCONCLUSIVE"
            and rejected["checks"][0]["evidence"]["status"] == "UNVERIFIED"
        )
    assert (
        quality.evaluate(plan, dict(capture, source="hardware"), evidence_root=root)[
            "status"
        ]
        == "INCONCLUSIVE"
    )
    forged = copy.deepcopy(capture)
    forged["observations"][plan["checks"][0]["id"]]["values"] = [True]
    assert (
        quality.evaluate(plan, forged, evidence_root=root)["status"] == "INCONCLUSIVE"
    )
    doubled = copy.deepcopy(plan)
    doubled["checks"].append(dict(plan["checks"][0], id="second", side="opposite"))
    with pytest.raises(ValueError, match="one isolated servo"):
        quality.validate_plan(doubled)


def test_same_tag_image_cannot_create_two_labeled_parts(tmp_path):
    import hashlib

    left = tmp_path / "left"
    _, plan, first, trace_ref = prepare(left, "left")
    db = tmp_path / "history.sqlite"
    save(db, first, plan=plan, evidence_root=left)
    trace = json.loads((left / trace_ref).read_bytes())
    photo = (left / trace["identity"]["tag_evidence"]["ref"]).read_bytes()
    right = tmp_path / "right"

    def shared_picture(trace):
        link = trace["identity"]["tag_evidence"]
        (right / link["ref"]).write_bytes(photo)
        link["sha256"] = hashlib.sha256(photo).hexdigest()

    _, other, second, _ = prepare(
        right,
        "right",
        edit_trace=shared_picture,
        piece_id="second-specimen",
        side="right",
    )
    assert quality.evaluate(other, second, evidence_root=right)["status"] == "PASS"
    with pytest.raises(ValueError, match="same specimen image"):
        save(db, second, plan=other, evidence_root=right)


def test_conflicting_reliable_model_numbers_require_label_review_or_separate_replacement(
    tmp_path,
):
    first_root, other_root = tmp_path / "wrong-part", tmp_path / "new-observation"
    db = tmp_path / "history.sqlite"
    reg, plan, capture, _ = prepare(first_root, "intake", actual_model_number=1190)
    first = save(db, capture, plan=plan, evidence_root=first_root)
    reading = first["report"]["checks"][0]
    assert (
        first["report"]["status"] == "FAIL"
        and reading["measured"]["reason"] == "wrong_model"
    )
    assert reading["measured"]["observed_model_number"] == 1190
    _, same_plan, contradicted, _ = prepare(
        other_root,
        "later",
        actual_model_number=1200,
        recorded_at="2026-01-02T00:00:00Z",
    )
    assert (
        quality.evaluate(same_plan, contradicted, evidence_root=other_root)["status"]
        == "PASS"
    )
    for parent in (first["record_id"], "latest", None):
        with pytest.raises(
            ValueError,
            match="Conflicting models for the same labeled servo: 1190 and 1200",
        ):
            save(
                db,
                contradicted,
                plan=same_plan,
                evidence_root=other_root,
                against=parent,
            )
    assert history(db, reg["unit_id"])[0]["status"] == "FAIL"
    assert show(db, first["record_id"]) == first
    replacement_root = tmp_path / "replacement"
    _, replacement_plan, replacement, _ = prepare(
        replacement_root,
        "replacement",
        piece_id="replacement-part",
        actual_model_number=1200,
        recorded_at="2026-01-03T00:00:00Z",
    )
    second = save(
        db, replacement, plan=replacement_plan, evidence_root=replacement_root
    )
    assert second["report"]["status"] == "PASS" and second["parent_id"] is None
    assert len(history(db, reg["unit_id"])) == 2
