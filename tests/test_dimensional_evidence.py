"""All physical labels and calibration records below are fictional software fixtures."""

import hashlib
import json
import struct
from decimal import Decimal

import pytest

from simtrail import dimensional
from simtrail import dimensional_evidence as de
from simtrail.quality_video import _png


def file_link(root, ref, raw):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def document(root, ref, obj):
    return file_link(root, ref, (json.dumps(obj, indent=2) + "\n").encode())


def make_receipt(
    root,
    *,
    run_id="receipt-1",
    source="hardware",
    offset=0,
    piece_id="piece-1",
    lot_id="lot-A",
    pending_tolerance=False,
    measurement_offset_nm=0,
    recorded_at=None,
):
    root.mkdir(parents=True, exist_ok=True)
    recorded_at = recorded_at or "2026-07-01T12:00:00+00:00"
    cad = file_link(
        root,
        "cube.stl",
        bytes(80)
        + struct.pack("<I12fH", 1, *([0] * 3 + [0, 0, 0, 10, 0, 0, 0, 10, 10]), 0),
    )
    scale = {k: "1" for k in "xyz"}
    plan = {
        "schema": dimensional.PLAN,
        "profile": "bench",
        "part_id": "foot",
        "side": "left",
        "hardware_revision": "A",
        "fixture_id": "jig",
        "fixture_revision": "1",
        "source": source,
        "instrument_id": "gauge-1",
        "uncertainty_nm": 1000,
        "cad": {**cad, "unit": "mm", "axis_scale": scale},
        "axes": [
            {
                "axis": k,
                "lower_nm": 9_900_000,
                "upper_nm": 10_100_000,
                "min_setups": 2,
                "basis": "Fixture drawing revision 1",
            }
            for k in "xyz"
        ],
    }
    unit = "assembly-A"
    process = {
        "schema": "simtrail.dimensional-dispatch/1",
        "unit_id": unit,
        "piece_id": piece_id,
        "lot_id": lot_id,
        "part_id": "foot",
        "side": "left",
        "hardware_revision": "A",
        "cad_sha256": cad["sha256"],
        "unit": "mm",
        "axis_scale": scale,
        "artifact": file_link(
            root,
            f"dispatch-{piece_id}-{lot_id}.txt",
            f"Fixture job for {piece_id} {lot_id}".encode(),
        ),
    }
    tol = {
        "schema": "simtrail.dimensional-tolerance/1",
        "plan_sha256": dimensional.plan_digest(plan),
        "approved_by": "fixture-author",
        "artifact": file_link(
            root, "drawing.txt", b"Fixture-only approved drawing with limits."
        ),
    }
    cal = {
        "schema": "simtrail.dimensional-calibration/1",
        "instrument_id": "gauge-1",
        "fixture_id": "jig",
        "fixture_revision": "1",
        "uncertainty_nm": 1000,
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_until": "2027-12-31T23:59:59Z",
        "artifact": file_link(
            root, "certificate.txt", b"Fictional calibration for this test."
        ),
    }
    reg = {
        "schema": de.REGISTRATION_SCHEMA,
        "run_id": run_id,
        "unit_id": unit,
        "piece_id": piece_id,
        "lot_id": lot_id,
        "plan": plan,
        "dispatch": document(root, f"dispatch-{piece_id}-{lot_id}.json", process),
        "tolerance_approval": None
        if pending_tolerance
        else document(root, "tolerance.json", tol),
        "calibration": document(root, "calibration.json", cal),
    }
    pin = document(root, f"registration-{run_id}.json", reg)["sha256"]
    c = dimensional.template(plan)
    c.update(
        unit_id=unit,
        piece_id=piece_id,
        lot_id=lot_id,
        run_id=run_id,
        recorded_at=recorded_at,
    )
    poses = []
    for j, sid in enumerate(("placement-1", "placement-2")):
        pixels = hashlib.sha256(f"{run_id}-{offset}-{j}".encode()).digest()
        poses.append(
            {
                "setup_id": sid,
                "placement": file_link(root, f"{run_id}/{sid}.png", _png(8, 4, pixels)),
            }
        )
        for axis in "xyz":
            value = Decimal(10_000_000 + measurement_offset_nm) / 1_000_000
            c["readings"].append(
                {
                    "axis": axis,
                    "setup_id": sid,
                    "reading_id": f"{sid}-{axis}",
                    "value": format(value, "f"),
                    "unit": "mm",
                }
            )
    envelope = {
        "schema": de.ACQUISITION_SCHEMA,
        "capture": c,
        "registration_sha256": pin,
        "lot_id": lot_id,
        "operator_id": "test operator",
        "method": "operator_worksheet",
        "recorded_at": recorded_at,
        "setups": poses,
    }
    ref = f"acquisition-{run_id}.json"
    document(root, ref, envelope)
    return reg, pin, ref


