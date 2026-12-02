"""Single-rate assembly planning across independently replayed component identities."""

import hashlib
import json
import runpy
from pathlib import Path

import pytest

from simtrail import servo_roster


def save(root, name, data):
    raw = json.dumps(data).encode()
    (root / name).write_bytes(raw)
    return {"ref": name, "sha256": hashlib.sha256(raw).hexdigest()}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    slots = [
        {
            "slot_id": sid,
            "part_id": "bench-actuator",
            "side": side,
            "piece_id": "label-" + sid,
            "lot_id": "example-lot",
            "bus_id": "wire-a",
            "group_id": "poll-a",
            "expected_model_number": None,
            "expected_primary_id": None,
            "expected_baudrate": None,
        }
        for sid, side in [("a", "left"), ("b", "right")]
    ]
    plan = {
        "schema": servo_roster.SCHEMA,
        "source": "synthetic",
        "unit_id": "bench",
        "assembly_revision": "example-r1",
        "slots": slots,
    }
    reports = {}
    for idx, slot in enumerate(slots, 1):
        sid = slot["slot_id"]
        reports[sid] = {
            "source": plan["source"],
            "unit_id": plan["unit_id"],
            "hardware_revision": plan["assembly_revision"],
            **{k: slot[k] for k in ("part_id", "side", "piece_id", "lot_id", "bus_id")},
            "registration_sha256": hashlib.sha256(("reg-" + sid).encode()).hexdigest(),
            "acquisition_sha256": hashlib.sha256(("acq-" + sid).encode()).hexdigest(),
            "acquisition_id": "fresh-" + sid,
            "tag_evidence_sha256": hashlib.sha256(("tag-" + sid).encode()).hexdigest(),
            "tag_pixel_sha256": hashlib.sha256(("pix-" + sid).encode()).hexdigest(),
            "status": "PASS",
            "physical_status": "INCONCLUSIVE",
            "reason": "identity_matches",
            "evidence_integrity": "VERIFIED",
            "observed_id": idx,
            "baudrate": 57600,
            "observed_model_number": 123,
            "probe_bus_id": "isolated-reader",
        }
    entries = [
        {"slot_id": sid, "evidence": save(tmp_path, sid + ".json", {"which": sid})}
        for sid in reports
    ]

    def replay(link, root):
        assert root == tmp_path.resolve()
        raw = (root / link["ref"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != link["sha256"]:
            raise ValueError("test index changed")
        return reports[json.loads(raw)["which"]]

    monkeypatch.setattr(servo_roster, "_replay", replay)

    def check():
        roster = save(tmp_path, "roster.json", plan)
        acquired = save(
            tmp_path,
            "observations.json",
            {
                "schema": servo_roster.OBSERVATIONS,
                "roster_sha256": roster["sha256"],
                "slots": entries,
            },
        )
        return servo_roster.evaluate(
            roster["ref"],
            acquired["ref"],
            evidence_root=tmp_path,
            expected_roster_sha256=roster["sha256"],
            expected_observations_sha256=acquired["sha256"],
        )

    return plan, entries, reports, check


def reasons(report):
    return {i["code"] for i in report["issues"]}


def test_addresses_on_same_or_independent_segments(setup):
    plan, _, read, check = setup
    assert check()["status"] == "PASS"
    read["b"]["observed_id"] = 1
    collision = check()
    assert collision["status"] == "FAIL"
    assert reasons(collision) == {"duplicate_primary_id"}
    assert collision["issues"][0]["slots"] == ["a", "b"]
    plan["slots"][1]["bus_id"] = read["b"]["bus_id"] = "wire-b"
    split = check()
    assert split["status"] == "PASS" and split["physical_status"] == "INCONCLUSIVE"


def test_bus_speed_conflict_does_not_require_address_conflict(setup):
    _, _, read, check = setup
    read["b"]["baudrate"] = 115200
    report = check()
    assert report["status"] == "FAIL"
    assert report["issues"][0]["details"] == {
        "bus_id": "wire-a",
        "baudrates": [57600, 115200],
        "affected_groups": ["poll-a"],
    }
    read["b"]["observed_id"] = 1
    assert reasons(check()) == {"mixed_baudrates", "duplicate_primary_id"}


@pytest.mark.parametrize(
    "key,value",
    [
        ("source", "hardware"),
        ("unit_id", "another"),
        ("lot_id", "other-lot"),
        ("piece_id", "other-piece"),
        ("hardware_revision", "other-rev"),
        ("part_id", "other-type"),
        ("side", "left"),
    ],
)
def test_identity_mismatch_cannot_create_collision(setup, key, value):
    _, _, read, check = setup
    read["b"][key] = value
    read["b"]["observed_id"] = 1
    result = check()
    assert result["status"] == "INCONCLUSIVE"
    assert reasons(result) == {"identity_mismatch"}


def test_isolated_port_cannot_supply_planned_bus(setup):
    plan, _, read, check = setup
    read["b"]["observed_id"] = 1
    for declared, registered, reason in [
        (None, None, "missing_bus_topology"),
        ("wire-a", None, "missing_bus_topology"),
        ("wire-a", "unapproved-bus", "bus_binding_mismatch"),
    ]:
        plan["slots"][1]["bus_id"], read["b"]["bus_id"] = declared, registered
        r = check()
        assert r["status"] == "INCONCLUSIVE" and reasons(r) == {reason}


@pytest.mark.parametrize(
    "field",
    [
        "acquisition_id",
        "acquisition_sha256",
        "registration_sha256",
        "tag_evidence_sha256",
        "tag_pixel_sha256",
    ],
)
def test_distinct_index_for_reused_acquisition_or_registration_is_held(setup, field):
    _, _, read, check = setup
    read["b"][field] = read["a"][field]
    read["b"]["observed_id"] = 1
    r = check()
    assert reasons(r) == {"reused_evidence"}
    assert [s["status"] for s in r["slots"]] == ["INCONCLUSIVE", "INCONCLUSIVE"]


def test_unassigned_missing_reused_and_unexpected_slots_are_retained(setup):
    plan, entries, read, check = setup
    missing = entries.pop()
    r = check()
    assert [(s["slot_id"], s["status"]) for s in r["slots"]] == [
        ("a", "PASS"),
        ("b", "INCONCLUSIVE"),
    ]
    assert reasons(r) == {"missing_evidence"}
    plan["slots"][1]["piece_id"] = None
    assert reasons(check()) == {"missing_identity", "missing_evidence"}
    plan["slots"][1]["piece_id"] = read["b"]["piece_id"] = plan["slots"][0]["piece_id"]
    entries.append(missing)
    assert reasons(check()) == {"reused_piece"}
    entries.append({**missing, "slot_id": "unplanned"})
    assert "unexpected_slot" in reasons(check())


def test_duplicate_or_altered_index_never_supplies_two_slots(setup):
    _, entries, _, check = setup
    saved = entries[1]["evidence"]
    entries[1]["evidence"] = entries[0]["evidence"]
    assert "reused_evidence" in reasons(check())
    entries[1]["evidence"] = {**saved, "sha256": "a" * 64}
    assert reasons(check()) == {"unverified_evidence"}
    entries.append(entries[0])
    assert "duplicate_slot_observations" in reasons(check())


def test_wrong_or_unsupported_read_cannot_fill_an_address(setup):
    plan, _, read, check = setup
    read["b"].update(status="INCONCLUSIVE", reason="unsupported_layout", observed_id=1)
    assert reasons(check()) == {"unverified_readback"}
    read["b"].update(status="FAIL", reason="wrong_model", observed_id=None)
    r = check()
    assert r["status"] == "FAIL"
    assert reasons(r) == {"wrong_model", "missing_verified_value"}
    read["b"].update(status="PASS", reason="identity_matches", observed_id=2)
    plan["slots"][1]["expected_primary_id"] = 3
    assert reasons(check()) == {"target_mismatch"}


def test_digest_cannot_switch_roster(tmp_path, setup):
    plan, _, _, check = setup
    check()
    plan["slots"][0]["bus_id"] = "another-segment"
    changed = save(tmp_path, "roster.json", plan)
    with pytest.raises(ValueError, match="frozen roster"):
        servo_roster.evaluate(
            "roster.json",
            "observations.json",
            evidence_root=tmp_path,
            expected_roster_sha256=changed["sha256"],
        )


@pytest.mark.parametrize(
    "fault", ["missing_tag", "reused_pixels", "unverified_physical", "unverified_tag"]
)
def test_hardware_needs_separate_verified_labels_for_both_slots(setup, fault):
    plan, _, read, check = setup
    plan["source"] = "hardware"
    for r in read.values():
        r.update(
            source="hardware",
            physical_status="PASS",
            evidence={"tag": {"status": "VERIFIED"}},
        )
    read["b"]["observed_id"] = 1
    if fault == "missing_tag":
        read["b"]["tag_pixel_sha256"] = None
    if fault == "reused_pixels":
        read["b"]["tag_pixel_sha256"] = read["a"]["tag_pixel_sha256"]
    if fault == "unverified_physical":
        read["b"]["physical_status"] = "INCONCLUSIVE"
    if fault == "unverified_tag":
        read["b"]["evidence"]["tag"]["status"] = "MISSING"
    result = check()
    assert reasons(result) == (
        {"reused_evidence"} if fault == "reused_pixels" else {"missing_piece_tag"}
    )
    assert result["status"] == "INCONCLUSIVE"


def test_reopens_original_component_records_instead_of_cached_green_reports(tmp_path):
    generator = (
        Path(__file__).resolve().parents[1]
        / "examples"
        / "servo-receipt"
        / "generate.py"
    )
    demo = runpy.run_path(str(generator))
    demo["build"](tmp_path)
    roster_sha = hashlib.sha256((tmp_path / "roster.json").read_bytes()).hexdigest()

    def replay():
        return servo_roster.evaluate(
            "roster.json",
            "observations.json",
            expected_roster_sha256=roster_sha,
            evidence_root=tmp_path,
        )

    collision = replay()
    assert collision["status"] == "FAIL" and reasons(collision) == {
        "duplicate_primary_id"
    }
    plan = json.loads((tmp_path / "roster.json").read_bytes())
    first_piece = plan["slots"][0]["slot_id"]
    obs = json.loads((tmp_path / "observations.json").read_bytes())
    first_ref = next(
        e["evidence"]["ref"] for e in obs["slots"] if e["slot_id"] == first_piece
    )
    index = json.loads((tmp_path / first_ref).read_bytes())
    (tmp_path / index["capture"]["ref"]).write_bytes(b"{}")
    revised = replay()
    assert revised["status"] == revised["physical_status"] == "INCONCLUSIVE"
    assert "duplicate_primary_id" not in reasons(revised)
    assert [s["status"] for s in revised["slots"]] == ["INCONCLUSIVE", "PASS"]
