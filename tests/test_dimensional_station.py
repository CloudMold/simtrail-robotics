"""Exercise physical-identity binding with fictional originals, calibration and print evidence."""

import copy
import hashlib
import json

import pytest
from test_dimensional_evidence import make_receipt

from simtrail import cli, quality, quality_evidence
from simtrail.intake_store import history, save, show


def prepare(root, run="inspection-01", *, reuse_photo=None, **changes):
    changes.setdefault("recorded_at", "2026-01-01T10:00:00Z")
    reg, pin, acquisition = make_receipt(root, run_id=run, **changes)
    if reuse_photo:
        raw_capture = json.loads((root / acquisition).read_bytes())
        link = raw_capture["setups"][0]["placement"]
        old_bytes = reuse_photo.read_bytes()
        (root / link["ref"]).write_bytes(old_bytes)
        link["sha256"] = hashlib.sha256(old_bytes).hexdigest()
        (root / acquisition).write_text(json.dumps(raw_capture))
    registered = root / f"registration-{run}.json"
    stage = root / "station.json"
    args = ["--registration", str(registered), "--expect-registration-sha256", pin]
    assert (
        cli.main(
            [
                "dimensions",
                "station-plan",
                *args,
                "--stage",
                "receiving",
                "--out",
                str(stage),
            ]
        )
        == 0
    )
    capture = root / "capture.json"
    assert (
        cli.main(
            [
                "dimensions",
                "receive",
                *args,
                "--station-plan",
                str(stage),
                "--acquisition",
                acquisition,
                "--evidence-root",
                str(root),
                "--out",
                str(capture),
            ]
        )
        == 0
    )
    return reg, json.loads(stage.read_text()), json.loads(capture.read_text())


def test_station_dimensions_archive_retest_and_replacement(tmp_path, capsys):
    db = tmp_path / "inspections.sqlite"
    original = tmp_path / "before"
    _, plan, capture = prepare(original, measurement_offset_nm=500_000)
    key = plan["checks"][0]["id"]
    capsys.readouterr()

    def inspect(root, against=None):
        argv = [
            "intake",
            "run" if against is None else "retest",
            str(root / "capture.json"),
            "--plan",
            str(root / "station.json"),
            "--db",
            str(db),
        ]
        if against:
            argv += ["--against", against]
        code = cli.main(argv)
        output = capsys.readouterr()
        return code, output.err if code == 2 else json.loads(output.out)

    status, first = inspect(original)
    assert status == 1 and first["report"]["status"] == "FAIL"
    old = first["report"]["checks"][0]
    assert (
        old["category"] == "dimensional"
        and old["value_provenance"] == "replayed_dimensional_acquisition"
    )
    assert (
        old["measured"]["piece_id"] == "piece-1"
        and old["measured"]["lot_id"] == "lot-A"
    )
    assert first["identity"]["dimensional_pieces"][key]["piece_id"] == "piece-1"

    repaired = tmp_path / "after"
    _, second_plan, _ = prepare(
        repaired, "inspection-02", recorded_at="2026-01-02T10:00:00Z"
    )
    assert second_plan == plan
    capsys.readouterr()
    status, second = inspect(repaired, first["record_id"])
    assert status == 0 and second["comparison"]["resolved"] == [key]
    assert second["parent_id"] == first["record_id"]
    assert show(db, second["record_id"]) == second

    replacement = tmp_path / "replacement"
    prepare(
        replacement,
        "inspection-03",
        piece_id="piece-2",
        recorded_at="2026-01-03T10:00:00Z",
    )
    capsys.readouterr()
    status, problem = inspect(replacement, second["record_id"])
    assert status == 2 and "new baseline" in problem
    status, fresh = inspect(replacement)
    assert status == 0 and fresh["parent_id"] is None
    assert [
        r["dimensional_pieces"][key]["piece_id"]
        for r in history(db, capture["unit_id"])
    ] == ["piece-1", "piece-1", "piece-2"]


