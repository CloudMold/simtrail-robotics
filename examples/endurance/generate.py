"""Generate three fictional operating runs with equal window endpoints and replay their originals."""

import argparse
import hashlib
import json
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from simtrail import endurance, endurance_evidence
from simtrail.endurance_report import render

SECOND = 1_000_000_000
START_NS = 87 * SECOND
DURATION = 24 * SECOND
TICKS = (0, 4, 8, 12, 16, 20, 24)
ACQUISITIONS = {
    "complete": "aa024a84-bc34-4b4b-8f34-fc395ed08554",
    "gap": "2d844f76-a869-4d62-9ce2-b4c5d94ac0c5",
    "increment": "52467df4-de82-45e1-9137-12f9d2232418",
}
IDENTITY = {
    "source": "synthetic",
    "model": "fictional-optical-feeder",
    "profile": "display-bench",
    "unit_id": "example-feeder-04",
    "hardware_revision": "virtual-housing-r1",
    "firmware": "sim-counter-1",
    "fixture_id": "virtual-optical-test",
    "fixture_revision": "1",
    "configuration": "single-gate",
    "clock_id": "fixture-steady-clock",
}
CONDITIONS = {
    "workload_id": "scripted-even-feed",
    "power_id": "simulated-fixed-supply",
    "environment_id": "virtual-room",
}
CHANNELS = [
    {
        "id": "rejects",
        "kind": "counter",
        "quantity": "rejected commands",
        "unit": "events",
        "method": "monotonic-accumulator",
        "definition": "Retained count of rejected commands within one counter epoch.",
        "use": "required",
        "max_delta": 0,
    },
    {
        "id": "edge",
        "kind": "gauge",
        "quantity": "gate edge displacement",
        "unit": "um",
        "method": "periodic-position-read",
        "definition": "Gate edge displacement at each sampled instant.",
        "use": "reference",
        "lower": 60,
        "upper": 65,
    },
]


def save(root, ref, raw):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def document(root, ref, obj):
    return save(
        root,
        ref,
        (
            json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode(),
    )


def generate_run(root, name):
    root.mkdir()
    run = "fictional-" + name
    reg = {
        "schema": "simtrail.endurance-registration/1",
        **IDENTITY,
        "run_id": run,
        **CONDITIONS,
        "duration_ns": DURATION,
        "max_gap_ns": 6 * SECOND,
        "channels": CHANNELS,
    }
    method_docs = {}
    for ch in CHANNELS:
        cid = ch["id"]
        description = (
            f"Software fixture method for {cid}: {ch['definition']} "
            + (
                "The counter epoch remains constant for this run."
                if ch["kind"] == "counter"
                else "Record one position at each displayed sample."
            )
        ).encode()
        method = save(root, f"qualification/{cid}-method.txt", description)
        criterion = f"Fictional software example for {cid}: " + (
            "allowed increase 0"
            if ch["kind"] == "counter"
            else "observed position 60..65 um"
        )
        threshold = save(root, f"qualification/{cid}-criterion.txt", criterion.encode())
        method_docs[cid] = {"method_evidence": method, "threshold_evidence": threshold}
    conditions = {
        k: save(
            root,
            f"qualification/{k}.txt",
            f"Simulated test condition {k} = {v}.".encode(),
        )
        for k, v in CONDITIONS.items()
    }
    qual = document(
        root,
        "qualification/description.json",
        {
            "schema": "simtrail.endurance-qualification/1",
            "policy_sha256": endurance.policy_digest(reg),
            "approved_by": "scripted-example-operator",
            "channels": method_docs,
            "conditions": conditions,
        },
    )
    reg["qualification"] = qual
    registration = document(root, "registration.json", reg)
    begin = document(
        root,
        "start.json",
        {
            "schema": "simtrail.endurance-start/1",
            "registration_sha256": registration["sha256"],
            "acquisition_id": ACQUISITIONS[name],
            "recorded_at": "2026-02-10T09:00:00Z",
            **IDENTITY,
            "run_id": run,
            "boot_id": "synthetic-boot-1",
            "start_ns": START_NS,
            "first_seq": 28,
        },
    )
    samples = []
    for i, tick in enumerate(TICKS):
        if name == "gap" and tick in (8, 12):
            continue
        count = 13 + (2 if name == "increment" and tick >= 12 else 0)
        samples.append(
            {
                "acquisition_id": ACQUISITIONS[name],
                "run_id": run,
                "seq": 28 + len(samples),
                "t_ns": START_NS + tick * SECOND,
                "boot_id": "synthetic-boot-1",
                "dropped_total": 0,
                "conditions": CONDITIONS,
                "channels": {
                    "rejects": {
                        "valid": True,
                        "value": count,
                        "epoch": "counter-epoch-A",
                    },
                    "edge": {
                        "valid": True,
                        "value": (61, 63, 62, 61, 64, 62, 61)[i],
                        "epoch": None,
                    },
                },
            }
        )
    raw = save(
        root,
        "samples.jsonl",
        "".join(
            json.dumps(row, separators=(",", ":")) + "\n" for row in samples
        ).encode(),
    )
    receipt = document(
        root,
        "acquisition.json",
        {
            "schema": "simtrail.endurance-acquisition/1",
            "start": begin,
            "raw": raw,
            "format": "jsonl",
            "complete": True,
            "end_ns": START_NS + DURATION,
            "last_seq": samples[-1]["seq"],
            "row_count": len(samples),
            "ended_at": "2026-02-10T09:00:24Z",
        },
    )
    frozen, report = endurance_evidence.build_endurance(
        registration["ref"],
        receipt["ref"],
        expected_registration_sha256=registration["sha256"],
        evidence_root=root,
        run_id=run,
    )
    index = document(root, "index.json", frozen)
    result = endurance_evidence.replay_endurance(
        index["ref"],
        expected_index_sha256=index["sha256"],
        expected_registration_sha256=registration["sha256"],
        evidence_root=root,
    )
    if report != result:
        raise ValueError("Indexed endurance evidence changed during replay.")
    document(root, "report.json", report)
    for language in ("zh", "en"):
        (root / f"report.{language}.html").write_text(
            render(report, language=language), encoding="utf-8"
        )
    return report


def comparison(results):
    markers = {
        "complete": "连续记录 / Continuous",
        "gap": "中段缺失 / Gap",
        "increment": "计数新增 / Increment",
    }
    rows = []
    for key, r in results.items():
        counter = next(ch for ch in r["channels"] if ch["id"] == "rejects")
        cov = r["coverage"]
        rows.append(
            f'<tr><th scope="row">{markers[key]}</th><td>{r["duration_ns"] // SECOND} s</td><td>{cov["covered_ns"] // SECOND} s</td><td>{counter["first_value"]} → {counter["last_value"]}</td><td>{escape(r["status"])}</td></tr>'
        )
    return Template(
        Path(__file__).with_name("example-template.html").read_text(encoding="utf-8")
    ).substitute(rows="".join(rows))


def build(root):
    results = {name: generate_run(root / name, name) for name in ACQUISITIONS}
    (root / "example.html").write_text(comparison(results), encoding="utf-8")
    summary = {
        name: {
            k: r[k] for k in ("status", "physical_status", "duration_ns", "coverage")
        }
        for name, r in results.items()
    }
    document(root, "summary.json", summary)
    return {name: r["status"] for name, r in results.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty directory.")
    output = parser.parse_args().directory.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=output.parent) as temp:
        root = Path(temp) / "example"
        root.mkdir()
        result = build(root)
        root.replace(output)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
