"""Read one explicitly isolated XL330's identity using two fixed unicast requests."""

import os
import re
import stat
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .quality_evidence import _portable_ref
from .quality_readers import _integer, _keys, _sha, _text

SCHEMA = "simtrail.servo-trace/1"
PROTOCOL = "dynamixel2-xl330-identity/1"
HEADER = b"\xff\xff\xfd\x00"
MODELS = {1190: "XL330-M077-T", 1200: "XL330-M288-T"}
BAUDRATES = (9600, 57600, 115200, 1_000_000, 2_000_000, 3_000_000, 4_000_000)
MAX_RX = 256
GUARD_NS = 3_000_000


def _crc(data):
    # Protocol 2.0 uses polynomial 0x8005, initial zero, MSB first.
    remainder = 0
    for byte in data:
        remainder ^= byte << 8
        for _ in range(8):
            remainder = (
                (remainder << 1) ^ (0x8005 if remainder & 0x8000 else 0)
            ) & 0xFFFF
    return remainder


def _unicast(target_id):
    if not _integer(target_id, 0, 252):
        raise ValueError("Select one explicit unicast ID in 0..252.")


def _frame(target_id, body):
    _unicast(target_id)
    stuffed = body.replace(b"\xff\xff\xfd", b"\xff\xff\xfd\xfd")
    prefix = (
        HEADER + bytes([target_id]) + (len(stuffed) + 2).to_bytes(2, "little") + stuffed
    )
    return prefix + _crc(prefix).to_bytes(2, "little")


def ping_request(target_id):
    return _frame(target_id, b"\x01")


def identity_request(target_id):
    # READ address 0, length 8. No caller-supplied instruction or register range.
    return _frame(target_id, b"\x02\x00\x00\x08\x00")


def status_parameters(raw, *, target_id, size):
    """Validate a single complete status, including CRC before removing byte stuffing."""
    _unicast(target_id)
    if (
        not isinstance(raw, bytes)
        or not 11 <= len(raw) <= MAX_RX
        or raw[:5] != HEADER + bytes([target_id])
    ):
        raise ValueError("Missing status, unexpected framing or mismatched ID.")
    if int.from_bytes(raw[5:7], "little") != len(raw) - 7:
        raise ValueError("Truncated, concatenated or extra status bytes.")
    if int.from_bytes(raw[-2:], "little") != _crc(raw[:-2]):
        raise ValueError("Status CRC mismatch.")
    stuffed = raw[7:-2]
    body = stuffed.replace(b"\xff\xff\xfd\xfd", b"\xff\xff\xfd")
    if body.replace(b"\xff\xff\xfd", b"\xff\xff\xfd\xfd") != stuffed:
        raise ValueError("Malformed status byte stuffing.")
    if body[0] != 0x55 or len(body) < 2:
        raise ValueError("Expected a DYNAMIXEL Status packet.")
    if body[1]:
        raise ValueError(f"Device returned status error 0x{body[1]:02x}.")
    if len(body) != size + 2:
        raise ValueError("Unexpected identity payload length.")
    return body[2:]


def identity_from_replies(target_id, ping_rx, read_rx):
    ping = status_parameters(ping_rx, target_id=target_id, size=3)
    table = status_parameters(read_rx, target_id=target_id, size=8)
    model = int.from_bytes(ping[:2], "little")
    if model not in MODELS:
        raise ValueError("Ping identified a model outside the supported XL330 family.")
    if table[:2] != ping[:2] or table[6] != ping[2] or table[7] != target_id:
        raise ValueError("PING and control-table identity disagree.")
    return {
        "model_number": model,
        "firmware_version": table[6],
        "reported_id": table[7],
    }


def _identity(data):
    labels = {
        "unit_id",
        "piece_id",
        "run_id",
        "fixture_id",
        "fixture_revision",
        "bus_id",
        "operator_id",
    }
    if (
        not _keys(
            data,
            labels | {"source", "registration_sha256", "isolation", "tag_evidence"},
        )
        or not all(_text(data[k], 256) for k in labels)
        or data["source"] not in ("synthetic", "hardware")
        or not _sha(data["registration_sha256"])
        or data["isolation"] != "single_tagged_specimen"
    ):
        raise ValueError(
            "Supply registration, operator, part, run and isolated fixture identity."
        )
    tag = data["tag_evidence"]
    if tag is not None and (
        not _keys(tag, {"ref", "sha256"})
        or not _portable_ref(tag["ref"])
        or not _sha(tag["sha256"])
    ):
        raise ValueError("Invalid independent part-tag evidence reference.")
    return {
        **data,
        "tag_evidence": dict(tag) if tag else None,
        "acquisition_id": str(uuid4()),
    }


