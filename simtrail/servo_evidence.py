"""Replay the unicast identity check of one operator-isolated DYNAMIXEL specimen."""

import re
from uuid import UUID

from .dimensional_evidence import _artifact
from .inspection import _aware_time, _digest
from .intake import parse_input
from .reader_batch_evidence import _digest as _sha
from .reader_batch_evidence import _file_ref, _read, _reference, _root

REGISTRATION_SCHEMA = "simtrail.servo-registration/1"
INDEX_SCHEMA = "simtrail.servo-evidence/1"
PROTOCOL = "dynamixel2-xl330-identity/1"
MODELS = {1190: "XL330-M077-T", 1200: "XL330-M288-T"}
BAUDS = {9600, 57600, 115200, 1_000_000, 2_000_000, 3_000_000, 4_000_000}
SHARED = {"source", "unit_id", "piece_id", "run_id", "fixture_id", "fixture_revision"}
REG_FIELDS = {"profile", "lot_id", "part_id", "side", "hardware_revision", *SHARED}
OP_FIELDS = {
    "operation",
    "tx_hex",
    "tx_count",
    "pre_rx_hex",
    "rx_hex",
    "started_ns",
    "tx_ns",
    "first_rx_ns",
    "last_rx_ns",
    "ended_ns",
    "transport_error",
}
HEADER = bytes.fromhex("fffffd00")


def _text(v):
    return (
        isinstance(v, str) and 1 <= len(v) <= 256 and v.isprintable() and v == v.strip()
    )


def _integer(v, low=0, high=2**63 - 1):
    return type(v) is int and low <= v <= high


def validate_registration(obj):
    if (
        not isinstance(obj, dict)
        or set(obj) != {"schema", *REG_FIELDS, "bus_id", "expected_model_number"}
        or obj["schema"] != REGISTRATION_SCHEMA
        or not all(_text(obj[k]) for k in REG_FIELDS)
        or obj["source"] not in ("hardware", "synthetic")
        or obj["bus_id"] is not None
        and not _text(obj["bus_id"])
        or (
            obj["expected_model_number"] is not None
            and (
                not _integer(obj["expected_model_number"])
                or obj["expected_model_number"] not in MODELS
            )
        )
    ):
        raise ValueError(
            "Identify the tagged unit, fixture and run; use a supported expected XL330 model number or null."
        )
    return dict(obj)


def station_policy_digest(registration):
    reg = validate_registration(registration)
    return _digest(
        {
            "protocol": PROTOCOL,
            "registration": {key: v for key, v in reg.items() if key != "run_id"},
        }
    )


class WireError(ValueError):
    """Reason suitable for the offline per-channel report."""


def _crc(data):
    crc = 0
    for octet in data:
        crc ^= octet << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x8005 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def _body(packet, target):
    if len(packet) < 10 or len(packet) > 256 or packet[:4] != HEADER:
        raise WireError("invalid_frame")
    if packet[4] != target:
        raise WireError("unexpected_responder_id")
    if int.from_bytes(packet[5:7], "little") != len(packet) - 7:
        raise WireError("frame_length_or_extra_bytes")
    if int.from_bytes(packet[-2:], "little") != _crc(packet[:-2]):
        raise WireError("crc_mismatch")
    stuffed = packet[7:-2]
    plain = stuffed.replace(b"\xff\xff\xfd\xfd", b"\xff\xff\xfd")
    if plain.replace(b"\xff\xff\xfd", b"\xff\xff\xfd\xfd") != stuffed:
        raise WireError("invalid_byte_stuffing")
    return plain


def _raw(v):
    if (
        not isinstance(v, str)
        or len(v) > 514
        or not re.fullmatch("(?:[0-9a-fA-F]{2})*", v)
    ):
        raise WireError("invalid_hex_bytes")
    return bytes.fromhex(v)


