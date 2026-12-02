import hashlib
import json
import os
import select
import threading
import time
import uuid

import pytest

from simtrail import servo_probe as probe


def identity():
    return {
        "source": "synthetic",
        "unit_id": "assembly",
        "run_id": "run",
        "piece_id": "tag-a",
        "bus_id": "isolated-lead",
        "fixture_id": "adapter",
        "fixture_revision": "a",
        "registration_sha256": "f" * 64,
        "operator_id": "tester",
        "isolation": "single_tagged_specimen",
        "tag_evidence": None,
    }


def crc(packet):
    # Independent table-driven form of the ROBOTIS checksum.
    table = []
    for i in range(256):
        accum = i << 8
        for _ in range(8):
            accum = (accum << 1) ^ (0x8005 if accum & 0x8000 else 0)
        table.append(accum & 0xFFFF)
    acc = 0
    for b in packet:
        acc = ((acc << 8) ^ table[(acc >> 8) ^ b]) & 0xFFFF
    return acc.to_bytes(2, "little")


def status(target_id, data, err=0, *, malformed=False):
    payload = bytes([0x55, err]) + data
    if not malformed:
        payload = payload.replace(bytes.fromhex("fffffd"), bytes.fromhex("fffffdfd"))
    body = (
        b"\xff\xff\xfd\0"
        + bytes([target_id])
        + (len(payload) + 2).to_bytes(2, "little")
        + payload
    )
    return body + crc(body)


def test_official_ping_example_and_read_request():
    assert probe.ping_request(1) == bytes.fromhex("fffffd0001030001194e")
    valid = bytes.fromhex("fffffd000107005500060426655d")
    assert probe.status_parameters(valid, target_id=1, size=3) == bytes.fromhex(
        "060426"
    )
    for i in (0, 1, 252):
        raw = probe.identity_request(i)
        assert raw[:-2] == b"\xff\xff\xfd\x00" + bytes([i]) + bytes.fromhex(
            "07000200000800"
        )
        assert raw[-2:] == crc(raw[:-2])


@pytest.mark.parametrize("bad", [None, -1, 253, 254, 255, 1.0, True])
def test_never_construct_broadcast_or_invalid_target(bad):
    for func in (probe.ping_request, probe.identity_request):
        with pytest.raises(ValueError):
            func(bad)


@pytest.mark.parametrize(
    "problem",
    [
        "wrong_header",
        "wrong_id",
        "missing",
        "truncated",
        "extra",
        "multiple",
        "error",
        "alert",
        "crc",
        "stuffing",
        "read_as_status",
        "wrong_length",
    ],
)
def test_invalid_status_is_never_selected_from_noise(problem):
    payload = bytes.fromhex("b004fffffd110801")
    good = status(1, payload)
    variants = {
        "wrong_header": b"\xfe" + good[1:],
        "wrong_id": status(2, payload),
        "missing": b"",
        "truncated": good[:-1],
        "extra": good + b"\x00",
        "multiple": good + good,
        "error": status(1, payload, 1),
        "alert": status(1, payload, 128),
        "crc": good[:-1] + bytes([good[-1] ^ 1]),
        "stuffing": status(1, payload, malformed=True),
        "read_as_status": probe.identity_request(1),
        "wrong_length": status(1, payload[:-1]),
    }
    assert probe.status_parameters(good, target_id=1, size=8) == payload
    with pytest.raises(ValueError):
        probe.status_parameters(variants[problem], target_id=1, size=8)


@pytest.mark.parametrize("problem", ["model", "firmware", "table_id"])
def test_ping_and_read_must_agree(problem):
    ping = status(1, bytes.fromhex("b00433"))
    table = bytearray.fromhex("b004000000003301")
    table[{"model": 0, "firmware": 6, "table_id": 7}[problem]] ^= 1
    with pytest.raises(ValueError):
        probe.identity_from_replies(1, ping, status(1, table))