def test_unapproved_limits_retain_each_axis_and_invalid_originals_are_distinguished(
    tmp_path, capsys
):
    root = tmp_path / "pending"
    reg, plan, capture = prepare(root, pending_tolerance=True)
    ledger = tmp_path / "ledger.sqlite"
    initial = save(ledger, capture, plan=plan, evidence_root=root)
    row = initial["report"]["checks"][0]
    assert row["status"] == "INCONCLUSIVE" and row["evidence"]["status"] == "VERIFIED"
    measured = row["measured"]
    assert (
        measured["piece_id"] == reg["piece_id"] and measured["lot_id"] == reg["lot_id"]
    )
    assert [axis["axis"] for axis in measured["axes"]] == [
        a["axis"] for a in reg["plan"]["axes"]
    ]
    assert all(
        axis["readings"] and axis["readings"][0]["value_nm"] is not None
        for axis in measured["axes"]
    )
    assert all(axis["status"] == "INCONCLUSIVE" for axis in measured["axes"])
    command = [initial["record_id"], "--db", str(ledger), "--evidence-root", str(root)]
    assert quality_evidence.main(command) == 0
    (root / reg["plan"]["cad"]["ref"]).write_bytes(b"Changed")
    assert quality_evidence.main(command) == 3
    assert "dimensional_original_evidence_unverified: mesh" in capsys.readouterr().out
    live = quality.evaluate(plan, capture, evidence_root=root)["checks"][0]
    assert live["status"] == "INCONCLUSIVE" and live["code"] == "unverified_artifact"
    assert show(ledger, initial["record_id"]) == initial


@pytest.mark.parametrize("repackage", [False, True])
def test_dimensional_retest_requires_new_placement_and_measurement_originals(
    tmp_path, repackage
):
    from PIL import Image, PngImagePlugin

    original, repaired = tmp_path / "first", tmp_path / "reuse"
    _, plan, first = prepare(original, offset=12)
    ledger = tmp_path / "inspections.sqlite"
    saved = save(ledger, first, plan=plan, evidence_root=original)
    picture = original / "inspection-01/placement-1.png"
    old = saved["report"]["checks"][0]["evidence"]["dimensions"]
    assert len(old["placement_pixel_sha256s"]) == 2
    if repackage:
        tags = PngImagePlugin.PngInfo()
        tags.add_text("description", "Repair reinspection")
        new_picture = tmp_path / "relabelled.png"
        with Image.open(picture) as image:
            image.save(new_picture, pnginfo=tags, compress_level=0)
        assert (
            hashlib.sha256(new_picture.read_bytes()).hexdigest()
            not in old["placement_sha256s"]
        )
        picture = new_picture
    _, second_plan, second = prepare(
        repaired,
        "repeat",
        offset=12,
        reuse_photo=picture,
        recorded_at="2026-01-02T10:00:00Z",
    )
    assert plan == second_plan
    new = quality.evaluate(plan, second, evidence_root=repaired)["checks"][0][
        "evidence"
    ]["dimensions"]
    if repackage:
        assert set(old["placement_sha256s"]).isdisjoint(new["placement_sha256s"])
        assert (
            len(
                set(old["placement_pixel_sha256s"])
                & set(new["placement_pixel_sha256s"])
            )
            == 1
        )
    with pytest.raises(ValueError, match="reused a measurement or placement"):
        save(
            ledger,
            second,
            plan=second_plan,
            evidence_root=repaired,
            against=saved["record_id"],
        )


