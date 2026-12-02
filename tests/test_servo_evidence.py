"""Offline fixtures. Hardware labels here only exercise identity-gating software."""

import hashlib
import json
from uuid import UUID

import pytest

from simtrail import servo_evidence as evidence
from simtrail import servo_probe
from simtrail.quality_video import _png


def save(root, ref, data):
    dest = root / ref
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        data
        if isinstance(data, bytes)
        else (json.dumps(data, indent=2) + "\n").encode()
    )
    dest.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def operation(kind, target, rx, start=0):
    sent = (
        servo_probe.ping_request(target)
        if kind == "ping"
        else servo_probe.identity_request(target)
    )
    return {
        "operation": kind,
        "tx_hex": sent.hex(),
        "tx_count": len(sent),
        "pre_rx_hex": "",
        "rx_hex": rx.hex(),
        "started_ns": start,
        "tx_ns": start + 3_000_000,
        "first_rx_ns": start + 4_000_000 if rx else None,
        "last_rx_ns": start + 4_100_000 if rx else None,
        "ended_ns": start + 23_000_000,
        "transport_error": None if rx else "no_response",
    }


def make_receipt(
    root,
    *,
    piece_id="specimen-a",
    side="left",
    lot_id="lot-a",
    hardware_revision="A",
    target_id=1,
    run_id="run-a",
    acquisition_id=None,
    source="hardware",
    expected_model_number=1200,
    actual_model_number=1200,
    timeout=False,
    recorded_at="2026-01-01T00:00:00Z",
    unit_id="assembly",
    part_id="servo",
    fixture_id="jig",
    fixture_revision="1",
    bus_id="main",
):
    reg = {
        "schema": evidence.REGISTRATION_SCHEMA,
        "profile": "servo-receipt",
        "source": source,
        "unit_id": unit_id,
        "piece_id": piece_id,
        "lot_id": lot_id,
        "part_id": part_id,
        "side": side,
        "hardware_revision": hardware_revision,
        "fixture_id": fixture_id,
        "fixture_revision": fixture_revision,
        "run_id": run_id,
        "bus_id": bus_id,
        "expected_model_number": expected_model_number,
    }
    pin = save(root, f"reg-{run_id}.json", reg)["sha256"]
    unique = hashlib.sha256(f"{run_id}/{piece_id}".encode()).digest()
    tag = (
        save(root, f"images/{run_id}.png", _png(8, 4, unique))
        if source == "hardware"
        else None
    )
    ident = {
        k: reg[k]
        for k in (
            "source",
            "unit_id",
            "piece_id",
            "run_id",
            "fixture_id",
            "fixture_revision",
        )
    }
    ident.update(
        bus_id="isolated-bench",
        registration_sha256=pin,
        acquisition_id=acquisition_id or str(UUID(bytes=unique[:16], version=4)),
        operator_id="test operator",
        isolation="single_tagged_specimen",
        tag_evidence=tag,
    )
    model = actual_model_number.to_bytes(2, "little")
    ping_rx = (
        b"" if timeout else servo_probe._frame(target_id, b"\x55\x00" + model + b"\x36")
    )
    ops = [operation("ping", target_id, ping_rx)]
    if not timeout and actual_model_number in (1190, 1200):
        data = model + bytes.fromhex("fffffd00") + bytes([54, target_id])
        ops.append(
            operation(
                "read_identity",
                target_id,
                servo_probe._frame(target_id, b"\x55\x00" + data),
                23_000_000,
            )
        )
    trace = {
        "schema": "simtrail.servo-trace/1",
        "protocol": "dynamixel2-xl330-identity/1",
        "identity": ident,
        "port": "/dev/ttyUSB0",
        "baudrate": 57600,
        "target_id": target_id,
        "timeout_ms": 20,
        "recorded_at": recorded_at,
        "operations": ops,
    }
    ref = f"captures/{run_id}.json"
    save(root, ref, trace)
    return reg, pin, ref


