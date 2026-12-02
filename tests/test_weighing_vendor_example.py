import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/static-weighing"
ARCHIVE = EXAMPLE / "simtrail-weighing-station-v0.18.0.zip"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args, cwd=None):
    return subprocess.run(
        [sys.executable, *map(str, args)],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def replay(root, summary):
    return json.loads(
        run(
            "-m",
            "simtrail",
            "weighing",
            "replay",
            "index.json",
            "--evidence-root",
            ".",
            "--expect-index-sha256",
            summary["index_sha256"],
            "--expect-registration-sha256",
            summary["registration_sha256"],
            cwd=root,
        )
    )


@pytest.mark.parametrize(
    ("name", "status", "n", "x"),
    [
        ("centered", "PASS", 24, -2000),
        ("offset", "FAIL", 24, 13000),
        ("incomplete", "INCONCLUSIVE", 23, -2000),
    ],
)
def test_generator_round_trips_mock_vendor_instrument_via_installed_cli(
    tmp_path, name, status, n, x
):
    out = tmp_path / name
    summary = json.loads(
        run(EXAMPLE / "generate_vendor.py", out, "--case", name, cwd=tmp_path)
    )
    assert (summary["status"], summary["physical_status"], summary["source"]) == (
        status,
        "INCONCLUSIVE",
        "synthetic",
    )
    assert (
        summary["coverage"]["expected"] == 24
        and summary["coverage"]["source_records"] == summary["coverage"]["matched"] == n
    )
    if n == 23:
        assert summary["coverage"]["missing"] == [
            {"setup_id": "seat-2", "phase": "zero_after", "support_id": "nw"}
        ]
    assert (
        summary["first_placement"]["mass_mg"] == 720000
        and summary["first_placement"]["x_um"] == x
    )
    assert (out / "vendor-map.json").read_bytes() == (
        EXAMPLE / "vendor-map.json"
    ).read_bytes()
    assert summary["vendor_export_sha256"] == sha(out / "vendor-export.csv")
    with (out / "vendor-export.csv").open(newline="") as f:
        raw = list(csv.DictReader(f, delimiter=";"))
    assert len(raw) == n and {r["Input"] for r in raw} == {
        "CH1",
        "CH2",
        "CH3",
        "CH4",
    }
    assert all("," in r["Reading"] and r["Reading unit"] == "gram" for r in raw)
    normalized = json.loads((out / "imported/readings.json").read_bytes())
    assert len(normalized) == n and normalized[0]["t_ns"] == 20_000_000
    assert replay(out, summary) == json.loads((out / "report.json").read_bytes())
    assert (
        "report.zh.html" in (out / "README.md").read_text()
        and (out / "blank-worksheet.zh.html").is_file()
    )
    assert "<html" in (out / "report.zh.html").read_text()


def test_release_archive_verifies_and_supplies_an_independent_blank_session(tmp_path):
    assert ARCHIVE.with_suffix(".zip.sha256").read_text().split() == [
        sha(ARCHIVE),
        ARCHIVE.name,
    ]
    with ZipFile(ARCHIVE) as zipped:
        assert zipped.testzip() is None
        assert all(
            not Path(n).is_absolute() and ".." not in Path(n).parts
            for n in zipped.namelist()
        )
        zipped.extractall(tmp_path)
    summary = json.loads((tmp_path / "summary.json").read_bytes())
    report = replay(tmp_path, summary)
    assert report["physical_status"] == "INCONCLUSIVE" and report["status"] == "PASS"
    assert report["instrument_source_sha256"] == sha(tmp_path / "vendor-export.csv")
    assert report["instrument_mapping_sha256"] == sha(tmp_path / "vendor-map.json")
    run(
        "-m",
        "simtrail",
        "weighing",
        "prepare",
        "--evidence-root",
        ".",
        "--registration",
        "registration.json",
        "--expect-registration-sha256",
        summary["registration_sha256"],
        "--out",
        "fresh-session",
        cwd=tmp_path,
    )
    old = json.loads((tmp_path / "worksheet.json").read_bytes())
    fresh = json.loads((tmp_path / "fresh-session/worksheet.json").read_bytes())
    assert (
        old["acquisition_id"] != fresh["acquisition_id"]
        and fresh["registration_sha256"] == old["registration_sha256"]
    )
    assert (
        fresh["operator_id"] is None
        and (tmp_path / "fresh-session/entry.html").is_file()
    )
    # A still-present normalized readings.json cannot rescue an edited original or mapping.
    for name in ("vendor-export.csv", "vendor-map.json"):
        path = tmp_path / name
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        assert replay(tmp_path, summary)["status"] == "INCONCLUSIVE"
        path.write_bytes(original)