def test_dimensional_station_rejects_side_source_policy_and_operator_verdicts(tmp_path):
    root = tmp_path / "inputs"
    _, plan, form = prepare(root)
    check_id = plan["checks"][0]["id"]
    assert (
        quality.evaluate(plan, dict(form, source="synthetic"), evidence_root=root)[
            "status"
        ]
        == "INCONCLUSIVE"
    )
    for field, value in [("side", "opposite"), ("dimensional_policy_sha256", "a" * 64)]:
        other = copy.deepcopy(plan)
        other["checks"][0][field] = value
        report = quality.evaluate(
            other,
            dict(form, plan_sha256=quality.plan_digest(other)),
            evidence_root=root,
        )
        assert (
            report["status"] == "INCONCLUSIVE"
            and report["checks"][0]["evidence"]["status"] == "UNVERIFIED"
        )
    edited = copy.deepcopy(form)
    edited["observations"][check_id]["values"] = [True]
    assert (
        quality.evaluate(plan, edited, evidence_root=root)["status"] == "INCONCLUSIVE"
    )
    for change in (
        {"expected": True},
        {"source": "digital-design"},
        {"dimensional_policy_sha256": "garbage"},
    ):
        other = copy.deepcopy(plan)
        other["checks"][0].update(change)
        with pytest.raises(ValueError, match="dimensional check"):
            quality.validate_plan(other)


def test_rewrapped_alternate_approval_cannot_change_a_frozen_station_policy(tmp_path):
    from test_dimensional_evidence import document

    from simtrail.dimensional_evidence import build_dimensional

    root = tmp_path / "inputs"
    reg, plan, form = prepare(root)
    approval = reg["tolerance_approval"]
    paper = json.loads((root / approval["ref"]).read_bytes())
    paper["approved_by"] = "different-approver"
    reg["tolerance_approval"] = document(root, "alternate-approval.json", paper)
    registered = document(root, "alternate-registration.json", reg)
    raw = json.loads((root / f"acquisition-{reg['run_id']}.json").read_bytes())
    raw["registration_sha256"] = registered["sha256"]
    returned = document(root, "alternate-return.json", raw)
    index, own_report = build_dimensional(
        "alternate-registration.json",
        returned["ref"],
        evidence_root=root,
        expected_registration_sha256=registered["sha256"],
        run_id=reg["run_id"],
    )
    assert own_report["status"] == "PASS"
    check_id = plan["checks"][0]["id"]
    form["observations"][check_id]["evidence"] = document(
        root, "alternate-index.json", index
    )
    check = quality.evaluate(plan, form, evidence_root=root)["checks"][0]
    assert (
        check["status"] == "INCONCLUSIVE"
        and check["evidence"]["reason"] == "dimensional_policy_mismatch"
    )


def test_legacy_dimensional_archive_retries_and_links_to_new_measurements(
    tmp_path, monkeypatch
):
    root, repaired = tmp_path / "before", tmp_path / "after"
    db = tmp_path / "inspections.sqlite"
    _, plan, first = prepare(root, measurement_offset_nm=500_000)
    original_verifier = quality_evidence._dimensional

    def previous_verifier(*args, **kwargs):
        data = original_verifier(*args, **kwargs)
        del data["placement_pixel_sha256s"]
        return data

    with monkeypatch.context() as old_writer:
        old_writer.setattr(quality_evidence, "_dimensional", previous_verifier)
        baseline = save(db, first, plan=plan, evidence_root=root)
    assert show(db, baseline["record_id"]) == baseline
    assert save(db, first, plan=plan, evidence_root=root) == baseline
    copied_root = tmp_path / "copy"
    _, _, copied = prepare(
        copied_root,
        "copied",
        reuse_photo=root / "inspection-01/placement-1.png",
        recorded_at="2026-01-02T09:00:00Z",
    )
    with pytest.raises(ValueError, match="reused a measurement or placement"):
        save(db, copied, plan=plan, evidence_root=copied_root, against="latest")
    _, same_plan, after = prepare(
        repaired, "repair", recorded_at="2026-01-02T10:00:00Z"
    )
    restored = save(
        db, after, plan=same_plan, evidence_root=repaired, against=baseline["record_id"]
    )
    assert (
        restored["report"]["status"] == "PASS"
        and restored["parent_id"] == baseline["record_id"]
    )
    assert (
        len(
            restored["report"]["checks"][0]["evidence"]["dimensions"][
                "placement_pixel_sha256s"
            ]
        )
        == 2
    )