def _exchange(transport, operation, packet, timeout_ms, clock):
    row = {
        "operation": operation,
        "tx_hex": "",
        "tx_count": 0,
        "pre_rx_hex": "",
        "rx_hex": "",
        "started_ns": clock(),
        "tx_ns": None,
        "first_rx_ns": None,
        "last_rx_ns": None,
        "ended_ns": None,
        "transport_error": None,
    }
    rx = bytearray()
    try:
        # Check the newly opened/previously used isolated channel before attribution.
        guard = row["started_ns"] + GUARD_NS
        while True:
            stale = transport.read(MAX_RX + 1)
            if stale:
                row.update(pre_rx_hex=stale.hex(), transport_error="input_pending")
                return row
            left = guard - clock()
            if left <= 0:
                break
            time.sleep(min(left / 1e9, 0.001))
        row.update(tx_hex=packet.hex(), tx_count=None, tx_ns=clock())
        written = transport.write(packet)
        row["tx_count"] = written
        if written != len(packet):
            row["transport_error"] = "short_write"
            return row
        deadline = row["tx_ns"] + timeout_ms * 1_000_000
        while True:
            received = transport.read(MAX_RX + 1 - len(rx))
            observed = clock()
            if received:
                rx.extend(received)
                if row["first_rx_ns"] is None:
                    row["first_rx_ns"] = observed
                row["last_rx_ns"] = observed
                if len(rx) > MAX_RX:
                    row["transport_error"] = "rx_overflow"
                    break
                if observed > deadline:
                    row["transport_error"] = "late_rx"
                    break
            remaining = deadline - observed
            if remaining <= 0:
                break
            if not received:
                time.sleep(min(remaining / 1e9, 0.001))
        if not rx:
            row["transport_error"] = "no_response"
    except (OSError, TimeoutError):
        row["transport_error"] = "transport_io"
    finally:
        row["rx_hex"] = rx.hex()
        row["ended_ns"] = clock()
    return row


def _serial_port(name, source):
    if not _text(name, 256) or "://" in name:
        raise ValueError("Choose a local serial device path or COM port explicitly.")
    if os.name == "nt":
        if not re.fullmatch(r"COM[1-9][0-9]*", name, re.IGNORECASE):
            raise ValueError("A local Windows COM port is required.")
        return
    path = Path(name)
    if (
        not name.startswith("/dev/")
        or ".." in name.split("/")
        or not stat.S_ISCHR(path.stat().st_mode)
    ):
        raise ValueError("A local serial character device is required.")
    actual = path.resolve(strict=True)
    if not actual.is_relative_to("/dev"):
        raise ValueError("A local serial character device under /dev is required.")
    if actual in (Path("/dev/null"), Path("/dev/zero"), Path("/dev/ptmx")):
        raise ValueError("Choose a serial adapter instead of a special device.")
    if source == "hardware" and (
        str(actual).startswith("/dev/pts/")
        or re.fullmatch(r"/dev/ttys[0-9]+", str(actual))
    ):
        raise ValueError("A pseudo-terminal cannot identify a physical specimen.")


def capture(port, *, baudrate, target_id, timeout_ms, identity):
    """Open only the selected local serial port. The caller must isolate the tagged unit first."""
    _unicast(target_id)
    if (
        type(baudrate) is not int
        or baudrate not in BAUDRATES
        or not _integer(timeout_ms, 10, 3000)
    ):
        raise ValueError(
            "Choose a supported XL330 baud rate and a timeout of 10..3000 ms."
        )
    identity = _identity(identity)
    _serial_port(port, identity["source"])
    try:
        from serial import Serial
    except ImportError as exc:
        raise ValueError("Install the hardware extra for serial acquisition.") from exc
    trace = {
        "schema": SCHEMA,
        "protocol": PROTOCOL,
        "identity": identity,
        "port": port,
        "baudrate": baudrate,
        "target_id": target_id,
        "timeout_ms": timeout_ms,
        "recorded_at": datetime.now(UTC).isoformat(),
        "operations": [],
    }
    base = time.monotonic_ns()

    def clock():
        return time.monotonic_ns() - base

    options = {"exclusive": True} if os.name == "posix" else {}
    # Configure the local adapter before opening it. No discovery, automatic retry,
    # baud change, device register write or actuator-control instruction is available.
    transport = Serial(
        port=None,
        baudrate=baudrate,
        timeout=0,
        write_timeout=timeout_ms / 1000,
        **options,
    )
    transport.dtr = False
    transport.rts = False
    transport.port = port
    with transport:
        ping = _exchange(transport, "ping", ping_request(target_id), timeout_ms, clock)
        trace["operations"].append(ping)
        if ping["transport_error"] is None:
            try:
                params = status_parameters(
                    bytes.fromhex(ping["rx_hex"]), target_id=target_id, size=3
                )
            except ValueError:
                return trace
            if int.from_bytes(params[:2], "little") in MODELS:
                trace["operations"].append(
                    _exchange(
                        transport,
                        "read_identity",
                        identity_request(target_id),
                        timeout_ms,
                        clock,
                    )
                )
    return trace
