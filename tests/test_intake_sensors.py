"""No device access: condition the exact wire parser on synthetic register replies."""

from dataclasses import replace

import pytest

from examples.duck_checkup_sensors import Reading, acquire_complete
from simtrail.inspection import evaluate
from simtrail.intake_capture import JOINT_IDS, position_request


def acquire_station(*, alter_first=None, unconfirmed=None):
    now = 1000.0
    pose_deg = 0
    stage = ""
    seq = 0
    run_ids = set()
    writes = []

    def clock():
        return now

    def wait(seconds):
        nonlocal now
        now += seconds

    def joint_held(name, degrees):
        nonlocal pose_deg
        pose_deg = degrees
        wait(1)
        return "HELD"

    def sensor_held(group, phase):
        nonlocal stage
        stage = phase
        wait(1)
        return "SKIP" if (group, phase) == unconfirmed else "HELD"

    class Port:
        def reset_input_buffer(self):
            pass

        def write(self, packet):
            assert packet == position_request(packet[2])
            writes.append(packet[2])
            return len(packet)

        def read(self, size):
            wait(0.001)
            position = 2048 + round(pose_deg * 4096 / 360)
            body = bytes((writes[-1], 4, 0)) + position.to_bytes(2, "little")
            return bytes((255, 255)) + body + bytes((255 - (sum(body) & 255),))

    def read_sample(group, run, unit):
        nonlocal seq
        seq += 1
        run_ids.add(run)
        wait(0.001)
        if group == "imu":
            vector = {
                "level": (0, 0, 9.81),
                "nose_up": (9.81, 0, 0),
                "left_up": (0, 9.81, 0),
            }[stage]
            quantity = "body_specific_force_mps2"
        else:
            vector = {
                "free": (False, False),
                "left": (True, False),
                "right": (False, True),
                "both": (True, True),
            }[stage]
            quantity = "foot_switches_left_right"
        sample = Reading(run, unit, seq, now, quantity, vector)
        return alter_first(sample) if seq == 2 and alter_first else sample

    station = {
        "schema": "simtrail.sts3215-fixture/1",
        "fixture_id": "synthetic",
        "fixture_revision": "1",
        "reference_id": "synthetic-gauge",
        "imu_reference_id": "demo-map-imu-r1",
        "feet_reference_id": "demo-switch-map-r1",
        "joints": {
            j: {"bus_id": addr, "sign": 1, "zero_tick": 2048}
            for j, addr in JOINT_IDS.items()
        },
    }
    wire, capture = acquire_complete(
        Port(),
        station,
        unit_id="FAKE-FULL-001",
        hardware_revision="demo-hw",
        firmware="demo-fw",
        source="synthetic",
        confirm_joint=joint_held,
        confirm_pose=sensor_held,
        read_sample=read_sample,
        clock=clock,
        wait=wait,
    )
    assert len(writes) == 14 * 3 * 5
    assert run_ids == {wire["run_id"]} == {capture["run_id"]}
    return wire, capture


def test_one_station_session_uses_one_origin_and_fresh_reads():
    wire, capture = acquire_station()
    assert capture["imu"]["level"]["start_ms"] >= wire["duration_ms"]
    assert capture["feet"]["both"]["end_ms"] <= capture["duration_ms"]
    assert evaluate(capture)["status"] == "PASS"


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"sequence": 1}, "Repeated"),
        ({"acquired_s": 1000.0}, "timestamp"),
        ({"acquired_s": 1e10}, "timestamp"),
        ({"unit_id": "OTHER"}, "different unit or run"),
        ({"run_id": "OLD"}, "different unit or run"),
        ({"quantity": "linear_acceleration_without_gravity"}, "quantity"),
        ({"values": (0, 0, float("nan"))}, "sample representation"),
    ],
)
def test_adapter_rejects_foreign_retagged_cached_and_wrong_stream_data(change, error):
    with pytest.raises(ValueError, match=error):
        acquire_station(alter_first=lambda reading: replace(reading, **change))


def test_unconfirmed_sensor_fixture_never_passes():
    _, capture = acquire_station(unconfirmed=("imu", "nose_up"))
    assert capture["imu"]["nose_up"]["samples"] == []
    assert evaluate(capture)["status"] == "INCONCLUSIVE"
