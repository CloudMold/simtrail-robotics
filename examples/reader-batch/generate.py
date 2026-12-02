"""Build four fictional optical-timing batches using only generated grayscale frames."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from simtrail import quality_readers, reader_batch_evidence, reader_registry
from simtrail.reader_batch_report import render

MS = 1_000_000
READERS = ["observer-a", "observer-b"]
TRIALS = [f"trial-{i:02d}" for i in range(1, 21)]
IDENTITY = {
    "source": "synthetic",
    "unit_id": "fictional-optical-shutter",
    "firmware": "sim-animation-1",
    "hardware_revision": "sim-shutter-1",
    "fixture_id": "synthetic-light-table",
    "fixture_revision": "1",
}
STIMULUS = "First frame in which the left lamp is bright."
RESPONSE = "First frame in which the right aperture is bright."


def write_json(path, data):
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def acquisition(i, run_id, digest):
    # Each exposure series is simulated separately. Lamp brightness and shutter
    # reflectance vary by trial. Both changes occur in the same image and clock.
    if i < 17:
        response_frame = 4 + i % 2
    else:
        response_frame = (6, 9, 11)[i - 17]
    frames = []
    for k in range(13):
        pixels = bytearray([25] * 96)
        lamp = 216 + i if k >= 2 else 30 + i
        aperture = 235 - i if k >= response_frame else 55 + i
        for row in range(2, 6):
            pixels[12 * row + 1 : 12 * row + 4] = bytes([lamp]) * 3
            pixels[12 * row + 8 : 12 * row + 11] = bytes([aperture]) * 3
        frames.append(
            {
                "timestamp_ns": (i * 1000 + k * 10) * MS,
                "gray8_b64": base64.b64encode(pixels).decode("ascii"),
            }
        )
    return {
        "schema": "simtrail.frame-sequence/1",
        **IDENTITY,
        "case_id": TRIALS[i],
        "clock_id": "animation-clock",
        "batch_binding": {"run_id": run_id, "registration_sha256": digest},
        "width": 12,
        "height": 8,
        "frames": frames,
    }


def first_bright(sequence, x):
    for frame_number, frame in enumerate(sequence["frames"]):
        if base64.b64decode(frame["gray8_b64"])[3 * 12 + x] > 190:
            return frame_number
    return None


def scenario(folder, name, statistic, error_ns, omit_trial=False):
    folder.mkdir()
    evidence, responses = folder / "evidence", folder / "responses"
    evidence.mkdir()
    responses.mkdir()
    registration = {
        "schema": "simtrail.reader-batch-registration/1",
        **IDENTITY,
        "run_id": "fictional-shutter-" + name,
        "trial_ids": TRIALS,
        "readers": READERS,
        "rounds": 2,
        "stimulus_definition": STIMULUS,
        "response_definition": RESPONSE,
        "statistic": statistic,
        "deadline_ns": 73 * MS,
        "error_bound_ns": error_ns,
        "calibration": None,
    }
    reg_path = folder / "registration.json"
    write_json(reg_path, registration)
    receipt = reader_registry.register(
        folder.parent / "station.sqlite3", reg_path.read_bytes()
    )
    digest = receipt["registration_sha256"]
    (folder / "registration.sha256").write_text(digest + "\n", encoding="ascii")
    plan = {
        "schema": quality_readers.PLAN,
        **IDENTITY,
        "study_id": registration["run_id"],
        "stimulus_definition": STIMULUS,
        "response_definition": RESPONSE,
        "deadline_ns": registration["deadline_ns"],
        "readers": READERS,
        "rounds": 2,
        "cases": [],
    }
    marks = {}
    for i, trial in enumerate(TRIALS):
        if omit_trial and i == len(TRIALS) - 1:
            continue
        document = acquisition(i, registration["run_id"], digest)
        ref = trial + ".json"
        plan["cases"].append(
            {
                "case_id": trial,
                "source_ref": "evidence/" + ref,
                "sha256": write_json(evidence / ref, document),
            }
        )
        marks[trial] = (first_bright(document, 2), first_bright(document, 9))
    write_json(folder / "reader-plan.json", plan)
    sheet_refs = []
    for reader in READERS:
        for n in (1, 2):
            packet = quality_readers.reader_packet(
                plan, reader, n, evidence_root=folder
            )
            sheet = {
                "schema": quality_readers.SHEET,
                "plan_sha256": packet["plan_sha256"],
                "reader_id": reader,
                "round_number": n,
                "session_id": f"scripted-{name}-{reader}-{n}",
                "annotations": [
                    {
                        "case_token": quality_readers.case_token(
                            plan, reader, n, trial
                        ),
                        "stimulus_frame": first,
                        "response_frame": second,
                    }
                    for trial, (first, second) in marks.items()
                ],
            }
            path = responses / f"{reader}-r{n}.json"
            write_json(path, sheet)
            sheet_refs.append(path.relative_to(folder).as_posix())
    index, report = reader_batch_evidence.build_batch(
        "registration.json",
        "reader-plan.json",
        sheet_refs,
        expected_registration_sha256=digest,
        evidence_root=folder,
        run_id=registration["run_id"],
    )
    index_sha = write_json(folder / "batch-index.json", index)
    (folder / "batch-index.sha256").write_text(index_sha + "\n", encoding="ascii")
    write_json(folder / "report.json", report)
    (folder / "report.html").write_text(render(report), encoding="utf-8")
    return {
        k: report[k]
        for k in (
            "statistic",
            "rank",
            "expected_trials",
            "eligible_trials",
            "frame",
            "adjusted",
            "physical",
            "status",
        )
    }


def build(out):
    out.mkdir()
    summary = {
        name: scenario(out / name, name, stat, error, missing)
        for name, stat, error, missing in (
            ("p90-complete", "p90", 2 * MS, False),
            ("p95-overlap", "p95", 2 * MS, False),
            ("p90-missing", "p90", 2 * MS, True),
            ("p90-unbounded", "p90", None, False),
        )
    }
    write_json(out / "summary.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty output directory.")
    destination = parser.parse_args().directory.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and (
        not destination.is_dir() or any(destination.iterdir())
    ):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=destination.parent) as temp:
        prepared = Path(temp) / "study"
        summary = build(prepared)
        prepared.replace(destination)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
