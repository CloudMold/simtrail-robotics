"""Collect one first-boot session using an already configured, read-only station.

Integrate this example in the station process that owns the open no-echo servo
transport, the IMU and both foot switch readers. Nothing in this module opens a
device, runs auto-calibration, changes torque or clears an IMU tare.

    wire, capture = acquire_complete(
        port, station_map, unit_id=serial_number, firmware=firmware,
        hardware_revision=body_revision, source="hardware",
        confirm_joint=confirm_joint_on_fixture, confirm_pose=confirm_sensor_fixture,
        read_sample=read_new_sensor_frame,
    )

Here the names on the right are supplied by the station, not SimTrail APIs.
confirm_joint(joint, angle_deg) and confirm_pose(group, phase) return "HELD"
only after an operator independently verifies the current fixture pose.
read_sample(group, run_id, unit_id) returns a Reading from a fresh sensor frame.
For IMU read static proper acceleration **including gravity**, in documented
body +X forward/+Y left/+Z up, in m/s². A stationary level duck reads about
[0, 0, +9.81]. For feet return two simultaneous logical switch states [L, R].
Sequence and acquisition time belong to the new frame from this run; repolling
a cached object or timestamping an old value on receipt is not a new frame.

Use the same station monotonic clock for serial and sensor timestamps. A device
with a separate clock needs a verified mapping into that domain before use.
With an adapter that polls fresh hardware, timestamp the actual new read on
that clock. Bind this process to one physical unit and station fixture for the
whole run. No API here accepts a prior joint file or unrelated sensor session.
Save the wire trace and completed capture under new paths with json.dump and
open(..., "x"), then run: simtrail intake run capture.json --db local.sqlite3.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import time
from uuid import uuid4

from simtrail.intake_capture import acquire, decode, validate_map
from simtrail.inspection import FOOT_STATES, IMU_POSES


@dataclass(frozen=True)
class Reading:
    run_id: str
    unit_id: str
    sequence: int
    acquired_s: float
    quantity: str
    values: tuple


def acquire_complete(
    port,
    station_map,
    *,
    unit_id,
    firmware,
    hardware_revision,
    source,
    confirm_joint,
    confirm_pose,
    read_sample: Callable[[str, str, str], Reading],
    clock=time.monotonic,
    wait=time.sleep,
):
    """Capture joints and sensor windows together, returning (joint wire, full input).

    Include two nonempty revisioned station-map fields: imu_reference_id and
    feet_reference_id. They identify the verified sensor remaps, gravity/units
    and switch polarity/ordering. The existing station map digest binds these
    to subsequent comparisons. The reference labels are operator declarations.
    """
    validate_map(station_map)
    for field in ("imu_reference_id", "feet_reference_id"):
        if (
            not isinstance(station_map.get(field), str)
            or not station_map[field].strip()
        ):
            raise ValueError(f"Missing verified station mapping: {field}")
    if source not in ("hardware", "synthetic"):
        raise ValueError("Declare the actual acquisition source")
    for name, value in (
        ("unit_id", unit_id),
        ("firmware", firmware),
        ("hardware_revision", hardware_revision),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing {name}")
    run_id = str(uuid4())
    meta = dict(
        unit_id=unit_id,
        run_id=run_id,
        firmware=firmware,
        hardware_revision=hardware_revision,
        source=source,
        recorded_at=datetime.now(timezone.utc).isoformat(),
    )
    start = clock()
    wire = acquire(
        port,
        station_map,
        list(station_map["joints"]),
        meta,
        confirm_joint,
        clock,
        wait,
        started=start,
    )
    capture = decode(wire)

    def elapsed(at):
        return round((at - start) * 1000)

    for group, phases, quantity in (
        ("imu", IMU_POSES, "body_specific_force_mps2"),
        ("feet", FOOT_STATES, "foot_switches_left_right"),
    ):
        last_sequence = -1
        last_time = -math.inf
        for phase in phases:
            held = confirm_pose(group, phase) == "HELD"
            opened = clock()
            samples = []
            if held:
                for i in range(5):
                    if i:
                        wait(0.08)
                    reading = read_sample(group, run_id, unit_id)
                    if not isinstance(reading, Reading) or (
                        reading.run_id,
                        reading.unit_id,
                    ) != (run_id, unit_id):
                        raise ValueError(
                            "Sensor observation belongs to a different unit or run"
                        )
                    if reading.quantity != quantity:
                        raise ValueError(f"Expected sensor quantity {quantity}")
                    if (
                        type(reading.sequence) is not int
                        or reading.sequence <= last_sequence
                    ):
                        raise ValueError("Repeated or out-of-order sensor frame")
                    t = reading.acquired_s
                    if (
                        type(t) not in (float, int)
                        or not opened <= t <= clock()
                        or t <= last_time
                    ):
                        raise ValueError(
                            "Sensor acquisition timestamp is stale or uses another clock"
                        )
                    values = reading.values
                    if not isinstance(values, (list, tuple)) or not (
                        group == "imu"
                        and len(values) == 3
                        and all(
                            type(x) in (float, int) and math.isfinite(x) for x in values
                        )
                        or group == "feet"
                        and len(values) == 2
                        and all(type(x) is bool for x in values)
                    ):
                        raise ValueError(f"Invalid {group} sample representation")
                    last_sequence, last_time = reading.sequence, t
                    samples.append([elapsed(t), list(values)])
            capture[group][phase] = {
                "run_id": run_id,
                "fixture_confirmed": held,
                "start_ms": elapsed(opened),
                "end_ms": elapsed(clock()),
                "samples": samples,
            }
    capture["duration_ms"] = elapsed(clock())
    return wire, capture
