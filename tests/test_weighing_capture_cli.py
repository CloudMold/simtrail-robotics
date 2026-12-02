"""Black-box CLI checks. Readings and station proofs are fictional fixtures."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_weighing_evidence import make_station

ROOT = Path(__file__).resolve().parents[1]


def invoke(*args, code=0):
    proc = subprocess.run(
        [sys.executable, "-m", "simtrail", "weighing", *map(str, args)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == code, (proc.stdout, proc.stderr)
    return proc.stdout


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def session(tmp_path):
    _, pin, receipt = make_station(tmp_path, source="synthetic", fmt="json")
    cap = load(tmp_path / receipt)
    args = [
        "--evidence-root",
        tmp_path,
        "--registration",
        tmp_path / "reg-r1.json",
        "--expect-registration-sha256",
        pin,
    ]
    prepared = tmp_path / "prepared"
    invoke("prepare", *args, "--out", prepared)
    form = load(prepared / "worksheet.json")
    form.update(
        {key: cap[key] for key in ("acquisition_id", "recorded_at", "operator_id")}
    )
    form.update(format="json", recording_method="operator_transcription")
    form["setups"] = [
        {
            "setup_id": s["setup_id"],
            **{
                key + "_ref": s[key]["ref"]
                for key in ("placement", "conditions", "footprint")
            },
        }
        for s in cap["setups"]
    ]
    readings = load(tmp_path / cap["raw"]["ref"])
    return args, form, readings


def evaluate(root, args, ref):
    idx = root / "index.json"
    raw = invoke("evaluate", *args, "--acquisition", ref, "--index-out", idx)
    return json.loads(raw), idx


def replay(root, idx):
    return json.loads(
        invoke(
            "replay",
            idx.name,
            "--evidence-root",
            root,
            "--expect-index-sha256",
            sha(idx),
        )
    )


def test_returned_entry_tracks_the_original_and_will_not_replace_it(tmp_path, session):
    args, form, readings = session
    entry = tmp_path / "operator.json"
    doc = {
        "schema": "simtrail.weighing-entry/1",
        "worksheet": form,
        "readings": readings,
    }
    write(entry, doc)
    acquired = tmp_path / "acquisition.json"
    call = ["record", *args, "--entry", entry.name]
    first = entry.read_bytes()
    invoke(*call, "--out", entry, code=2)
    assert entry.read_bytes() == first
    invoke(*call, "--out", acquired)
    assert load(acquired)["raw"] == {"ref": entry.name, "sha256": sha(entry)}
    initial, idx = evaluate(tmp_path, args, acquired.name)
    assert initial["status"] == "PASS" and initial["physical_status"] == "INCONCLUSIVE"
    assert replay(tmp_path, idx) == initial
    saved = acquired.read_bytes()
    doc["readings"][0]["value"] = "900"
    write(entry, doc)
    assert replay(tmp_path, idx)["status"] == "INCONCLUSIVE"
    invoke(*call, "--out", acquired, code=2)
    assert acquired.read_bytes() == saved


def test_blank_entry_readings_remain_unknown(tmp_path, session):
    args, form, readings = session
    for row in readings:
        row["value"] = None
    entry = tmp_path / "blank.json"
    write(
        entry,
        {
            "schema": "simtrail.weighing-entry/1",
            "worksheet": form,
            "readings": readings,
        },
    )
    acquired = tmp_path / "acquisition.json"
    invoke("record", *args, "--entry", entry.name, "--out", acquired)
    report, _ = evaluate(tmp_path, args, acquired.name)
    assert report["status"] == report["physical_status"] == "INCONCLUSIVE"


def instrument_files(root, form, readings):
    form_path = root / "field-sheet.json"
    write(form_path, form)
    export = root / "vendor.csv"
    with export.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=readings[0])
        writer.writeheader()
        writer.writerows(readings)
    mapping = {
        "schema": "simtrail.weighing-csv-map/1",
        "delimiter": ",",
        "decimal_mark": ".",
        "time_unit": "ns",
        "time_origin": "0",
        "fields": {
            key: {"column": key}
            for key in (
                "setup_id",
                "phase",
                "t_ns",
                "acquisition_id",
                "run_id",
                "unit_id",
            )
        },
        "channels": [
            {
                key: {"column": key}
                for key in ("support_id", "instrument_id", "value", "unit")
            }
        ],
    }
    mapping_path = root / "mapping.json"
    write(mapping_path, mapping)
    return [
        "--form",
        form_path,
        "--source-csv",
        export.name,
        "--mapping",
        mapping_path.name,
    ]


@pytest.mark.parametrize(
    "changed", ["vendor.csv", "mapping.json", "imported/readings.json"]
)
def test_instrument_import_reopens_both_originals_and_derived_rows(
    tmp_path, session, changed
):
    args, form, readings = session
    inputs = instrument_files(tmp_path, form, readings)
    destination = tmp_path / "imported"
    command = ["import-csv", *args, *inputs, "--out", destination]
    assert json.loads(invoke(*command))["status"] == "MAPPED"
    report, idx = evaluate(tmp_path, args, "imported/acquisition.json")
    assert report["status"] == "PASS" and report["physical_status"] == "INCONCLUSIVE"
    assert replay(tmp_path, idx) == report
    originals = {f: f.read_bytes() for f in destination.iterdir()}
    invoke(*command, code=2)
    assert originals == {f: f.read_bytes() for f in destination.iterdir()}
    with (tmp_path / changed).open("ab") as stream:
        stream.write(b"\n")
    assert replay(tmp_path, idx)["status"] == "INCONCLUSIVE"


def test_incomplete_csv_is_reported_and_frozen_as_inconclusive(tmp_path, session):
    args, form, readings = session
    inputs = instrument_files(tmp_path, form, readings[:-1])
    dest = tmp_path / "partial"
    result = json.loads(invoke("import-csv", *args, *inputs, "--out", dest, code=3))
    assert result["status"] == "INCONCLUSIVE"
    summary = load(dest / "import-report.json")
    assert summary["coverage"]["matched"] == len(readings) - 1
    assert len(summary["coverage"]["missing"]) == 1
    report, idx = evaluate(tmp_path, args, "partial/acquisition.json")
    assert report["status"] == report["physical_status"] == "INCONCLUSIVE"
    assert replay(tmp_path, idx) == report
