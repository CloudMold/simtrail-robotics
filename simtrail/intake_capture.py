"""Read held-position samples from an explicit STS3215 port, or decode a saved trace."""

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .intake import read_input


JOINT_IDS = {
    "left_hip_yaw": 20,
    "left_hip_roll": 21,
    "left_hip_pitch": 22,
    "left_knee": 23,
    "left_ankle": 24,
    "neck_pitch": 30,
    "head_pitch": 31,
    "head_yaw": 32,
    "head_roll": 33,
    "right_hip_yaw": 10,
    "right_hip_roll": 11,
    "right_hip_pitch": 12,
    "right_knee": 13,
    "right_ankle": 14,
}
PHASES = {"zero": 0, "positive": 12, "negative": -12}
WIRE = "simtrail.sts3215-position/1"
PROFILE = "open-duck-mini-v2-fixture/1"


def position_request(servo_id):
    if type(servo_id) is not int or servo_id not in JOINT_IDS.values():
        raise ValueError("Unsupported servo ID")
    # Register 56, two bytes, unicast READ (instruction 2).
    body = bytes((servo_id, 4, 2, 56, 2))
    return b"\xff\xff" + body + bytes((~sum(body) & 255,))


def position_reply(servo_id, reply):
    if len(reply) != 8 or reply[:4] != bytes((255, 255, servo_id, 4)):
        raise ValueError("Missing, truncated or mismatched position reply")
    if (sum(reply[2:]) & 255) != 255:
        raise ValueError("Bad position-reply checksum")
    if reply[4]:
        raise ValueError(f"Servo signalled status bits 0x{reply[4]:02x}")
    ticks = int.from_bytes(reply[5:7], "little")
    if ticks > 4095:
        raise ValueError("Position is outside the supported unsigned single-turn range")
    return ticks


def validate_map(station):
    if (
        not isinstance(station, dict)
        or station.get("schema") != "simtrail.sts3215-fixture/1"
    ):
        raise ValueError("Expected a simtrail.sts3215-fixture/1 station map")
    for key in ("fixture_id", "fixture_revision", "reference_id"):
        if not isinstance(station.get(key), str) or not station[key].strip():
            raise ValueError(f"Missing independent station identifier: {key}")
    joints = station.get("joints")
    if not isinstance(joints, dict) or not joints or set(joints) - JOINT_IDS.keys():
        raise ValueError("Station map must list supported logical joints")
    for name, joint in joints.items():
        if (
            not isinstance(joint, dict)
            or type(joint.get("bus_id")) is not int
            or joint["bus_id"] != JOINT_IDS[name]
        ):
            raise ValueError(f"Unexpected upstream bus ID for {name}")
        if (
            type(joint.get("zero_tick")) is not int
            or not 0 <= joint["zero_tick"] <= 4095
        ):
            raise ValueError(
                f"{name} needs an independently established single-turn zero tick"
            )
        if type(joint.get("sign")) is not int or joint["sign"] not in (-1, 1):
            raise ValueError(f"{name} needs a verified direction sign")
    return station


def _save(path, data):
    # Exclusive create preserves the original acquisition and prior retests.
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)