def _operation(op, target, timeout, kind, previous_end):
    # No serial I/O: compare each captured TX to the complete approved control-table request.
    row = {"operation": kind, "status": "INCONCLUSIVE", "reason": "invalid_operation"}
    if not isinstance(op, dict) or set(op) != OP_FIELDS or op.get("operation") != kind:
        return row
    try:
        tx, rx, pre = (_raw(op[k]) for k in ("tx_hex", "rx_hex", "pre_rx_hex"))
        started, ended = op["started_ns"], op["ended_ns"]
        sent, first, last = op["tx_ns"], op["first_rx_ns"], op["last_rx_ns"]
        row.update(
            tx_bytes=len(tx),
            rx_bytes=len(rx),
            preexisting_bytes=len(pre),
            transport_error=op["transport_error"],
        )
        if not _integer(started, previous_end) or not _integer(ended, started):
            raise WireError("invalid_operation_clock")
        if tx:
            expected = b"\x01" if kind == "ping" else bytes.fromhex("0200000800")
            if _body(tx, target) != expected:
                raise WireError("unapproved_instruction")
        if pre:
            raise WireError("stale_preexisting_input")
        if op["transport_error"] is not None:
            if op["transport_error"] not in (
                "input_pending",
                "short_write",
                "rx_overflow",
                "late_rx",
                "no_response",
                "transport_io",
            ):
                raise WireError("invalid_transport_status")
            if op["transport_error"] != "no_response":
                raise WireError(op["transport_error"])
            if rx:
                raise WireError("contradictory_transport_status")
        if not tx or not _integer(op["tx_count"], len(tx), len(tx)):
            raise WireError("incomplete_transmission")
        if not _integer(sent, started + 3_000_000, ended):
            raise WireError("invalid_tx_clock_or_quiet_guard")
        deadline = sent + timeout * 1_000_000
        if ended < deadline:
            raise WireError("receive_window_truncated")
        if not rx:
            raise WireError(
                "no_response" if first is None and last is None else "invalid_rx_clock"
            )
        if not _integer(first, sent, deadline) or not _integer(last, first, deadline):
            raise WireError("response_outside_window")
        body = _body(rx, target)
        if len(body) < 2 or body[0] != 0x55:
            raise WireError("expected_status_packet")
        err = body[1]
        row.update(responder_id=target, status_error=err, device_alert=bool(err & 0x80))
        if err:
            raise WireError("device_alert" if err & 0x80 else "device_status_error")
        data = body[2:]
        if len(data) != (3 if kind == "ping" else 8):
            raise WireError("unexpected_parameter_length")
        row.update(
            model_number=int.from_bytes(data[:2], "little"),
            firmware_version=data[2 if kind == "ping" else 6],
        )
        if kind == "read_identity":
            row.update(
                reported_id=data[7],
                model_information=int.from_bytes(data[2:6], "little"),
            )
        row.update(status="VERIFIED", reason="valid_status_packet")
    except WireError as exc:
        row["reason"] = str(exc)
    return row


