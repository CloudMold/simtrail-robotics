import hashlib
import json
from pathlib import Path
from runpy import run_path

from simtrail.cli import main
from simtrail.servo_report import render


def test_freeze_wiring_collect_indexes_and_review_without_opening_port(
    tmp_path, capsys
):
    example = Path(__file__).resolve().parents[1] / "examples/servo-receipt/generate.py"
    run_path(str(example))["build"](tmp_path)
    common = ["--evidence-root", str(tmp_path)]
    roster = tmp_path / "planned.json"
    wiring = [
        "servo",
        "roster-plan",
        "--slot",
        "left",
        str(tmp_path / "cases/A1/registration.json"),
        "--slot",
        "right",
        str(tmp_path / "cases/B2/registration.json"),
        "--out",
        str(roster),
    ]
    assert main(wiring) == 0
    pin = json.loads(capsys.readouterr().out)["roster_sha256"]
    assert pin == hashlib.sha256(roster.read_bytes()).hexdigest()
    ops = ["--expect-roster-sha256", pin, *common]
    assert main(["servo", "roster", "planned.json", *ops]) == 0
    empty = json.loads(capsys.readouterr().out)
    assert empty["status"] == "INCONCLUSIVE" and all(
        r["observed"] is None for r in empty["slots"]
    )
    links = tmp_path / "returned.json"
    assert (
        main(
            [
                "servo",
                "observations",
                "planned.json",
                *ops,
                "--entry",
                "left",
                "cases/A1/index.json",
                "--entry",
                "right",
                "cases/B2/index.json",
                "--out",
                str(links),
            ]
        )
        == 0
    )
    assert main(["servo", "roster", "planned.json", "returned.json", *ops]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "FAIL" and result["physical_status"] == "INCONCLUSIVE"
    assert "duplicate_primary_id" in render(result)
    assert (
        main(
            [
                "servo",
                "roster",
                "planned.json",
                "returned.json",
                *common,
                "--expect-roster-sha256",
                "0" * 64,
            ]
        )
        == 2
    )
    assert main(wiring) == 2


def test_new_piece_registration_pin_and_empty_result(tmp_path, capsys):
    p = tmp_path / "register.json"
    fields = {
        "profile": "sample",
        "source": "synthetic",
        "unit-id": "unit",
        "piece-id": "piece",
        "lot-id": "lot",
        "part-id": "servo",
        "side": "left",
        "hardware-revision": "A",
        "fixture-id": "jig",
        "fixture-revision": "1",
        "run-id": "run",
        "expected-model-number": "1190",
    }
    cmd = ["servo", "register"]
    for k, v in fields.items():
        cmd.extend(["--" + k, v])
    assert main(cmd + ["--out", str(p)]) == 0
    assert json.loads(p.read_bytes())["bus_id"] is None
    read = [
        "servo",
        "evaluate",
        "--registration",
        str(p),
        "--evidence-root",
        str(tmp_path),
    ]
    assert main(read) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["status"] == "INCONCLUSIVE" and r["observed_id"] is None
    assert "待确认" in render(r)
    assert main(read + ["--expect-registration-sha256", "1" * 64]) == 2
