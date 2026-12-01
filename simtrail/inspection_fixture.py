"""Generate fictional first-boot recordings for exercising the inspection workflow.

The channel names come from Open Duck Mini V2's published 14-actuator MuJoCo
model. No motion is commanded and no robot, simulation or hardware log is read.
"""

import argparse
import json
from pathlib import Path


# Fixed independently of the evaluator so a missing/renamed profile channel
# will surface in a fixture test. These are logical names, not servo bus IDs.
JOINTS = (
    "left_hip_yaw",
    "left_hip_roll",
    "left_hip_pitch",
    "left_knee",
    "left_ankle",
    "neck_pitch",
    "head_pitch",
    "head_yaw",
    "head_roll",
    "right_hip_yaw",
    "right_hip_roll",
    "right_hip_pitch",
    "right_knee",
    "right_ankle",
)
STATES = {
    "free": [False, False],
    "left": [True, False],
    "right": [False, True],
    "both": [True, True],
}
GRAVITY = {"level": (0, 0, 9.81), "nose_up": (9.81, 0, 0), "left_up": (0, 9.81, 0)}
CAPTURES = (
    ("healthy", "DUCK-DEMO-001", "demo-001-initial", "2026-12-01T09:00:00Z"),
    ("faulty", "DUCK-DEMO-002", "demo-002-initial", "2026-12-01T09:10:00Z"),
    ("repaired", "DUCK-DEMO-002", "demo-002-retest", "2026-12-01T10:10:00Z"),
    ("incomplete", "DUCK-DEMO-003", "demo-003-initial", "2026-12-01T11:00:00Z"),
)


def example_captures():
    """Return four new, JSON-compatible synthetic capture dictionaries."""
    captures = {}
    for sample_number, (name, unit, run, time) in enumerate(CAPTURES):
        capture = {
            "schema": "simtrail.inspection-input/1",
            "profile": "open-duck-mini-v2-fixture/1",
            "unit_id": unit,
            "run_id": run,
            "firmware": "demo-fw-1",
            "fixture_id": "demo-jig-a",
            "hardware_revision": "demo-body-r1",
            "fixture_revision": "demo-jig-r1",
            "recorded_at": time,
            "source": "synthetic",
            "joints": {},
            "imu": {},
            "feet": {},
        }
        next_start_ms = 6000
        jitter = (-0.10, 0.03, -0.02, 0.04, 0.10)
        # Distinct acquisition values for the retest and initial run.
        variation = 1 + 0.05 * sample_number

        def window(values):
            nonlocal next_start_ms
            start = next_start_ms
            next_start_ms += 6000
            return {
                "run_id": run,
                "fixture_confirmed": True,
                "start_ms": start,
                "end_ms": start + 200,
                "samples": [[start + 50 * i, value] for i, value in enumerate(values)],
            }

        for joint in JOINTS:
            offset = 8.0 if name == "faulty" and joint == "right_knee" else 0.0
            capture["joints"][joint] = {
                stage: window(
                    [round(reference + offset + variation * err, 4) for err in jitter]
                )
                for stage, reference in (
                    ("zero", 0.0),
                    ("positive", 12.0),
                    ("negative", -12.0),
                )
            }
        for stage, vector in GRAVITY.items():
            x, y, z = vector
            if name == "faulty":
                y, z = -y, -z  # A 180-degree rotation about the X axis.
            capture["imu"][stage] = window(
                [[round(x + err * 0.1 * variation, 5), y, z] for err in jitter]
            )
        for stage, (left, right) in STATES.items():
            capture["feet"][stage] = window(
                [[left, right or name == "faulty"] for _ in jitter]
            )
        capture["duration_ms"] = next_start_ms
        if name == "incomplete":
            capture["joints"]["right_knee"]["positive"]["run_id"] = "unrelated-run"
            del capture["imu"]["left_up"]
            capture["feet"]["both"]["fixture_confirmed"] = False
        captures[name] = capture
    return captures


def export_examples(destination):
    """Write raw observations only. Refuse to overwrite an existing directory."""
    captures = example_captures()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    for name, capture in captures.items():
        path = destination / (name + ".json")
        path.write_text(
            json.dumps(capture, separators=(",", ":"), allow_nan=False) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="New directory for the four synthetic JSON files.",
    )
    export_examples(parser.parse_args().out)