def test_bad_arguments_rejected_before_port_access(monkeypatch):
    def forbidden(*args):
        pytest.fail("Invalid inputs must never open or inspect a port")

    monkeypatch.setattr(probe, "_serial_port", forbidden)
    for args in (
        {"target_id": None},
        {"target_id": 254},
        {"baudrate": 12345},
        {"timeout_ms": -1},
        {"identity": identity() | {"registration_sha256": "bad"}},
        {"identity": identity() | {"isolation": True}},
        {"identity": identity() | {"acquisition_id": "copied"}},
    ):
        with pytest.raises(ValueError):
            probe.capture(
                "/dev/unused",
                **(
                    {
                        "target_id": 7,
                        "baudrate": 57600,
                        "timeout_ms": 100,
                        "identity": identity(),
                    }
                    | args
                ),
            )


class Pending:
    def read(self, count):
        return b"orphan-status"

    def write(self, packet):
        pytest.fail("Unexpected preexisting data must suppress the outgoing request")


def test_input_pending_is_preserved_before_tx():
    row = probe._exchange(
        Pending(), "ping", probe.ping_request(1), 10, time.monotonic_ns
    )
    assert row["tx_hex"] == "" and row["tx_count"] == 0 and row["tx_ns"] is None
    assert (
        bytes.fromhex(row["pre_rx_hex"]) == b"orphan-status"
        and row["transport_error"] == "input_pending"
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX pseudo-terminal emulator")
@pytest.mark.parametrize(
    "scenario",
    [
        "valid",
        "fragmented",
        "silent",
        "extra_ping",
        "unknown_model",
        "device_alert",
        "bad_crc",
        "read_timeout",
    ],
)
def test_pty_station_emits_only_isolated_ping_and_verified_identity_read(
    scenario, tmp_path
):
    pytest.importorskip("serial")
    import pty

    master, slave = pty.openpty()
    name = os.ttyname(slave)
    target = 7
    labels = identity()
    registration = {
        "schema": "simtrail.servo-registration/1",
        "profile": "xl",
        "lot_id": "lot",
        "part_id": "actuator",
        "side": "right",
        "hardware_revision": "rev",
        "bus_id": "future-assembly-bus",
        "expected_model_number": 1200,
        **{
            key: labels[key]
            for key in (
                "source",
                "unit_id",
                "piece_id",
                "run_id",
                "fixture_id",
                "fixture_revision",
            )
        },
    }
    registration_bytes = json.dumps(registration).encode()
    (tmp_path / "registration.json").write_bytes(registration_bytes)
    labels["registration_sha256"] = hashlib.sha256(registration_bytes).hexdigest()
    ping_data = (
        bytes.fromhex("b00433")
        if scenario != "unknown_model"
        else bytes.fromhex("060426")
    )
    # Deliberately use the stuffing sentinel inside the model-information register.
    read_data = bytes.fromhex("b004fffffd113307")
    ping_reply = status(target, ping_data, 128 if scenario == "device_alert" else 0)
    if scenario == "bad_crc":
        ping_reply = ping_reply[:-1] + bytes([ping_reply[-1] ^ 1])
    expected_reads = 2 if scenario in ("valid", "fragmented", "read_timeout") else 1
    received = []
    stop = threading.Event()
    errors = []

    def emulator():
        buffer = bytearray()
        try:
            while not stop.is_set():
                if not select.select([master], [], [], 0.02)[0]:
                    continue
                chunk = os.read(master, 1024)
                buffer.extend(chunk)
                while len(buffer) >= 7:
                    end = 7 + int.from_bytes(buffer[5:7], "little")
                    if len(buffer) < end:
                        break
                    packet = bytes(buffer[:end])
                    del buffer[:end]
                    received.append(packet)
                    if len(received) == 1 and scenario != "silent":
                        if scenario == "fragmented":
                            os.write(master, ping_reply[:3])
                            time.sleep(0.002)
                            os.write(master, ping_reply[3:])
                        else:
                            os.write(
                                master,
                                ping_reply * (2 if scenario == "extra_ping" else 1),
                            )
                    elif len(received) == 2 and scenario != "read_timeout":
                        os.write(master, status(target, read_data))
        except OSError as exc:
            errors.append(exc)

    worker = threading.Thread(target=emulator)
    worker.start()
    try:
        trace = probe.capture(
            name, baudrate=57600, target_id=target, timeout_ms=55, identity=labels
        )
        with pytest.raises(ValueError, match="pseudo-terminal"):
            probe.capture(
                name,
                baudrate=57600,
                target_id=target,
                timeout_ms=55,
                identity=identity() | {"source": "hardware"},
            )
    finally:
        stop.set()
        worker.join(timeout=1)
        os.close(master)
        os.close(slave)
    assert not worker.is_alive() and not errors
    assert (
        received
        == [probe.ping_request(target), probe.identity_request(target)][:expected_reads]
    )
    assert uuid.UUID(trace["identity"]["acquisition_id"]).version == 4
    from simtrail.servo_evidence import build_servo

    (tmp_path / "trace.json").write_text(json.dumps(trace))
    _, receipt = build_servo(
        "registration.json",
        "trace.json",
        expected_registration_sha256=labels["registration_sha256"],
        evidence_root=tmp_path,
        run_id=labels["run_id"],
    )
    assert receipt["evidence"]["trace"]["status"] == "VERIFIED"
    assert receipt["physical_status"] == "INCONCLUSIVE"
    if scenario in ("valid", "fragmented"):
        assert (
            receipt["observed_model_number"] == 1200
            and receipt["observed_id"] == target
        )
        assert receipt["probe_bus_id"] == "isolated-lead"
    else:
        assert receipt["status"] != "PASS"
    rows = trace["operations"]
    assert len(rows) == expected_reads
    for row, packet in zip(rows, received):
        assert row["tx_hex"] == packet.hex() and row["tx_count"] == len(packet)
        assert (
            row["pre_rx_hex"] == ""
            and row["started_ns"] <= row["tx_ns"] <= row["ended_ns"]
        )
    if scenario in ("valid", "fragmented"):
        assert all(r["transport_error"] is None for r in rows)
        assert probe.identity_from_replies(
            target, *[bytes.fromhex(r["rx_hex"]) for r in rows]
        ) == {"model_number": 1200, "firmware_version": 51, "reported_id": target}
        assert rows[0]["ended_ns"] <= rows[1]["started_ns"]
        for row in rows:
            assert (
                row["tx_ns"]
                <= row["first_rx_ns"]
                <= row["last_rx_ns"]
                <= row["ended_ns"]
            )
    elif scenario in ("silent", "read_timeout"):
        assert rows[-1]["transport_error"] == "no_response" and rows[-1]["rx_hex"] == ""
    elif scenario == "extra_ping":
        assert rows[0]["rx_hex"] == (ping_reply + ping_reply).hex()


@pytest.mark.parametrize(
    "fault", ["short_write", "transport_io", "rx_overflow", "late_rx"]
)
def test_preserves_failed_transport_evidence(fault):
    class FaultyTransport:
        sent = False

        def write(self, packet):
            self.sent = True
            if fault == "transport_io":
                raise OSError("adapter disconnected")
            return len(packet) - (fault == "short_write")

        def read(self, count):
            if not self.sent:
                return b""
            if fault == "late_rx":
                time.sleep(0.020)
                return b"late"
            if fault == "rx_overflow":
                return b"x" * count
            return b""

    packet = probe.ping_request(1)
    row = probe._exchange(FaultyTransport(), "ping", packet, 10, time.monotonic_ns)
    assert row["tx_hex"] == packet.hex() and row["transport_error"] == fault
    if fault == "short_write":
        assert row["tx_count"] == len(packet) - 1
    if fault == "transport_io":
        assert row["tx_count"] is None
    if fault == "rx_overflow":
        assert len(bytes.fromhex(row["rx_hex"])) == 257
    if fault == "late_rx":
        assert (
            row["rx_hex"] == b"late".hex()
            and row["last_rx_ns"] > row["tx_ns"] + 10_000_000
        )


@pytest.mark.parametrize(
    "name", ["loop://", "socket://localhost:1234", "/dev/null", "/dev/zero"]
)
def test_never_treat_a_network_url_or_special_node_as_selected_serial(name):
    with pytest.raises((ValueError, OSError)):
        probe.capture(
            name, baudrate=57600, target_id=1, timeout_ms=100, identity=identity()
        )