def _wire(trace, reg, pin):
    fields = {
        "schema",
        "protocol",
        "identity",
        "port",
        "baudrate",
        "target_id",
        "timeout_ms",
        "recorded_at",
        "operations",
    }
    if (
        not isinstance(trace, dict)
        or set(trace) != fields
        or trace["schema"] != "simtrail.servo-trace/1"
        or trace["protocol"] != PROTOCOL
    ):
        raise ValueError("unexpected_trace_schema")
    ident = trace["identity"]
    if not isinstance(ident, dict) or set(ident) != SHARED | {
        "bus_id",
        "registration_sha256",
        "acquisition_id",
        "operator_id",
        "isolation",
        "tag_evidence",
    }:
        raise ValueError("invalid_specimen_identity")
    if any(ident[k] != reg[k] for k in SHARED) or ident["registration_sha256"] != pin:
        raise ValueError("trace_registration_mismatch")
    if (
        not all(_text(ident[k]) for k in ("bus_id", "operator_id", "acquisition_id"))
        or ident["isolation"] != "single_tagged_specimen"
    ):
        raise ValueError("missing_isolation_declaration")
    uid = UUID(ident["acquisition_id"])
    if uid.version != 4 or str(uid) != ident["acquisition_id"]:
        raise ValueError("invalid_acquisition_id")
    if ident["tag_evidence"] is not None:
        _reference(ident["tag_evidence"])
    target, timeout = trace["target_id"], trace["timeout_ms"]
    if (
        not _integer(target, 0, 252)
        or not _integer(timeout, 10, 3000)
        or not _integer(trace["baudrate"])
        or trace["baudrate"] not in BAUDS
    ):
        raise ValueError("invalid_unicast_configuration")
    if not _aware_time(trace["recorded_at"]) or not _text(trace["port"]):
        raise ValueError("invalid_capture_time_or_port")
    port = trace["port"]
    if reg["source"] == "hardware" and (
        not (port.startswith("/dev/") or re.fullmatch(r"(?i)COM[1-9]\d*", port))
        or ".." in port.split("/")
        or port.startswith("/dev/pts/")
        or re.fullmatch(r"/dev/ttys[0-9]+", port)
        or port in ("/dev/ptmx", "/dev/null", "/dev/zero")
    ):
        raise ValueError("hardware_trace_requires_local_device")
    ops = trace["operations"]
    if not isinstance(ops, list) or not 1 <= len(ops) <= 2:
        raise ValueError("unexpected_operations")
    ping = _operation(ops[0], target, timeout, "ping", 0)
    rows = [ping]
    read = None
    if len(ops) == 2:
        previous = ops[0].get("ended_ns") if isinstance(ops[0], dict) else None
        read = _operation(
            ops[1],
            target,
            timeout,
            "read_identity",
            previous if _integer(previous) else 0,
        )
        rows.append(read)
    model = ping.get("model_number")
    fw = ping.get("firmware_version")
    observed_id = None
    status = "INCONCLUSIVE"
    if read and (ping["status"] != "VERIFIED" or model not in MODELS):
        reason = "unexpected_read_after_ping"
    elif ping["status"] != "VERIFIED":
        reason = ping["reason"]
    elif read and read["status"] == "VERIFIED":
        if (
            read["model_number"] != model
            or read["firmware_version"] != fw
            or read["reported_id"] != target
        ):
            reason = "identity_conflict"
        else:
            observed_id = target
            if reg["expected_model_number"] is None:
                reason = "model_requirement_pending"
            else:
                reason = (
                    "identity_matches"
                    if model == reg["expected_model_number"]
                    else "wrong_model"
                )
    elif read and read["reason"] not in ("no_response",):
        reason = read["reason"]
    elif reg["expected_model_number"] is None and model not in MODELS:
        reason = "unsupported_readback_model"
    elif (
        reg["expected_model_number"] is not None
        and model != reg["expected_model_number"]
    ):
        reason = "wrong_model"
    else:
        reason = read["reason"] if read else "missing_identity_read"
    if reason in ("identity_matches", "wrong_model"):
        status = "PASS" if reason == "identity_matches" else "FAIL"
    return {
        "status": status,
        "reason": reason,
        "operations": rows,
        "target_id": target,
        "baudrate": trace["baudrate"],
        "probe_bus_id": ident["bus_id"],
        "port": port,
        "operator_id": ident["operator_id"],
        "acquisition_id": str(uid),
        "recorded_at": trace["recorded_at"],
        "observed_id": observed_id,
        "identity_crosscheck": "ping_and_control_table"
        if observed_id is not None
        else "ping_only"
        if model is not None
        else "none",
        "observed_model_number": model,
        "observed_firmware_version": fw,
    }


