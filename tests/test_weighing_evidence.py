"""All 'hardware' coordinates, photographs and readings here are software test fixtures."""

import csv
import hashlib
import io
import json
from uuid import UUID

import pytest

from simtrail import weighing
from simtrail import weighing_evidence as ev
from simtrail.quality_video import _png


def put(root, ref, value):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        value
        if isinstance(value, bytes)
        else (json.dumps(value, indent=2) + "\n").encode()
    )
    path.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def csv_bytes(fields, rows):
    buff = io.StringIO()
    writer = csv.DictWriter(buff, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return buff.getvalue().encode()


def make_station(
    root,
    *,
    run_id="r1",
    source="hardware",
    case="pass",
    acquisition_id=None,
    unit_id="unit-1",
    firmware="v1",
    hardware_revision="A",
    model="testbot",
    configuration="base",
    recorded_at="2026-01-01T00:00:00Z",
    fmt="csv",
):
    points = [
        (-100000, -100000),
        (100000, -100000),
        (100000, 100000),
        (-100000, 100000),
    ]
    supports = [
        {
            "id": f"scale-{i}",
            "x_um": x,
            "y_um": y,
            "xy_error_um": 10,
            "net_error_mg": 10,
            "zero_limit_mg": 2,
        }
        for i, (x, y) in enumerate(points)
    ]
    reg = {
        "schema": weighing.REGISTRATION,
        "source": source,
        "profile": "weighing",
        "model": model,
        "configuration": configuration,
        "hardware_revision": hardware_revision,
        "firmware": firmware,
        "fixture_id": "platform",
        "fixture_revision": "1",
        "frame_id": "deck-A",
        "unit_id": unit_id,
        "run_id": run_id,
        "supports": supports,
        "criteria": {
            k: {"use": "required", "lower": x, "upper": y}
            for k, x, y in [
                ("mass_mg", 390000, 410000),
                ("cop_x_um", -1000, 1000),
                ("cop_y_um", -1000, 1000),
                ("margin_um", 45000, None),
            ]
        },
        "pose_id": "stationary",
        "payload_id": "unloaded",
        "battery_id": "test-battery",
        "min_setups": 2,
        "max_phase_span_ns": 1000,
        "instruments": {s["id"]: f"bench-{i}" for i, s in enumerate(supports)},
        "qualification": None,
    }

    def proof(name):
        return put(
            root, f"proofs/{name}.txt", f"Fictional test evidence for {name}.".encode()
        )

    q = {
        "schema": "simtrail.weighing-qualification/1",
        "method_policy_sha256": ev.method_policy_digest(reg),
        "approved_by": "test-operator",
        "coordinates": proof("coordinates"),
        "calibrations": {
            sid: {
                "instrument_id": i,
                "valid_from": "2025-01-01T00:00:00Z",
                "valid_until": "2027-12-31T00:00:00Z",
                "certificate": proof(i),
            }
            for sid, i in reg["instruments"].items()
        },
        "criteria": {k: proof(k) for k in reg["criteria"]},
        "footprint_method": proof("contact-method"),
    }
    reg["qualification"] = put(root, "qualified-method.json", q)
    pin = put(root, f"reg-{run_id}.json", reg)["sha256"]
    aid = acquisition_id or str(
        UUID(bytes=hashlib.sha256((unit_id + run_id).encode()).digest()[:16], version=4)
    )
    setups = []
    rows = []
    polygon = [[-50000, -50000], [50000, -50000], [50000, 50000], [-50000, 50000]]
    for n, sid in enumerate(("first", "repeat")):
        context = {
            "registration_sha256": pin,
            "acquisition_id": aid,
            "setup_id": sid,
            "unit_id": unit_id,
            "run_id": run_id,
            "frame_id": reg["frame_id"],
            **{k: reg[k] for k in ev.STATE},
        }
        stem = f"{run_id}/{sid}"
        img = put(
            root,
            f"{stem}/photo.png",
            _png(8, 4, hashlib.sha256(stem.encode()).digest()),
        )
        conditions = {
            "schema": "simtrail.weighing-conditions/1",
            **context,
            "checks": {
                k: {"observed": True, "artifact": proof(f"{run_id}-{sid}-{k}")}
                for k in ev.CONDITIONS
            },
        }
        condition_link = put(root, f"{stem}/conditions.json", conditions)
        fp_csv = "acquisition_id,setup_id,x_um,y_um\n" + "".join(
            f"{aid},{sid},{x},{y}\n" for x, y in polygon
        )
        foot = {
            "schema": "simtrail.weighing-footprint/1",
            **context,
            "kind": "measured",
            "method": "digitised pressure film",
            "method_sha256": q["footprint_method"]["sha256"],
            "vertices_um": polygon,
            "vertex_error_um": 25,
            "artifact": put(root, f"{stem}/contacts.csv", fp_csv.encode()),
        }
        foot_link = (
            put(root, f"{stem}/foot.json", foot) if case != "missing_contact" else None
        )
        setups.append(
            {
                "setup_id": sid,
                "placement": img,
                "conditions": condition_link,
                "footprint": foot_link,
            }
        )
        for phase_index, phase in enumerate(ev.PHASES):
            for j, s in enumerate(supports):
                if (
                    case == "missing_phase"
                    and phase == "zero_after"
                    and s["id"] == "scale-0"
                ):
                    continue
                rows.append(
                    {
                        "acquisition_id": aid,
                        "run_id": run_id,
                        "unit_id": unit_id,
                        "setup_id": sid,
                        "phase": phase,
                        "support_id": s["id"],
                        "instrument_id": reg["instruments"][s["id"]],
                        "t_ns": n * 100000 + phase_index * 10000 + j * 100,
                        "value": "120100"
                        if case == "mass_fail" and phase == "loaded"
                        else "100100"
                        if phase == "loaded"
                        else "100",
                        "unit": "mg",
                    }
                )
    raw = put(
        root,
        f"{run_id}/readings.{fmt}",
        csv_bytes(ev.csv_header(), rows) if fmt == "csv" else rows,
    )
    cap = {
        "schema": ev.ACQUISITION_SCHEMA,
        **{k: reg[k] for k in (*weighing.IDENTITY, *ev.STATE)},
        "registration_sha256": pin,
        "acquisition_id": aid,
        "operator_id": "test operator",
        "recorded_at": recorded_at,
        "format": fmt,
        "raw": raw,
        "setups": setups,
        "recording_method": "operator_transcription",
    }
    acq_ref = f"{run_id}/receipt.json"
    put(root, acq_ref, cap)
    return reg, pin, acq_ref


def build(root, reg, pin, ref):
    return ev.build_weighing(
        f"reg-{reg['run_id']}.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )


def replay(root, idx):
    link = put(root, "records/index.json", idx)
    return ev.replay_weighing(
        link["ref"], expected_index_sha256=link["sha256"], evidence_root=root
    )


@pytest.mark.parametrize("fmt", ["csv", "json"])
@pytest.mark.parametrize(
    "case,mass,margin",
    [
        ("pass", "PASS", "PASS"),
        ("mass_fail", "FAIL", "PASS"),
        ("missing_contact", "PASS", "INCONCLUSIVE"),
        ("missing_phase", "INCONCLUSIVE", "INCONCLUSIVE"),
    ],
)
def test_phases_and_independent_footprint_replay(tmp_path, fmt, case, mass, margin):
    reg, pin, ref = make_station(tmp_path, case=case, fmt=fmt)
    idx, r = build(tmp_path, reg, pin, ref)
    assert (
        r["criteria"]["mass_mg"]["physical_status"] == mass
        and r["criteria"]["margin_um"]["physical_status"] == margin
    ), r
    assert r["setups"][0]["phase_spans_ns"]["loaded"] == 300
    assert r["recording_method"] == "operator_transcription"
    if case == "pass":
        assert r["setups"][0]["report"]["mass"]["value_mg"] == 400000
    assert replay(tmp_path, idx) == r


def test_absent_or_changed_contact_original_does_not_remove_mass_evidence(tmp_path):
    reg, pin, ref = make_station(tmp_path)
    idx, good = build(tmp_path, reg, pin, ref)
    assert good["status"] == "PASS"
    path = tmp_path / "r1/first/contacts.csv"
    path.write_text("wrong geometry")
    r = replay(tmp_path, idx)
    assert r["criteria"]["margin_um"]["evidence_integrity"] == "UNVERIFIED"
    assert (
        r["criteria"]["mass_mg"]["physical_status"] == "PASS"
        and r["criteria"]["cop_x_um"]["physical_status"] == "PASS"
    )
    assert r["setups"][0]["report"]["mass"]["value_mg"] == 400000
    (tmp_path / "r1/readings.csv").unlink()
    r = replay(tmp_path, idx)
    assert all(
        x["evidence_integrity"] == "UNVERIFIED" and x["status"] == "INCONCLUSIVE"
        for x in r["criteria"].values()
    )


@pytest.mark.parametrize(
    "kind",
    [
        "wrong_unit",
        "wrong_instrument",
        "duplicate",
        "reused_image",
        "cad",
        "phase_span",
        "time_overlap",
        "unit_changed",
    ],
)
def test_unqualified_measurements_do_not_turn_green(tmp_path, kind):
    reg, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    readings = json.loads((tmp_path / cap["raw"]["ref"]).read_bytes())
    if kind == "wrong_unit":
        readings[0]["unit_id"] = "another"
    elif kind == "wrong_instrument":
        readings[0]["instrument_id"] = "wrong"
    elif kind == "duplicate":
        readings.append(dict(readings[0]))
    elif kind == "reused_image":
        cap["setups"][1]["placement"] = cap["setups"][0]["placement"]
    elif kind == "cad":
        sch = cap["setups"][0]["footprint"]
        d = json.loads((tmp_path / sch["ref"]).read_text())
        d["kind"] = "cad-reference"
        cap["setups"][0]["footprint"] = put(tmp_path, sch["ref"], d)
    elif kind == "phase_span":
        readings[0]["t_ns"] += 3000
    elif kind == "time_overlap":
        for r in readings:
            if r["setup_id"] == "repeat":
                r["t_ns"] -= 100000
    elif kind == "unit_changed":
        readings[0].update(value="0.1", unit="g")
    cap["raw"] = put(tmp_path, cap["raw"]["ref"], readings)
    put(tmp_path, ref, cap)
    _, r = build(tmp_path, reg, pin, ref)
    key = "margin_um" if kind == "cad" else "mass_mg"
    assert r["criteria"][key]["physical_status"] == "INCONCLUSIVE"


def test_absent_setup_keeps_all_requirements_and_never_invents_a_scale(tmp_path):
    reg, pin, _ = make_station(tmp_path)
    reg.update(
        supports=[],
        instruments={},
        unit_id=None,
        run_id=None,
        fixture_id=None,
        fixture_revision=None,
        frame_id=None,
        pose_id=None,
        payload_id=None,
        battery_id=None,
        max_phase_span_ns=None,
        qualification=None,
    )
    pin = put(tmp_path, "draft.json", reg)["sha256"]
    idx, r = ev.build_weighing(
        "draft.json",
        None,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id=None,
    )
    assert r["status"] == "INCONCLUSIVE" and not r["setups"] and r["unit_id"] is None
    assert replay(tmp_path, idx) == r


def test_missing_time_retains_each_original_reading_and_never_infers_synchronicity(
    tmp_path,
):
    reg, pin, ref = make_station(tmp_path, fmt="csv")
    cap = json.loads((tmp_path / ref).read_bytes())
    rows = list(csv.DictReader(io.StringIO((tmp_path / cap["raw"]["ref"]).read_text())))
    for r in rows:
        r["t_ns"] = ""
    cap["raw"] = put(tmp_path, cap["raw"]["ref"], csv_bytes(ev.csv_header(), rows))
    put(tmp_path, ref, cap)
    _, report = build(tmp_path, reg, pin, ref)
    assert report["criteria"]["mass_mg"]["status"] == "INCONCLUSIVE"
    assert report["setups"][0]["report"]["mass"]["value_mg"] == 400000
    assert report["setups"][0]["phase_spans_ns"]["loaded"] is None
    assert all(x["t_ns"] == "" for x in report["setups"][0]["raw_readings"])


def test_corrupt_csv_line_does_not_erase_other_measurable_data(tmp_path):
    reg, pin, ref = make_station(tmp_path)
    cap = json.loads((tmp_path / ref).read_bytes())
    path = tmp_path / cap["raw"]["ref"]
    parts = path.read_bytes().splitlines(keepends=True)
    cap["raw"] = put(
        tmp_path, cap["raw"]["ref"], b"".join([*parts[:2], b'"damaged\n', *parts[2:]])
    )
    put(tmp_path, ref, cap)
    _, report = build(tmp_path, reg, pin, ref)
    assert (
        report["evidence_integrity"] == "UNVERIFIED"
        and report["physical_status"] == "INCONCLUSIVE"
    )
    assert report["setups"][0]["report"]["mass"]["value_mg"] == 400000


def test_same_placement_pixels_rewrapped_are_never_credited_twice(tmp_path):
    from PIL import Image, PngImagePlugin

    reg, pin, ref = make_station(tmp_path)
    cap = json.loads((tmp_path / ref).read_bytes())
    first, second = (row["placement"] for row in cap["setups"])
    info = PngImagePlugin.PngInfo()
    info.add_text("description", "Relabelled image")
    with Image.open(tmp_path / first["ref"]) as im:
        im.save(tmp_path / second["ref"], pnginfo=info)
    second["sha256"] = hashlib.sha256(
        (tmp_path / second["ref"]).read_bytes()
    ).hexdigest()
    assert second["sha256"] != first["sha256"]
    put(tmp_path, ref, cap)
    _, r = build(tmp_path, reg, pin, ref)
    assert all(
        s["report"]["criteria"]["mass_mg"]["status"] == "INCONCLUSIVE"
        for s in r["setups"]
    )
    assert r["criteria"]["mass_mg"]["evidence_integrity"] == "UNVERIFIED"


def test_claimed_contact_vertices_must_match_independent_source(tmp_path):
    reg, pin, ref = make_station(tmp_path)
    cap = json.loads((tmp_path / ref).read_bytes())
    src = cap["setups"][0]["footprint"]
    foot = json.loads((tmp_path / src["ref"]).read_bytes())
    foot["vertices_um"] = [[c["x_um"], c["y_um"]] for c in reg["supports"]]
    cap["setups"][0]["footprint"] = put(tmp_path, src["ref"], foot)
    put(tmp_path, ref, cap)
    _, r = build(tmp_path, reg, pin, ref)
    assert r["criteria"]["margin_um"]["evidence_integrity"] == "UNVERIFIED"
    assert (
        r["criteria"]["mass_mg"]["status"]
        == r["criteria"]["cop_x_um"]["status"]
        == "PASS"
    )


def test_real_measurement_times_check_certificate_expiring_inside_the_placement(
    tmp_path,
):
    reg, pin, ref = make_station(tmp_path, recorded_at="2027-12-30T23:59:59.999990Z")
    _, r = build(tmp_path, reg, pin, ref)
    assert (
        r["evidence"]["qualification"]["calibrations"]["scale-0"]["status"]
        == "VERIFIED"
    )
    assert (
        r["setups"][0]["calibration_at_setup"]["scale-0"]["reason"]
        == "calibration_outside_measurement_period"
    )
    assert r["criteria"]["mass_mg"]["status"] == "INCONCLUSIVE"
    assert r["setups"][0]["report"]["mass"]["value_mg"] == 400000


def test_different_scales_can_use_their_actual_display_units_without_rounding(tmp_path):
    reg, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    rows = json.loads((tmp_path / cap["raw"]["ref"]).read_bytes())
    for r in rows:
        if r["support_id"] == "scale-0":
            r.update(
                value="0.100100" if r["phase"] == "loaded" else "0.000100", unit="kg"
            )
        if r["support_id"] == "scale-1":
            r.update(value="100.100" if r["phase"] == "loaded" else "0.100", unit="g")
    cap["raw"] = put(tmp_path, cap["raw"]["ref"], rows)
    put(tmp_path, ref, cap)
    _, r = build(tmp_path, reg, pin, ref)
    assert (
        r["status"] == "PASS" and r["setups"][0]["report"]["mass"]["value_mg"] == 400000
    )
