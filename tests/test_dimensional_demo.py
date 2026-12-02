"""Reproduce the public worked example in a separate process using the installed CLI."""

import json
import subprocess
import sys
from pathlib import Path

from simtrail.quality_mesh import audit

PROJECT = Path(__file__).resolve().parents[1]
GENERATE = PROJECT / "examples/dimensional/generate.py"


def cli(*args):
    result = subprocess.run(
        [sys.executable, "-m", "simtrail", *map(str, args)],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def read(path):
    return json.loads(path.read_bytes())


def test_public_inspection_retests_original_piece_and_checks_handed_mesh(tmp_path):
    out = tmp_path / "demo"
    subprocess.run([sys.executable, GENERATE, out], cwd=PROJECT, check=True)
    results = read(out / "results.json")
    expected = {
        "before": ("FAIL", "outside_limits"),
        "after": ("PASS", "within_limits"),
        "pending": ("INCONCLUSIVE", "unverified_tolerance"),
        "split": ("INCONCLUSIVE", "inconsistent_repeats"),
        "boundary": ("INCONCLUSIVE", "uncertainty_overlaps_limit"),
    }
    assert set(results) == set(expected)
    for name, (status, reason) in expected.items():
        report = cli(
            "dimensions",
            "replay",
            f"{name}/index.json",
            "--evidence-root",
            out,
            "--expect-index-sha256",
            results[name]["index_sha256"],
        )
        assert report == read(out / name / "report.json")
        assert (report["status"], report["axes"][0]["reason"]) == (status, reason)
        assert report["physical_status"] == "INCONCLUSIVE"
        assert len(report["placement_sha256s"]) == 6
    pending = read(out / "pending/report.json")
    assert [r["value"] for r in pending["axes"][0]["readings"]] == ["32.01", "32.02"]
    assert all(axis["setup_count"] == 2 for axis in pending["axes"])
    before = read(out / "before/ledger-entry.json")
    after = cli(
        "intake", "show", results["after"]["record_id"], "--db", out / "ledger.sqlite3"
    )
    assert after["parent_id"] == before["record_id"]
    assert after["comparison"]["resolved"] == ["dimensions.part"]
    assert after["source"] == before["source"] == "synthetic"

    left, right = [audit(out / f"cad/{side}.stl") for side in ("left", "right")]
    assert left["sha256"] != right["sha256"]
    for mesh in (left, right):
        assert mesh["bounds"] == {"min": [0, 0, 0], "max": [32, 14, 8]}
        assert (
            mesh["boundary_edges"]
            == mesh["nonmanifold_edges"]
            == mesh["zero_area_faces"]
            == 0
        )
        assert mesh["orientation_imbalanced_edges"] == 0
    assert (out / "worksheet.html").stat().st_size > 0
    for side in ("left", "right"):
        assert "data:image/png;base64," in (out / f"cad/{side}-guide.html").read_text()

    # A handed file substitution preserves the digital spans. Its recorded hash changes.
    (out / "cad/left.stl").write_bytes((out / "cad/right.stl").read_bytes())
    rejected = cli(
        "dimensions",
        "replay",
        "after/index.json",
        "--evidence-root",
        out,
        "--expect-index-sha256",
        results["after"]["index_sha256"],
    )
    assert rejected["status"] == "INCONCLUSIVE"
    assert rejected["evidence"]["mesh"]["status"] == "UNVERIFIED"

    # Re-running the generator must leave the existing inspection directory alone.
    retry = subprocess.run(
        [sys.executable, GENERATE, out], cwd=PROJECT, capture_output=True, check=False
    )
    assert retry.returncode != 0
    assert (out / "cad/left.stl").read_bytes() == (out / "cad/right.stl").read_bytes()
