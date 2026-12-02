"""A documented part in one assembly slot needs its own mounted-label evidence."""

import hashlib
import io
import json
from copy import deepcopy

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from simtrail import as_built


def put(root, name, obj):
    raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    (root / name).write_bytes(raw)
    return {"ref": name, "sha256": hashlib.sha256(raw).hexdigest()}


def image(root, name, color, metadata=""):
    data = io.BytesIO()
    info = PngInfo()
    info.add_text("synthetic test", metadata)
    Image.new("RGB", (8, 6), color).save(data, format="PNG", pnginfo=info)
    return put(root, name, data.getvalue())


@pytest.fixture
def station(tmp_path):
    coords = [
        {
            "slot_id": "top",
            "part_id": "bracket",
            "side": "top",
            "piece_id": "A",
            "lot_id": None,
        },
        {
            "slot_id": "bottom",
            "part_id": "bracket",
            "side": "bottom",
            "piece_id": None,
            "lot_id": "batch2",
        },
    ]
    design = {
        "schema": as_built.CONFIG,
        "model": "fictional assembly",
        "hardware_revision": "design-r2",
        "configuration": "two mounts",
        "slots": coords,
    }
    cfg = put(tmp_path, "bom.json", design)
    observed = deepcopy(coords)
    observed[0].update(
        lot_id="batch1", installed_photo=image(tmp_path, "position1.png", "green")
    )
    observed[1].update(
        piece_id="B", installed_photo=image(tmp_path, "position2.png", "blue")
    )
    doc = {
        "schema": as_built.INSTALLATION,
        **{k: design[k] for k in as_built.ASSEMBLY},
        "configuration_document": cfg,
        "source": "synthetic",
        "unit_id": "demo-01",
        "run_id": "run-A",
        "operator_id": "demo operator",
        "firmware": "r1",
        "recorded_at": "2026-01-01T10:00:00Z",
        "inspection_complete": True,
        "assembly_label": image(tmp_path, "assembly.png", "red"),
        "placements": observed,
    }

    def recheck(**overrides):
        link = put(tmp_path, "installation.json", doc)
        args = {
            "expected_config_sha256": cfg["sha256"],
            "expected_installation_sha256": link["sha256"],
            "expected_run_id": "run-A",
            "expected_unit_id": "demo-01",
            "expected_source": "synthetic",
            "evidence_root": tmp_path,
            **overrides,
        }
        return as_built.replay(link["ref"], **args)

    return cfg, doc, recheck


def reasons(result):
    return {r["reason"] for r in result["issues"]} | {
        r["reason"] for s in result["slots"] for r in s["issues"]
    }