def build(root, reg, pin, ref):
    return evidence.build_servo(
        f"reg-{reg['run_id']}.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )


def recheck(root, index, pin=None):
    frozen = save(root, "records/index.json", index)
    return evidence.replay_servo(
        frozen["ref"],
        expected_index_sha256=frozen["sha256"],
        expected_registration_sha256=pin,
        evidence_root=root,
    )


def test_official_ping_and_sdk_stuffing_crc_golden_vectors():
    # PING/status bytes appear verbatim in ROBOTIS e-Manual, Protocol 2.0, Ping example 1.
    # https://emanual.robotis.com/docs/en/dxl/protocol2/#ping-0x01
    # READ identity and stuffed READ status verified using ROBOTIS DynamixelSDK Python
    # protocol2_packet_handler.py, addStuffing/updateCRC at commit e1252983b43d87ed56cb25e38a12c835e53cd933.
    vectors = {
        "fffffd0001030001194e": "01",
        "fffffd000107005500060426655d": "5500060426",
        "fffffd000107000200000800216d": "0200000800",
        "fffffd000107005500b00436bd54": "5500b00436",
        "fffffd00010d005500b004fffffdfd0036011400": "5500b004fffffd003601",
        "fffffd00010d005500a604fffffdfd00360157f3": "5500a604fffffd003601",
        "fffffd000107005580b0043682d4": "5580b00436",
    }
    for wire, body in vectors.items():
        assert evidence._body(bytes.fromhex(wire), 1) == bytes.fromhex(body)
    assert servo_probe.ping_request(1).hex() == "fffffd0001030001194e"
    assert servo_probe.identity_request(1).hex() == "fffffd000107000200000800216d"


def test_report_reopens_trace_and_tag_and_preserves_distinct_bus_roles(tmp_path):
    reg, pin, ref = make_receipt(tmp_path, bus_id=None)
    index, rep = build(tmp_path, reg, pin, ref)
    assert rep["status"] == rep["physical_status"] == "PASS"
    assert (
        rep["observed_model_number"] == 1200
        and rep["observed_firmware_version"] == 54
        and rep["observed_id"] == 1
    )
    assert rep["bus_id"] is None and rep["probe_bus_id"] == "isolated-bench"
    assert rep["identity_crosscheck"] == "ping_and_control_table"
    assert recheck(tmp_path, index, pin) == rep
    (tmp_path / "images/run-a.png").unlink()
    archived = recheck(tmp_path, index, pin)
    assert (
        archived["evidence_integrity"] == "UNVERIFIED"
        and archived["physical_status"] == "INCONCLUSIVE"
    )
    assert archived["observed_model_number"] == 1200
    (tmp_path / ref).write_text("{}")
    gone = recheck(tmp_path, index, pin)
    assert (
        gone["observed_model_number"] is None
        and gone["evidence_integrity"] == "UNVERIFIED"
    )


@pytest.mark.parametrize(
    "source,tag,status,physical",
    [
        ("synthetic", False, "PASS", "INCONCLUSIVE"),
        ("hardware", False, "PASS", "INCONCLUSIVE"),
        ("hardware", True, "PASS", "PASS"),
    ],
)
def test_hardware_label_requires_distinct_attachment(
    tmp_path, source, tag, status, physical
):
    reg, pin, ref = make_receipt(tmp_path, source=source)
    doc = json.loads((tmp_path / ref).read_bytes())
    if not tag:
        doc["identity"]["tag_evidence"] = None
    save(tmp_path, ref, doc)
    _, rep = build(tmp_path, reg, pin, ref)
    assert (rep["status"], rep["physical_status"]) == (status, physical)


@pytest.mark.parametrize(
    "model,timeout,status,reason,reported",
    [
        (1200, False, "PASS", "identity_matches", 1),
        (1190, False, "FAIL", "wrong_model", 1),
        (1030, False, "FAIL", "wrong_model", None),
        (1200, True, "INCONCLUSIVE", "no_response", None),
    ],
)
def test_nearby_model_unknown_model_and_timeout(
    tmp_path, model, timeout, status, reason, reported
):
    reg, pin, ref = make_receipt(tmp_path, actual_model_number=model, timeout=timeout)
    idx, r = build(tmp_path, reg, pin, ref)
    assert (r["status"], r["reason"], r["observed_id"]) == (status, reason, reported)
    assert r["acquisition_id"] and recheck(tmp_path, idx) == r


@pytest.mark.parametrize(
    "bad",
    [
        "crc",
        "stuffing",
        "two_responses",
        "foreign_id",
        "short_write",
        "preexisting",
        "stale_clock",
        "late",
        "truncated",
        "wrong_command",
        "wrong_range",
        "wrong_bus",
        "missing_read",
        "alert",
        "device_error",
        "fw",
        "model",
        "id",
        "invalid_guard",
        "extra_read",
    ],
)
def test_invalid_or_ambiguous_packets_do_not_prove_an_identity(tmp_path, bad):
    reg, pin, ref = make_receipt(tmp_path)
    trace = json.loads((tmp_path / ref).read_bytes())
    op = trace["operations"][1]
    raw = bytes.fromhex(op["rx_hex"])
    if bad == "crc":
        op["rx_hex"] = (raw[:-1] + bytes([raw[-1] ^ 1])).hex()
    elif bad == "stuffing":
        plain = bytearray(
            raw.replace(bytes.fromhex("fffffdfd"), bytes.fromhex("fffffd"))
        )
        plain[5] -= 1
        plain[-2:] = evidence._crc(plain[:-2]).to_bytes(2, "little")
        op["rx_hex"] = plain.hex()
    elif bad == "two_responses":
        op["rx_hex"] *= 2
    elif bad == "foreign_id":
        op["rx_hex"] = servo_probe._frame(
            2, bytes.fromhex("5500b004fffffd003602")
        ).hex()
    elif bad == "short_write":
        op["tx_count"] -= 1
    elif bad == "preexisting":
        op["pre_rx_hex"] = "ff"
    elif bad == "stale_clock":
        op["first_rx_ns"] = op["tx_ns"] - 1
    elif bad == "late":
        op["last_rx_ns"] = op["ended_ns"] + 1
    elif bad == "truncated":
        op["ended_ns"] -= 1
    elif bad == "invalid_guard":
        op["started_ns"] += 1
    elif bad == "wrong_command":
        op["tx_hex"] = servo_probe._frame(1, b"\x01").hex()
    elif bad == "wrong_range":
        op["tx_hex"] = servo_probe._frame(1, b"\x02\x07\x00\x01\x00").hex()
    elif bad == "wrong_bus":
        op["tx_hex"] = servo_probe.identity_request(2).hex()
    elif bad == "missing_read":
        trace["operations"].pop()
    elif bad == "alert":
        op["rx_hex"] = servo_probe._frame(1, b"\x55\x80").hex()
    elif bad == "device_error":
        op["rx_hex"] = servo_probe._frame(1, b"\x55\x02").hex()
    elif bad in ("fw", "model", "id"):
        payload = bytearray(bytes.fromhex("5500b004fffffd003601"))
        payload[{"fw": 8, "model": 2, "id": 9}[bad]] ^= 1
        op["rx_hex"] = servo_probe._frame(1, payload).hex()
    elif bad == "extra_read":
        trace["operations"].append(dict(op))
    save(tmp_path, ref, trace)
    _, r = build(tmp_path, reg, pin, ref)
    assert r["status"] == r["physical_status"] == "INCONCLUSIVE"
    assert r["observed_id"] is None
    if bad in ("fw", "model", "id"):
        assert r["reason"] == "identity_conflict"


def test_registered_only_and_digests(tmp_path):
    reg, pin, _ = make_receipt(tmp_path)
    idx, rep = build(tmp_path, reg, pin, None)
    assert (
        rep["reason"] == "missing_trace"
        and rep["acquisition_id"] is None
        and rep["recorded_at"] is None
    )
    assert recheck(tmp_path, idx) == rep
    with pytest.raises(ValueError):
        recheck(tmp_path, idx, "e" * 64)
    assert evidence.station_policy_digest(reg) == evidence.station_policy_digest(
        {**reg, "run_id": "different"}
    )
    assert evidence.station_policy_digest(reg) != evidence.station_policy_digest(
        {**reg, "bus_id": None}
    )


def test_clean_ping_can_rule_out_wrong_model_before_read_confirmation(tmp_path):
    reg, pin, ref = make_receipt(tmp_path, actual_model_number=1190)
    trace = json.loads((tmp_path / ref).read_bytes())
    trace["operations"][1] = operation("read_identity", 1, b"", 23_000_000)
    save(tmp_path, ref, trace)
    _, r = build(tmp_path, reg, pin, ref)
    assert (r["status"], r["reason"], r["identity_crosscheck"], r["observed_id"]) == (
        "FAIL",
        "wrong_model",
        "ping_only",
        None,
    )


@pytest.mark.parametrize(
    "key",
    [
        "piece_id",
        "source",
        "run_id",
        "fixture_revision",
        "registration_sha256",
        "acquisition_id",
        "isolation",
    ],
)
def test_cross_run_and_tag_claims_cannot_attach_to_report(tmp_path, key):
    reg, pin, ref = make_receipt(tmp_path)
    trace = json.loads((tmp_path / ref).read_bytes())
    trace["identity"][key] = "different"
    save(tmp_path, ref, trace)
    _, r = build(tmp_path, reg, pin, ref)
    assert (
        r["evidence_integrity"] == "UNVERIFIED"
        and r["physical_status"] == "INCONCLUSIVE"
    )


def test_probe_capture_replays_without_any_real_port(tmp_path, monkeypatch):
    serial = pytest.importorskip("serial")
    reg, pin, ref = make_receipt(tmp_path, source="synthetic")
    identity = json.loads((tmp_path / ref).read_bytes())["identity"]
    old = identity.pop("acquisition_id")
    replies = {
        bytes.fromhex("fffffd0001030001194e"): bytes.fromhex(
            "fffffd000107005500b00436bd54"
        ),
        bytes.fromhex("fffffd000107000200000800216d"): bytes.fromhex(
            "fffffd00010d005500b004fffffdfd0036011400"
        ),
    }

    class MemoryWire:
        def __init__(self, **options):
            self.pending = b""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            result, self.pending = self.pending[:limit], self.pending[limit:]
            return result

        def write(self, data):
            self.pending = replies[data]
            return len(data)

    monkeypatch.setattr(serial, "Serial", MemoryWire)
    monkeypatch.setattr(servo_probe, "_serial_port", lambda *_: None)
    trace = servo_probe.capture(
        "fixture", baudrate=57600, target_id=1, timeout_ms=10, identity=identity
    )
    assert trace["identity"]["acquisition_id"] != old
    save(tmp_path, ref, trace)
    index, result = build(tmp_path, reg, pin, ref)
    assert result["status"] == "PASS" and result["physical_status"] == "INCONCLUSIVE"
    assert (
        recheck(tmp_path, index, pin)["identity_crosscheck"] == "ping_and_control_table"
    )


def test_wrong_model_ping_plus_conflicting_read_remains_inconclusive(tmp_path):
    reg, pin, ref = make_receipt(tmp_path, actual_model_number=1190)
    trace = json.loads((tmp_path / ref).read_bytes())
    trace["operations"][1]["rx_hex"] = "fffffd00010d005500b004fffffdfd0036011400"
    save(tmp_path, ref, trace)
    _, report = build(tmp_path, reg, pin, ref)
    assert (
        report["status"] == "INCONCLUSIVE" and report["reason"] == "identity_conflict"
    )
