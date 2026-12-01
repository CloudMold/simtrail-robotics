import copy
import json

import pytest

from simtrail import intake_capture as grab
from simtrail.inspection import evaluate


STATION = {
    "schema": "simtrail.sts3215-fixture/1",
    "fixture_id": "simulated-test-jig",
    "fixture_revision": "r1",
    "reference_id": "fictional-ref",
    "joints": {"left_knee": {"bus_id": 23, "zero_tick": 4065, "sign": 1}},
}
META = {
    "unit_id": "TEST-ONLY",
    "firmware": "sim-fw",
    "hardware_revision": "sim-v2",
    "run_id": "wire-replay-1",
    "source": "synthetic",
    "recorded_at": "2026-12-01T00:00:00Z",
}


class Clock:
    now = 0.0

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds


def status_frame(servo_id, position, status=0):
    body = bytes((servo_id, 4, status)) + position.to_bytes(2, "little")
    return bytes((255, 255)) + body + bytes((255 - (sum(body) % 256),))


class Meter:
    def __init__(self):
        self.sent = []
        self.position = 0

    def reset_input_buffer(self):
        pass

    def write(self, request):
        self.sent.append(request)
        return len(request)

    def read(self, size):
        assert size == 8
        return status_frame(23, self.position)


def recording():
    clock = Clock()
    device = Meter()

    def hold(name, angle):
        assert name == "left_knee"
        device.position = (4065 + round(angle * 4096 / 360)) % 4096
        clock.wait(1)
        return "HELD"

    record = grab.acquire(device, STATION, ["left_knee"], META, hold, clock, clock.wait)
    return record, device


def test_end_to_end_fragment_decodes_wrapped_single_turn_position(tmp_path):
    wire, device = recording()
    assert device.sent == [bytes.fromhex("ffff1704023802a8")] * 15
    path, capture = tmp_path / "wire.json", tmp_path / "capture.json"
    path.write_text(json.dumps(wire))
    assert grab.main(["decode", str(path), "--out", str(capture)]) == 0
    result = json.loads(capture.read_text())
    assert result["source"] == "synthetic"
    assert result["imu"] == result["feet"] == {}
    assert set(result["joints"]) == {"left_knee"}
    for phase, angle in grab.PHASES.items():
        window = result["joints"]["left_knee"][phase]
        assert window["fixture_confirmed"] and window["run_id"] == wire["run_id"]
        assert [t for t, v in window["samples"]] == [
            window["start_ms"] + n * 80 for n in range(5)
        ]
        assert all(abs(v - angle) <= 360 / 4096 for _, v in window["samples"])
    inspection = evaluate(result)
    assert inspection["status"] == "INCONCLUSIVE"
    assert (
        next(c for c in inspection["checks"] if c["id"] == "joint.left_knee")["status"]
        == "PASS"
    )
    with pytest.raises(SystemExit):
        grab.main(["decode", str(path), "--out", str(capture)])


@pytest.mark.parametrize(
    "reply",
    [
        b"",
        b"\xff",
        status_frame(22, 2048),
        status_frame(23, 2048, 32),
        status_frame(23, 0x8001),
        status_frame(23, 5000),
        b"\xff\xff\x17\x04\x00\x00\x08\x00",
    ],
)
def test_rejected_status_packet_invalidates_entire_pose(reply):
    wire, _ = recording()
    wire["windows"][0]["exchanges"][2]["rx"] = reply.hex()
    window = grab.decode(wire)["joints"]["left_knee"]["zero"]
    assert window["samples"] == [] and window["read_error"]


def test_trace_validates_physical_id_read_address_and_duplicate_pose():
    wire, _ = recording()
    wire["windows"].append(copy.deepcopy(wire["windows"][0]))
    with pytest.raises(ValueError, match="Duplicate"):
        grab.decode(wire)
    wire["windows"].pop()
    wire["windows"][0]["exchanges"][0]["tx"] = "ffff"
    with pytest.raises(ValueError, match="request"):
        grab.decode(wire)
    wrong = copy.deepcopy(STATION)
    wrong["joints"]["left_knee"]["bus_id"] = 254
    with pytest.raises(ValueError, match="bus ID"):
        grab.validate_map(wrong)


def test_fixture_map_change_alters_revision_identity():
    wire, _ = recording()
    other = copy.deepcopy(wire)
    other["station"]["joints"]["left_knee"]["sign"] = -1
    assert (
        grab.decode(other)["fixture_revision"] != grab.decode(wire)["fixture_revision"]
    )
    other["source"] = "demo-as-live"
    with pytest.raises(ValueError, match="source"):
        grab.decode(other)


def test_refuses_spliced_run_and_duplicate_json_keys(tmp_path):
    wire, _ = recording()
    wire["windows"][0]["run_id"] = "from-another-robot"
    with pytest.raises(ValueError, match="run"):
        grab.decode(wire)
    path = tmp_path / "ambiguous.json"
    path.write_text('{"schema":"n/a","schema":"other"}')
    with pytest.raises(SystemExit, match="1"):
        grab.main(["decode", str(path), "--out", str(tmp_path / "out.json")])
    assert not (tmp_path / "out.json").exists()


def test_read_position_over_emulated_serial_line():
    """Exercise pyserial and the byte protocol using a virtual terminal, without hardware."""
    import os
    import threading

    if os.name != "posix":
        pytest.skip("POSIX pseudo-terminal test")
    serial = pytest.importorskip("serial")
    master, slave = os.openpty()
    request = grab.position_request(23)
    replies = [4065] * 5 + [106] * 5 + [3928] * 5
    captured_requests = []

    def emulator():
        for pos in replies:
            packet = b""
            while len(packet) < len(request):
                packet += os.read(master, len(request) - len(packet))
            captured_requests.append(packet)
            os.write(master, status_frame(23, pos))

    thread = threading.Thread(target=emulator, daemon=True)
    try:
        # A PTY has no physical baud clock. macOS PTYs reject the custom 1 Mbaud ioctl.
        with serial.Serial(
            os.ttyname(slave), baudrate=115200, timeout=0.6, write_timeout=0.6
        ) as port:
            thread.start()
            clock = Clock()

            def confirm(*args):
                clock.wait(1)
                return "HELD"

            data = grab.acquire(
                port, STATION, ["left_knee"], META, confirm, clock, clock.wait
            )
            assert grab.decode(data)["joints"]["left_knee"]["negative"]["samples"][-1][
                1
            ] == pytest.approx(-12, abs=0.1)
            thread.join(1)
            assert not thread.is_alive()
    finally:
        os.close(master)
        os.close(slave)
    assert captured_requests == [request] * 15


def test_unplug_saves_completed_holds_but_never_scores_interrupted_hold():
    clock = Clock()

    class Unplugged(Meter):
        def read(self, size):
            if len(self.sent) == 10:
                raise OSError("device unplugged")
            return super().read(size)

    def hold(*_):
        clock.wait(1)
        return "HELD"

    raw = grab.acquire(
        Unplugged(), STATION, ["left_knee"], META, hold, clock, clock.wait
    )
    assert len(raw["windows"]) == 2
    poses = grab.decode(raw)["joints"]["left_knee"]
    assert len(poses["zero"]["samples"]) == 5
    assert poses["positive"]["samples"] == []
    assert poses["positive"]["read_error"] == "Local serial transport interrupted"