def run(root, reg, pin, ref):
    return de.build_dimensional(
        f"registration-{reg['run_id']}.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )


def freeze(root, index, ref="archive/index.json"):
    link = document(root, ref, index)
    return {
        "index_ref": ref,
        "expected_index_sha256": link["sha256"],
        "evidence_root": root,
    }


def test_actual_stl_is_audited_without_a_received_part(tmp_path):
    reg, pin, _ = make_receipt(tmp_path)
    plain = de.reference(reg["plan"], evidence_root=tmp_path)
    assert plain["unit_id"] is None and plain["recorded_at"] is None
    assert plain["axes"][1]["design_span_nm"] == 10_000_000
    idx, r = run(tmp_path, reg, pin, None)
    assert (
        r["evidence_integrity"] == "VERIFIED"
        and r["evidence"]["acquisition"]["status"] == "MISSING"
    )
    assert r["physical_status"] == "INCONCLUSIVE" and r["axes"][2]["readings"] == []
    assert de.replay_dimensional(**freeze(tmp_path, idx)) == r


def test_receipt_replays_exact_local_files_and_returns_neutral_piece_identity(tmp_path):
    reg, pin, ref = make_receipt(tmp_path)
    idx, r = run(tmp_path, reg, pin, ref)
    assert r["status"] == r["physical_status"] == "PASS"
    assert r["unit_id"] == reg["unit_id"] and r["piece_id"] == reg["piece_id"]
    assert len(r["placement_sha256s"]) == 2
    args = freeze(tmp_path, idx)
    assert de.replay_dimensional(**args, expected_registration_sha256=pin) == r
    with pytest.raises(ValueError, match="external"):
        de.replay_dimensional(**args, expected_registration_sha256="f" * 64)
    (tmp_path / ref).unlink()
    current = de.replay_dimensional(**args)
    assert (
        current["evidence_integrity"] == "UNVERIFIED"
        and current["status"] == current["physical_status"] == "INCONCLUSIVE"
    )
    assert current["evidence"]["acquisition"]["ref"] == ref
    assert (
        current["axes"][0]["design_span_nm"] == 10_000_000
        and not current["axes"][0]["readings"]
    )


@pytest.mark.parametrize(
    "what", ["dispatch", "tolerance_approval", "calibration", "placement", "mesh"]
)
def test_loss_of_registered_artifact_blocks_physical_verdict_while_retaining_readings(
    tmp_path, what
):
    reg, pin, ref = make_receipt(tmp_path)
    idx, first = run(tmp_path, reg, pin, ref)
    args = freeze(tmp_path, idx)
    if what == "mesh":
        (tmp_path / "cube.stl").write_bytes(b"not STL")
    elif what == "placement":
        (tmp_path / reg["run_id"] / "placement-1.png").unlink()
    else:
        doc = json.loads((tmp_path / reg[what]["ref"]).read_bytes())
        (tmp_path / doc["artifact"]["ref"]).write_bytes(b"substituted source")
    latest = de.replay_dimensional(**args)
    assert first["physical_status"] == "PASS"
    assert latest["status"] == latest["physical_status"] == "INCONCLUSIVE"
    assert latest["evidence_integrity"] == "UNVERIFIED"
    assert len(latest["axes"][1]["readings"]) == 2


def test_bad_extra_attachment_cannot_leave_one_green_physical_status(tmp_path):
    reg, pin, ref = make_receipt(tmp_path)
    data = json.loads((tmp_path / ref).read_bytes())
    data["setups"].append(
        {"setup_id": "orphan", "placement": {"ref": "absent.png", "sha256": "2" * 64}}
    )
    document(tmp_path, ref, data)
    _, r = run(tmp_path, reg, pin, ref)
    assert r["status"] == r["physical_status"] == "INCONCLUSIVE"
    assert r["evidence"]["setups"]["orphan"]["ref"] == "absent.png"


def test_pending_tolerance_and_synthetic_parts_remain_separate(tmp_path):
    reg, pin, ref = make_receipt(tmp_path, pending_tolerance=True)
    _, r = run(tmp_path, reg, pin, ref)
    assert (
        r["evidence"]["tolerance_approval"]["status"] == "MISSING"
        and r["evidence_integrity"] == "VERIFIED"
    )
    assert r["status"] == "INCONCLUSIVE" and len(r["axes"][2]["readings"]) == 2
    reg, pin, ref = make_receipt(tmp_path, source="synthetic")
    _, r = run(tmp_path, reg, pin, ref)
    assert r["status"] == "PASS" and r["physical_status"] == "INCONCLUSIVE"


def test_identical_geometry_does_not_allow_wrong_side_or_piece(tmp_path):
    reg, pin, ref = make_receipt(tmp_path)
    data = json.loads((tmp_path / ref).read_bytes())
    for key in ("side", "piece_id", "lot_id"):
        original = data["capture"][key]
        data["capture"][key] = "other"
        document(tmp_path, ref, data)
        _, r = run(tmp_path, reg, pin, ref)
        assert r["evidence_integrity"] == "UNVERIFIED" and r["status"] == "INCONCLUSIVE"
        assert not r["axes"][0]["readings"]
        data["capture"][key] = original


def test_expired_calibration_or_reused_placement_cannot_claim_independent_repeats(
    tmp_path,
):
    reg, pin, ref = make_receipt(tmp_path, recorded_at="2028-01-01T00:00:00Z")
    _, r = run(tmp_path, reg, pin, ref)
    assert r["evidence"]["calibration"]["status"] == "UNVERIFIED"
    reg, pin, ref = make_receipt(tmp_path)
    data = json.loads((tmp_path / ref).read_bytes())
    data["setups"][1]["placement"] = data["setups"][0]["placement"]
    document(tmp_path, ref, data)
    _, r = run(tmp_path, reg, pin, ref)
    assert r["status"] == "INCONCLUSIVE" and not r["placement_sha256s"]


def test_plan_side_swaps_and_escape_attempts_do_not_verify(tmp_path):
    root = tmp_path / "evidence"
    reg, _, _ = make_receipt(root)
    reg["plan"]["side"] = "right"
    pin = document(root, "registration-receipt-1.json", reg)["sha256"]
    _, r = run(root, reg, pin, None)
    assert (
        r["evidence"]["dispatch"]["status"] == "UNVERIFIED"
        and r["evidence"]["tolerance_approval"]["status"] == "UNVERIFIED"
    )
    original = root / "cube.stl"
    external = tmp_path / "cube.stl"
    original.rename(external)
    original.symlink_to(external)
    assert (
        de.reference(reg["plan"], evidence_root=root)["evidence"]["mesh"]["status"]
        == "UNVERIFIED"
    )


def test_station_policy_excludes_only_run_identity(tmp_path):
    reg, _, _ = make_receipt(tmp_path)
    sig = de.station_policy_digest(reg)
    assert sig == de.station_policy_digest({**reg, "run_id": "another"})
    assert sig != de.station_policy_digest({**reg, "piece_id": "another"})
    assert sig != de.station_policy_digest({**reg, "calibration": None})


def test_operator_cannot_claim_instrument_export_without_matching_raw(tmp_path):
    reg, pin, ref = make_receipt(tmp_path)
    doc = json.loads((tmp_path / ref).read_bytes())
    doc["method"] = "instrument_export"
    keys = (
        "unit_id",
        "piece_id",
        "lot_id",
        "run_id",
        "instrument_id",
        "recorded_at",
        "part_id",
        "side",
        "source",
        "readings",
    )
    original = {
        "schema": "simtrail.dimensional-instrument-export/1",
        **{k: doc["capture"][k] for k in keys},
    }
    doc["instrument_export"] = document(tmp_path, "instrument.json", original)
    document(tmp_path, ref, doc)
    idx, r = run(tmp_path, reg, pin, ref)
    assert r["physical_status"] == "PASS"
    (tmp_path / "instrument.json").unlink()
    latest = de.replay_dimensional(**freeze(tmp_path, idx))
    assert (
        latest["evidence_integrity"] == "UNVERIFIED"
        and latest["physical_status"] == "INCONCLUSIVE"
    )


def test_reencoded_placement_with_changed_metadata_is_still_same_setup(tmp_path):
    from PIL import Image, PngImagePlugin

    reg, pin, ref = make_receipt(tmp_path)
    data = json.loads((tmp_path / ref).read_bytes())
    first, second = [entry["placement"] for entry in data["setups"]]
    tags = PngImagePlugin.PngInfo()
    tags.add_text("note", "another setup label")
    with Image.open(tmp_path / first["ref"]) as im:
        im.save(tmp_path / second["ref"], pnginfo=tags, compress_level=0)
    second["sha256"] = hashlib.sha256(
        (tmp_path / second["ref"]).read_bytes()
    ).hexdigest()
    assert first["sha256"] != second["sha256"]
    document(tmp_path, ref, data)
    _, report = run(tmp_path, reg, pin, ref)
    assert report["status"] == report["physical_status"] == "INCONCLUSIVE"
    assert not report["placement_pixel_sha256s"]


def test_jpeg_pixels_and_corrupt_or_oversized_images(tmp_path, monkeypatch):
    from PIL import Image

    reg, pin, ref = make_receipt(tmp_path)
    data = json.loads((tmp_path / ref).read_bytes())
    first = data["setups"][0]["placement"]
    with Image.open(tmp_path / first["ref"]) as im:
        im.convert("RGB").save(tmp_path / "photo.jpg")
    jpeg = (tmp_path / "photo.jpg").read_bytes()
    data["setups"][0]["placement"] = file_link(tmp_path, "photo.jpg", jpeg)
    document(tmp_path, ref, data)
    _, report = run(tmp_path, reg, pin, ref)
    assert report["physical_status"] == "PASS"
    monkeypatch.setattr(de, "MAX_PLACEMENT_PIXELS", 30)
    assert run(tmp_path, reg, pin, ref)[1]["status"] == "INCONCLUSIVE"
    monkeypatch.setattr(de, "MAX_PLACEMENT_PIXELS", 32_000_000)
    data["setups"][0]["placement"] = file_link(
        tmp_path, "photo.jpg", b"\xff\xd8\xffJPEG\xff\xd9"
    )
    document(tmp_path, ref, data)
    _, report = run(tmp_path, reg, pin, ref)
    assert report["evidence"]["setups"]["placement-1"]["status"] == "UNVERIFIED"
    assert report["status"] == "INCONCLUSIVE"
