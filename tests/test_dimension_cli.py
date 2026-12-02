import json
from hashlib import sha256

from test_dimensional_evidence import make_receipt

from simtrail.cli import main


def test_prearrival_and_receiving_cli_keep_unknowns_and_measurements(tmp_path, capsys):
    reg, _, acq = make_receipt(tmp_path, source="synthetic", pending_tolerance=True)
    evidence = ["--evidence-root", str(tmp_path)]
    plan_file = tmp_path / "draft.json"
    assert (
        main(
            [
                "dimensions",
                "draft",
                "cube.stl",
                *evidence,
                "--profile",
                "sample",
                "--part-id",
                "fixture",
                "--side",
                "left",
                "--hardware-revision",
                "A",
                "--cad-unit",
                "mm",
                "--source",
                "hardware",
                "--out",
                str(plan_file),
            ]
        )
        == 0
    )
    assert main(["dimensions", "reference", "--plan", str(plan_file), *evidence]) == 0
    pre = json.loads(capsys.readouterr().out)
    assert pre["axes"][0]["design_span_nm"] == 10_000_000
    assert (
        pre["axes"][0]["nominal_nm"] is None
        and pre["physical_status"] == "INCONCLUSIVE"
    )
    assert all(pre[k] is None for k in ("unit_id", "piece_id", "lot_id"))
    plan_file = tmp_path / "issued-part-plan.json"
    plan_file.write_text(json.dumps(reg["plan"]))
    regfile = tmp_path / "from-cli.json"
    cmd = [
        "dimensions",
        "registration",
        *evidence,
        "--plan",
        str(plan_file),
        "--unit-id",
        reg["unit_id"],
        "--lot-id",
        reg["lot_id"],
        "--piece-id",
        reg["piece_id"],
        "--run-id",
        reg["run_id"],
        "--dispatch",
        reg["dispatch"]["ref"],
        "--calibration",
        reg["calibration"]["ref"],
        "--out",
        str(regfile),
    ]
    assert main(cmd) == 0
    assert json.loads(regfile.read_bytes()) == reg
    original = tmp_path / ("registration-" + reg["run_id"] + ".json")
    args = [
        "dimensions",
        "evaluate",
        *evidence,
        "--registration",
        str(original),
        "--acquisition",
        acq,
    ]
    assert main([*args, "--index-out", str(tmp_path / "review-index.json")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (
        report["status"] == "INCONCLUSIVE" and len(report["axes"][0]["readings"]) == 2
    )
    assert (
        main(
            [
                "dimensions",
                "replay",
                *evidence,
                "review-index.json",
                "--expect-index-sha256",
                sha256((tmp_path / "review-index.json").read_bytes()).hexdigest(),
                "--format",
                "html",
            ]
        )
        == 0
    )
    html = capsys.readouterr().out
    assert "INCONCLUSIVE" in html and "批准的允差文件待核" in html
    assert main([*args, "--out", str(plan_file)]) == 2
    assert (
        main(
            [
                "dimensions",
                "sheet",
                "--registration",
                str(original),
                "--expect-registration-sha256",
                "a" * 64,
                "--out",
                str(tmp_path / "wrong.html"),
            ]
        )
        == 2
    )
    assert not (tmp_path / "wrong.html").exists()