def test_selected_frozen_config_and_mounted_images_are_reopened(station, tmp_path):
    cfg, _, replay = station
    report = replay()
    assert report["status"] == "PASS"
    assert report["release_status"] == "INCONCLUSIVE"
    assert (
        report["installed_piece_ids"] == ["A", "B"] and report["source"] == "synthetic"
    )
    assert report["configuration_sha256"] == cfg["sha256"]
    assert (
        report["installation_sha256"]
        == hashlib.sha256((tmp_path / "installation.json").read_bytes()).hexdigest()
    )
    # The returned inspection remains pinned while a lower-level mounted-label photo changes.
    (tmp_path / "position1.png").write_bytes((tmp_path / "position2.png").read_bytes())
    actual = replay()
    assert actual["status"] == "INCONCLUSIVE"
    assert [r["status"] for r in actual["slots"]] == ["INCONCLUSIVE", "PASS"]
    assert actual["installed_piece_ids"] == ["B"]
    with pytest.raises(ValueError, match="configuration"):
        replay(expected_config_sha256="f" * 64)
    (tmp_path / "bom.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="digest"):
        replay()


@pytest.mark.parametrize(
    "field,value",
    [("side", "bottom"), ("part_id", "motor"), ("piece_id", "rejected-A")],
)
def test_corroborated_wrong_component_fails_and_missing_photo_holds(
    station, field, value
):
    _, doc, replay = station
    p = doc["placements"][0]
    p[field] = value
    r = replay()
    assert r["status"] == "FAIL" and r["reason"] == "installed_piece_mismatch"
    assert r["slots"][0]["issues"][0]["fields"] == [field]
    p["installed_photo"] = None
    r = replay()
    assert r["status"] == "INCONCLUSIVE" and "installed_piece_mismatch" not in reasons(
        r
    )


def test_missing_piece_does_not_disappear_from_frozen_slots(station, tmp_path):
    cfg, doc, replay = station
    doc["placements"].pop()
    r = replay()
    assert r["status"] == "INCONCLUSIVE" and len(r["slots"]) == 2
    assert r["slots"][1]["issues"][0]["reason"] == "missing_installation_slot"
    pending = as_built.evaluate(
        cfg["ref"], expected_config_sha256=cfg["sha256"], evidence_root=tmp_path
    )
    assert pending["reason"] == "missing_installation" and len(pending["slots"]) == 2
    assert pending["unit_id"] is None and pending["installed_piece_ids"] == []


def test_duplicate_piece_and_reencoded_same_photo_do_not_prove_two_installations(
    station, tmp_path
):
    _, doc, replay = station
    doc["placements"][1]["piece_id"] = "A"
    assert reasons(replay()) == {"reused_piece"}
    doc["placements"][1]["piece_id"] = "B"
    new = image(tmp_path, "reencoded.png", "green", "changed metadata")
    assert new["sha256"] != doc["placements"][0]["installed_photo"]["sha256"]
    doc["placements"][1]["installed_photo"] = new
    r = replay()
    assert r["status"] == "INCONCLUSIVE" and reasons(r) == {"reused_installation_photo"}
    assert r["installed_piece_ids"] == []


def test_wrong_record_source_unit_run_or_assembly_label_is_inconclusive(station):
    _, doc, replay = station
    for opts in [
        {"expected_unit_id": "not-01"},
        {"expected_run_id": "another"},
        {"expected_source": "hardware"},
    ]:
        r = replay(**opts)
        assert r["status"] == "INCONCLUSIVE" and not r["installed_piece_ids"]
    doc["assembly_label"] = doc["placements"][1]["installed_photo"]
    assert "assembly_label_reused_as_installation_photo" in reasons(replay())
    doc["assembly_label"] = None
    assert "assembly_label_unverified" in reasons(replay())


def test_unexpected_positively_recorded_slot_is_distinct_from_unknown_observation(
    station, tmp_path
):
    _, doc, replay = station
    entry = {
        **doc["placements"][0],
        "slot_id": "extra",
        "piece_id": "C",
        "installed_photo": None,
    }
    doc["placements"].append(entry)
    assert replay()["status"] == "INCONCLUSIVE"
    entry["installed_photo"] = image(tmp_path, "extra.png", "yellow")
    assert replay()["reason"] == "unexpected_installed_slot"


def test_plain_station_boolean_cannot_identify_the_configuration(tmp_path, station):
    cfg, _, _ = station
    fake = put(tmp_path, "plain.json", {"inspection_complete": True, "result": "PASS"})
    with pytest.raises(ValueError, match="installation record"):
        as_built.replay(
            fake["ref"],
            expected_installation_sha256=fake["sha256"],
            expected_config_sha256=cfg["sha256"],
            evidence_root=tmp_path,
            expected_unit_id="demo-01",
            expected_run_id="run-A",
        )


def frame(root, name, colors=("red", "green", "blue"), note=""):
    canvas = Image.new("RGB", (24, 6))
    for x, color in enumerate(colors):
        canvas.paste(color, (x * 8, 0, x * 8 + 8, 6))
    info = PngInfo()
    info.add_text("test", note)
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", pnginfo=info)
    return put(root, name, buffer.getvalue())


def test_one_frame_can_identify_assembly_and_two_distinct_mounted_labels(
    station, tmp_path
):
    _, doc, replay = station
    one = frame(tmp_path, "all.png")
    for i, placement in enumerate(doc["placements"], 1):
        placement["installed_photo"] = {**one, "region": [8 * i, 0, 8, 6]}
    doc["assembly_label"] = {**one, "region": [0, 0, 8, 6]}
    report = replay()
    assert report["status"] == "PASS" and report["installed_piece_ids"] == ["A", "B"]
    images = [
        report["assembly_label"],
        *[row["installed_photo"] for row in report["slots"]],
    ]
    assert all(photo["sha256"] == one["sha256"] for photo in images)
    assert len({photo["region_pixel_sha256"] for photo in images}) == 3
    assert [photo["region"][0] for photo in images] == [0, 8, 16]


@pytest.mark.parametrize(
    "region", [[0, 0, 0, 6], [-1, 0, 8, 6], [20, 0, 10, 6], [True, 0, 8, 6], None]
)
def test_invalid_region_holds_its_slot(station, tmp_path, region):
    _, doc, replay = station
    doc["placements"][0]["installed_photo"] = {
        **frame(tmp_path, "all.png"),
        "region": region,
    }
    result = replay()
    assert result["status"] == "INCONCLUSIVE"
    assert result["slots"][0]["installed_photo"]["status"] == "UNVERIFIED"
    assert result["slots"][0]["installed_photo"]["region"] == region
    assert (
        result["slots"][0]["installed_photo"]["sha256"]
        == doc["placements"][0]["installed_photo"]["sha256"]
    )
    assert result["slots"][1]["status"] == "PASS"


@pytest.mark.parametrize(
    "case", ["overlap", "full", "copied_pixels", "separate_crop_file"]
)
def test_shared_overlap_or_repeated_pixels_cannot_prove_two_slots(
    station, tmp_path, case
):
    _, doc, replay = station
    colors = (
        ("red", "green", "green")
        if case == "copied_pixels"
        else ("red", "green", "blue")
    )
    one = frame(tmp_path, "first.png", colors)
    other = frame(tmp_path, "other.png", colors, "re-encoded")
    assert one["sha256"] != other["sha256"]
    a = {**one, "region": [8, 0, 8, 6]}
    b = {**other, "region": [16, 0, 8, 6]}
    if case == "overlap":
        b["region"] = [15, 0, 8, 6]
    if case == "full":
        b = other
    if case == "separate_crop_file":
        b = image(tmp_path, "standalone-crop.png", "green")
    doc["placements"][0]["installed_photo"] = a
    doc["placements"][1]["installed_photo"] = b
    r = replay()
    assert reasons(r) == {"reused_installation_photo"}
    assert r["installed_piece_ids"] == []


def test_verified_wrong_configuration_keeps_observed_and_frozen_values(station):
    _, doc, replay = station
    doc["hardware_revision"] = "field-r3"
    actual = replay()
    assert (
        actual["status"] == "FAIL"
        and actual["reason"] == "recorded_configuration_mismatch"
    )
    assert actual["hardware_revision"] == "field-r3"
    assert actual["expected_configuration"]["hardware_revision"] == "design-r2"


def test_sixty_four_installed_labels_share_one_overview_photo(station, tmp_path):
    cfg, doc, _ = station
    design = json.loads((tmp_path / cfg["ref"]).read_bytes())
    slots = [
        {
            "slot_id": f"bay-{i}",
            "part_id": "clip",
            "side": "mount",
            "piece_id": None,
            "lot_id": None,
        }
        for i in range(64)
    ]
    design["slots"] = slots
    config = put(tmp_path, "large-bom.json", design)
    canvas = Image.new("RGB", (65 * 8, 8))
    for i in range(65):
        canvas.paste((i, 2 * i, 3 * i), (8 * i, 0, 8 * i + 8, 8))
    blob = io.BytesIO()
    canvas.save(blob, format="PNG")
    photo = put(tmp_path, "overview.png", blob.getvalue())
    doc.update(
        configuration_document=config,
        assembly_label={**photo, "region": [0, 0, 8, 8]},
        placements=[
            {
                **s,
                "piece_id": s["slot_id"] + "-piece",
                "lot_id": "demo-lot",
                "installed_photo": {**photo, "region": [8 * (i + 1), 0, 8, 8]},
            }
            for i, s in enumerate(slots)
        ],
    )
    record = put(tmp_path, "installed.json", doc)
    r = as_built.evaluate(
        config["ref"],
        record["ref"],
        expected_config_sha256=config["sha256"],
        expected_installation_sha256=record["sha256"],
        expected_source="synthetic",
        evidence_root=tmp_path,
        expected_unit_id=doc["unit_id"],
        expected_run_id=doc["run_id"],
    )
    assert r["status"] == "PASS" and len(r["installed_piece_ids"]) == 64
