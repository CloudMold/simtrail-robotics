"""Replay the public two-station dossier through the ordinary CLI."""

import json
import subprocess
import sys
from pathlib import Path

from simtrail import cli
from simtrail.intake_store import show

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/assembly-review/generate.py"


def load(path):
    return json.loads(path.read_bytes())


def test_public_assembly_dossier_workflow(tmp_path, capsys):
    out = tmp_path / "generated"
    cmd = [sys.executable, str(EXAMPLE), str(out)]
    run = subprocess.run(cmd, capture_output=True, text=True, check=True)
    scenarios = json.loads(run.stdout)
    expected = [
        ("01-missing", "HOLD", "INCONCLUSIVE", "PASS"),
        ("02-fault", "BLOCKED", "FAIL", "PASS"),
        ("03-repaired", "EVIDENCE_ONLY", "PASS", "PASS"),
        ("04-relapse", "BLOCKED", "FAIL", "PASS"),
        ("05-tampered", "HOLD", "INCONCLUSIVE", "PASS"),
        ("06-wrong-model", "BLOCKED", "PASS", "FAIL"),
        ("07-hardware-required", "HOLD", "INCONCLUSIVE", "INCONCLUSIVE"),
    ]
    all_reports = {}
    index = (out / "index.html").read_text()
    for name, status, dimensions, servo in expected:
        folder = out / name
        pin = (folder / "plan.sha256").read_text().strip()
        assert (
            cli.main(
                [
                    "dossier",
                    "review",
                    str(folder / "plan.json"),
                    "--expect-plan-sha256",
                    pin,
                    "--stations",
                    str(folder / "stations.json"),
                ]
            )
            == 0
        )
        report = json.loads(capsys.readouterr().out)
        assert report == load(folder / "report.json")
        assert report["status"] == status and report["physical_status"] == "HOLD"
        assert {row["id"]: row["status"] for row in report["requirements"]} == {
            "geometry": dimensions,
            "actuator": servo,
        }
        assert scenarios[name]["status"] == status
        for language in ("zh", "en"):
            path = folder / f"report.{language}.html"
            assert path.relative_to(out).as_posix() in index
            assert "<!doctype html>" in path.read_text().lower()
        all_reports[name] = {row["id"]: row for row in report["requirements"]}

    healthy = all_reports["03-repaired"]["geometry"]
    relapse = all_reports["04-relapse"]["geometry"]
    assert healthy["piece_id"] == relapse["piece_id"]
    assert [step["status"] for step in relapse["chain"]] == ["FAIL", "PASS", "FAIL"]
    assert healthy["record_id"] == relapse["chain"][-1]["parent_id"]
    assert all_reports["05-tampered"]["geometry"]["record_id"] == healthy["record_id"]
    assert (
        all_reports["05-tampered"]["geometry"]["reason"]
        == "original_evidence_unavailable"
    )
    bad = all_reports["06-wrong-model"]["actuator"]
    assert bad["piece_id"] != all_reports["03-repaired"]["actuator"]["piece_id"]
    stored = show(out / "06-wrong-model/ledger.sqlite", bad["record_id"])
    result = stored["report"]["checks"][0]["measured"]
    assert (
        result["expected_model_number"] == 1200
        and result["observed_model_number"] == 1190
    )
    for row in all_reports["07-hardware-required"].values():
        assert row["record_id"] is None and row["source"] == "hardware"

    folder = out / "03-repaired"
    anchor = (folder / "snapshot.sha256").read_text().strip()
    for scenario, expected_change in [
        ("03-repaired", "UNCHANGED"),
        ("04-relapse", "CHANGED"),
    ]:
        assert cli.main(
            [
                "dossier",
                "recheck",
                str(folder / "snapshot"),
                "--expect-receipt-sha256",
                anchor,
                "--stations",
                str(out / scenario / "stations.json"),
            ]
        ) == int(expected_change == "CHANGED")
        comparison = json.loads(capsys.readouterr().out)
        assert (
            comparison["snapshot_integrity"] == "VERIFIED"
            and comparison["review_comparison"] == expected_change
        )
        if expected_change == "CHANGED":
            assert comparison["current_status"] == "BLOCKED"
            assert comparison == load(out / scenario / "earlier-review-recheck.json")

    blocked = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert blocked.returncode != 0 and "new output directory" in blocked.stderr