def decode(record):
    if not isinstance(record, dict) or record.get("schema") != WIRE:
        raise ValueError(f"Expected {WIRE}")
    station = validate_map(record.get("station"))
    source = record.get("source")
    if source not in ("hardware", "synthetic"):
        raise ValueError("Acquisition must declare its actual source")
    metadata = {
        k: record[k]
        for k in (
            "unit_id",
            "run_id",
            "firmware",
            "hardware_revision",
            "recorded_at",
            "duration_ms",
        )
    }
    fingerprint = hashlib.sha256(
        json.dumps(station, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    result = dict(
        metadata,
        schema="simtrail.inspection-input/1",
        profile=PROFILE,
        source=source,
        fixture_id=station["fixture_id"],
        fixture_revision=f"{station['fixture_revision']}@{fingerprint}",
        capture_reference=station["reference_id"],
        joints={},
        imu={},
        feet={},
    )
    windows = record["windows"]
    if not isinstance(windows, list) or len(windows) > len(JOINT_IDS) * len(PHASES):
        raise ValueError("Invalid number of acquisition windows")
    for window in windows:
        joint, phase = window["joint"], window["phase"]
        if window.get("run_id") != result["run_id"]:
            raise ValueError("Acquisition window does not belong to this run")
        if joint not in station["joints"] or phase not in PHASES:
            raise ValueError("Unknown joint or fixture pose")
        out = result["joints"].setdefault(joint, {})
        if phase in out:
            raise ValueError(f"Duplicate acquisition window for {joint}/{phase}")
        sensor = station["joints"][joint]
        servo_id = sensor["bus_id"]
        samples = []
        fault = window.get("transport_error")
        exchanges = window["exchanges"]
        if not isinstance(exchanges, list) or len(exchanges) > 64:
            raise ValueError("Invalid exchanges")
        for exchange in exchanges:
            if bytes.fromhex(exchange["tx"]) != position_request(servo_id):
                raise ValueError(
                    "Trace contains a request other than this servo's position read"
                )
            try:
                ticks = position_reply(servo_id, bytes.fromhex(exchange["rx"]))
            except ValueError as exc:
                fault = str(exc)
                continue
            delta = (ticks - sensor["zero_tick"] + 2048) % 4096 - 2048
            samples.append([exchange["t_ms"], sensor["sign"] * delta * 360 / 4096])
        out[phase] = dict(
            run_id=result["run_id"],
            fixture_confirmed=window["fixture_confirmed"],
            start_ms=window["start_ms"],
            end_ms=window["end_ms"],
            samples=[] if fault else samples,
        )
        if fault:
            out[phase]["read_error"] = fault
    return result


def acquire(
    port,
    station,
    names,
    metadata,
    confirm,
    clock=time.monotonic,
    wait=time.sleep,
    *,
    started=None,
):
    """Collect five stationary observations per pose. Port is a bounded serial transport."""
    validate_map(station)
    if (
        len(set(names)) != len(names)
        or not names
        or any(j not in station["joints"] for j in names)
    ):
        raise ValueError("Unknown, duplicate or empty joint selection")
    record = dict(metadata, schema=WIRE, station=station, windows=[])
    if started is None:
        started = clock()

    def elapsed():
        return int(round((clock() - started) * 1000))

    for name in names:
        request = position_request(station["joints"][name]["bus_id"])
        for phase, degrees in PHASES.items():
            if confirm(name, degrees) != "HELD":
                raise ValueError("Fixture pose not confirmed; stopped.")
            start = elapsed()
            exchanges = []
            transport_error = None
            for n in range(5):
                if n:
                    wait(0.08)
                try:
                    port.reset_input_buffer()
                    if port.write(request) != len(request):
                        raise OSError("Incomplete serial READ request")
                    reply = port.read(8)
                except OSError:
                    transport_error = "Local serial transport interrupted"
                    break
                exchanges.append(dict(t_ms=elapsed(), tx=request.hex(), rx=reply.hex()))
                try:
                    position_reply(JOINT_IDS[name], reply)
                except ValueError:
                    break
            record["windows"].append(
                dict(
                    run_id=record["run_id"],
                    joint=name,
                    phase=phase,
                    fixture_confirmed=True,
                    start_ms=start,
                    end_ms=elapsed(),
                    exchanges=exchanges,
                )
            )
            if transport_error:
                record["windows"][-1]["transport_error"] = transport_error
                record["duration_ms"] = elapsed()
                return record
    record["duration_ms"] = elapsed()
    return record


def main(argv=None):
    cmd = argparse.ArgumentParser(description=__doc__)
    actions = cmd.add_subparsers(dest="command", required=True)
    cap = actions.add_parser(
        "capture", help="Read from one explicitly named local serial port."
    )
    cap.add_argument("--port", required=True)
    cap.add_argument("--station", type=Path, required=True)
    cap.add_argument("--unit-id", required=True)
    cap.add_argument("--firmware", required=True)
    cap.add_argument("--hardware-revision", required=True)
    cap.add_argument(
        "--joint",
        choices=JOINT_IDS,
        action="append",
        help="Repeat or omit for every mapped joint.",
    )
    cap.add_argument(
        "--out", type=Path, required=True, help="New path for the complete wire record."
    )
    dec = actions.add_parser(
        "decode", help="Offline conversion into an inspection-input/1 record."
    )
    dec.add_argument("wire", type=Path)
    dec.add_argument("--out", type=Path, required=True)
    args = cmd.parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError("Choose a new output path")
        if args.command == "decode":
            _save(args.out, decode(read_input(args.wire)))
        else:
            if not sys.stdin.isatty():
                raise ValueError("Live acquisition needs an operator at the fixture")
            station = validate_map(read_input(args.station))
            try:
                from serial import Serial
            except ImportError:
                raise ValueError(
                    "Install the hardware extra to open a serial port"
                ) from None

            def held(name, degrees):
                return input(
                    f"Hold {name} at the independently marked {degrees:+d}° pose; type HELD: "
                ).strip()

            meta = dict(
                unit_id=args.unit_id,
                run_id=str(uuid4()),
                firmware=args.firmware,
                hardware_revision=args.hardware_revision,
                source="hardware",
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            with Serial(
                args.port, baudrate=1_000_000, timeout=0.12, write_timeout=0.12
            ) as port:
                wire = acquire(
                    port, station, args.joint or list(station["joints"]), meta, held
                )
            _save(args.out, wire)
            if any(w.get("transport_error") for w in wire["windows"]):
                raise ValueError(
                    f"Serial transport interrupted. Partial wire record saved to {args.out}"
                )
        print(args.out)
    except (KeyError, ValueError, TypeError, OSError, EOFError) as exc:
        cmd.exit(1, f"intake-capture: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