def _assess(root, reg, pin, link):
    report = {
        "schema": "simtrail.servo-report/1",
        "protocol": PROTOCOL,
        "identity_crosscheck": "none",
        "physical_reason": "missing_trace",
        **{k: v for k, v in reg.items() if k != "schema"},
        "scope": "individual_isolated_servo_identity",
        "station_policy_sha256": station_policy_digest(reg),
        "registration_sha256": pin,
        "status": "INCONCLUSIVE",
        "physical_status": "INCONCLUSIVE",
        "evidence_integrity": "VERIFIED",
        "reason": "missing_trace",
        "operations": [],
        "evidence": {"trace": {"status": "MISSING"}, "tag": {"status": "MISSING"}},
        **dict.fromkeys(
            (
                "target_id",
                "baudrate",
                "probe_bus_id",
                "port",
                "operator_id",
                "acquisition_id",
                "acquisition_sha256",
                "recorded_at",
                "observed_id",
                "observed_model_number",
                "observed_firmware_version",
                "tag_evidence_sha256",
                "tag_pixel_sha256",
            )
        ),
    }
    if link is None:
        return report
    report["evidence"]["trace"] = {**link, "status": "UNVERIFIED"}
    try:
        _, raw = _read(root, link["ref"], link["sha256"])
        trace = parse_input(raw)
        result = _wire(trace, reg, pin)
    except (ValueError, RuntimeError, OSError) as exc:
        report.update(
            reason=str(exc),
            physical_reason="unverified_trace",
            evidence_integrity="UNVERIFIED",
        )
        return report
    report.update(
        result,
        acquisition_sha256=link["sha256"],
        physical_reason="synthetic_source"
        if reg["source"] == "synthetic"
        else "missing_tag_evidence",
    )
    report["evidence"]["trace"]["status"] = "VERIFIED"
    tag = trace["identity"]["tag_evidence"]
    if tag is not None:
        try:
            image = _artifact(root, tag, {link["sha256"], pin}, image=True)
        except (ValueError, RuntimeError, OSError) as exc:
            report["evidence"]["tag"] = {
                **tag,
                "status": "UNVERIFIED",
                "reason": str(exc)
                if isinstance(exc, ValueError)
                else "Tag image unavailable.",
            }
            report["evidence_integrity"] = "UNVERIFIED"
            report["physical_reason"] = "unverified_tag_evidence"
        else:
            report["evidence"]["tag"] = {**image, "status": "VERIFIED"}
            report["tag_evidence_sha256"] = tag["sha256"]
            report["tag_pixel_sha256"] = image["pixel_sha256"]
            if reg["source"] == "hardware":
                report["physical_status"] = report["status"]
                report["physical_reason"] = report["reason"]
    return report


def build_servo(
    registration_ref,
    capture_ref,
    *,
    expected_registration_sha256,
    evidence_root,
    run_id,
):
    root = _root(evidence_root)
    reg_link, raw = _read(root, registration_ref, _sha(expected_registration_sha256))
    reg = validate_registration(parse_input(raw))
    if run_id != reg["run_id"]:
        raise ValueError("The requested run differs from its registration.")
    trace = None
    if capture_ref is not None:
        trace, _ = _read(root, capture_ref)
        if trace["ref"].casefold() == reg_link["ref"].casefold():
            raise ValueError("Registration and capture need distinct files.")
    index = {
        "schema": INDEX_SCHEMA,
        "run_id": run_id,
        "registration": reg_link,
        "capture": trace,
    }
    return index, _assess(root, reg, reg_link["sha256"], trace)


def replay_servo(
    index_ref,
    *,
    expected_index_sha256,
    evidence_root,
    expected_registration_sha256=None,
):
    root = _root(evidence_root)
    _, raw = _read(root, index_ref, _sha(expected_index_sha256))
    index = parse_input(raw)
    if (
        not isinstance(index, dict)
        or set(index) != {"schema", "run_id", "registration", "capture"}
        or index["schema"] != INDEX_SCHEMA
    ):
        raise ValueError("Unsupported servo evidence index.")
    link = _reference(index["registration"])
    if (
        expected_registration_sha256 is not None
        and _sha(expected_registration_sha256) != link["sha256"]
    ):
        raise ValueError("Registration differs from independent digest.")
    trace = index["capture"]
    if trace is not None:
        _reference(trace)
    refs = [_file_ref(index_ref), link["ref"]] + ([trace["ref"]] if trace else [])
    if len({ref.casefold() for ref in refs}) != len(refs):
        raise ValueError("Index, capture and registration must be distinct.")
    _, raw = _read(root, link["ref"], link["sha256"])
    reg = validate_registration(parse_input(raw))
    if reg["run_id"] != index["run_id"]:
        raise ValueError("Archived run differs from the registration.")
    return _assess(root, reg, link["sha256"], trace)
