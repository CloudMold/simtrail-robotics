"""Build a complete fictional optical reader study with the installed SimTrail package."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from simtrail import quality_readers
from simtrail.quality_reader_sheet import render

WIDTH, HEIGHT = 112, 48
PERIOD_NS = 40_000_000
READERS = ("reader-a", "reader-b")
CASES = ("clear", "boundary", "late", "obscured")
IDENTITY = {
    "source": "synthetic",
    "unit_id": "fictional-slider",
    "firmware": "animation-1",
    "hardware_revision": "drawing-1",
    "fixture_id": "rendered-rail",
    "fixture_revision": "1",
}


def write_json(path, document):
    path.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def frame(case, index):
    image = bytearray([33]) * (WIDTH * HEIGHT)

    def rectangle(left, top, right, bottom, shade):
        line = bytes([shade]) * (right - left)
        for y in range(top, bottom):
            image[y * WIDTH + left : y * WIDTH + right] = line

    # The circular indicator and the slider share the same simulated exposure.
    for y in range(8, 29):
        for x in range(8, 29):
            radius_squared = (x - 18) ** 2 + (y - 18) ** 2
            if radius_squared <= 100:
                image[y * WIDTH + x] = (
                    120 if radius_squared > 64 else (247 if index >= 2 else 55)
                )
    rectangle(36, 17, 106, 35, 68)
    rectangle(36, 35, 106, 37, 187)
    # The two fixed bright ticks mark the crossing line at x=73.
    rectangle(73, 11, 75, 17, 245)
    rectangle(73, 36, 75, 43, 245)

    right, blur = 65, 0
    if (case == "clear" and index >= 4) or (case == "late" and index >= 8):
        right = 86
    elif case == "boundary" and index >= 4:
        right, blur = {4: (70, 6), 5: (72, 5), 6: (73, 4)}.get(index, (85, 0))
    rectangle(right - 17, 20, right, 32, 223)
    rectangle(right - 16, 21, right - 13, 31, 150)
    for offset in range(blur):
        rectangle(right + offset, 20, right + offset + 1, 32, 178 - 18 * offset)

    if case == "obscured" and index >= 2:
        rectangle(38, 16, 104, 36, 103)
        for x in range(42, 100, 8):
            rectangle(x, 16, x + 2, 36, 126)
    return base64.b64encode(image).decode("ascii")


def source_document(case):
    return {
        "schema": "simtrail.frame-sequence/1",
        **IDENTITY,
        "case_id": case,
        "clock_id": "synthetic-frame-clock",
        "width": WIDTH,
        "height": HEIGHT,
        "frames": [
            {"timestamp_ns": i * PERIOD_NS, "gray8_b64": frame(case, i)}
            for i in range(10)
        ],
    }


def sample_response(plan, reader, round_number, plan_sha256):
    # These human choices are deliberately scripted. A sees the faint leading
    # edge earlier than B. Both move their mark on a repeat reading.
    edge_frames = {"reader-a": (4, 5), "reader-b": (7, 6)}
    picks = {
        "clear": 4,
        "boundary": edge_frames[reader][round_number - 1],
        "late": 8,
        "obscured": None,
    }
    return {
        "schema": "simtrail.reader-sheet/1",
        "plan_sha256": plan_sha256,
        "reader_id": reader,
        "round_number": round_number,
        "session_id": f"scripted-{reader}-{round_number}",
        "annotations": [
            {
                "case_token": quality_readers.case_token(
                    plan, reader, round_number, case
                ),
                "stimulus_frame": 2,
                "response_frame": picks[case],
            }
            for case in CASES
        ],
    }


def build(directory):
    evidence, blind, responses = (
        directory / name for name in ("evidence", "blind", "responses")
    )
    for path in (evidence, blind, responses):
        path.mkdir()
    plan = {
        "schema": "simtrail.reader-plan/1",
        "study_id": "fictional-slider-reader-study",
        **IDENTITY,
        "readers": list(READERS),
        "rounds": 2,
        "deadline_ns": 135_000_000,
        "stimulus_definition": "Mark the first frame where the circular lamp at left is brightly lit.",
        "response_definition": "Mark the first frame where the right edge of the slider visibly crosses the fixed ticks. Leave the response unreadable if the slider is covered.",
        "cases": [],
    }
    for case in CASES:
        path = evidence / f"{case}.json"
        write_json(path, source_document(case))
        plan["cases"].append(
            {
                "case_id": case,
                "source_ref": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    write_json(directory / "plan.json", plan)
    sheets = []
    for reader in READERS:
        for round_number in (1, 2):
            packet = quality_readers.reader_packet(
                plan, reader, round_number, evidence_root=evidence
            )
            stem = f"{reader}-round-{round_number}"
            (blind / f"{stem}.html").write_text(render(packet), encoding="utf-8")
            sheet = sample_response(plan, reader, round_number, packet["plan_sha256"])
            write_json(responses / f"{stem}.json", sheet)
            sheets.append(sheet)

    report = quality_readers.evaluate(plan, sheets, evidence_root=evidence)
    expected = {
        "study_id": plan["study_id"],
        "source": plan["source"],
        "status": report["status"],
        "expected_reads": report["expected_reads"],
        "scored_reads": report["scored_reads"],
        "missing_reads": report["missing_reads"],
        "cases": {
            case["case_id"]: {
                "verdicts": [r["status"] for r in case["reads"]],
                "within_reader_spread_ns": {
                    w["reader_id"]: w["point_spread_ns"] for w in case["within_reader"]
                },
                "max_paired_difference_ns": case["between_readers"][0][
                    "max_point_difference_ns"
                ],
                "threshold_overlaps": sum(
                    r["reason"] == "threshold_overlap" for r in case["reads"]
                ),
                "decision_conflict": case["decision_conflict"],
            }
            for case in report["cases"]
        },
    }
    write_json(directory / "expected.json", expected)
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty output directory.")
    output = parser.parse_args().directory.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=output.parent) as temporary:
        prepared = Path(temporary) / "study"
        prepared.mkdir()
        result = build(prepared)
        prepared.replace(output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
