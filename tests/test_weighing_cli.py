import csv
import json

from test_weighing_evidence import make_station

from simtrail.cli import main


def read(path):
    return json.loads(path.read_bytes())


def test_empty_draft_and_setup_helpers_preserve_observed_evidence(tmp_path, capsys):
    root = ["--evidence-root", str(tmp_path)]
    draft = tmp_path / "unassigned.json"
    assert (
        main(
            [
                "weighing",
                "draft",
                "--model",
                "bench",
                "--profile",
                "test",
                "--hardware-revision",
                "A",
                "--configuration",
                "standard",
                "--source",
                "hardware",
                "--min-setups",
                "2",
                "--out",
                str(draft),
            ]
        )
        == 0
    )
    assert main(["weighing", "evaluate", "--registration", str(draft), *root]) == 0
    blank = json.loads(capsys.readouterr().out)
    assert (
        blank["status"] == "INCONCLUSIVE" and blank["physical_status"] == "INCONCLUSIVE"
    )
    reg, pin, ref = make_station(tmp_path, source="synthetic")
    path = tmp_path / "reg-r1.json"
    rargs = ["--registration", str(path), "--expect-registration-sha256", pin]
    formdir = tmp_path / "new-input"
    assert main(["weighing", "prepare", *rargs, *root, "--out", str(formdir)]) == 0
    form = read(formdir / "worksheet.json")
    with (formdir / "readings.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 24 and all(
        not any(row[k] for k in ("t_ns", "value", "unit", "instrument_id"))
        for row in rows
    )
    assert all(row["acquisition_id"] == form["acquisition_id"] for row in rows)
    # Re-index a documented fictional acquisition; the original files carry its actual placement IDs.
    cap = read(tmp_path / ref)
    form.update(
        acquisition_id=cap["acquisition_id"],
        operator_id=cap["operator_id"],
        recorded_at=cap["recorded_at"],
        recording_method=cap["recording_method"],
        format=cap["format"],
        raw_ref=cap["raw"]["ref"],
    )
    form["setups"] = [
        {
            "setup_id": s["setup_id"],
            **{
                k + "_ref": s[k]["ref"]
                for k in ("placement", "conditions", "footprint")
            },
        }
        for s in cap["setups"]
    ]
    formfile = formdir / "filled.json"
    formfile.write_text(json.dumps(form))
    chosen = form["setups"][0]
    opts = [*rargs, *root, "--form", str(formfile), "--setup", chosen["setup_id"]]
    old_cond = read(tmp_path / chosen["conditions_ref"])
    flags = []
    for key, proof in old_cond["checks"].items():
        flags += ["--observe", key, "true", proof["artifact"]["ref"]]
    new_cond = formdir / "verified-conditions.json"
    assert main(["weighing", "conditions", *opts, *flags, "--out", str(new_cond)]) == 0
    assert read(new_cond) == old_cond
    old_foot = read(tmp_path / chosen["footprint_ref"])
    new_foot = formdir / "verified-foot.json"
    qual = read(tmp_path / reg["qualification"]["ref"])
    assert (
        main(
            [
                "weighing",
                "footprint",
                *opts,
                "--kind",
                "measured",
                "--vertices-ref",
                old_foot["artifact"]["ref"],
                "--method",
                old_foot["method"],
                "--method-ref",
                qual["footprint_method"]["ref"],
                "--vertex-error-um",
                str(old_foot["vertex_error_um"]),
                "--out",
                str(new_foot),
            ]
        )
        == 0
    )
    assert read(new_foot) == old_foot
    result = formdir / "captured.json"
    assert (
        main(
            [
                "weighing",
                "record",
                *rargs,
                *root,
                "--form",
                str(formfile),
                "--out",
                str(result),
            ]
        )
        == 0
    )
    assert read(result) == cap
    assert (
        main(
            [
                "weighing",
                "evaluate",
                *rargs,
                *root,
                "--acquisition",
                result.relative_to(tmp_path).as_posix(),
            ]
        )
        == 0
    )
    r = json.loads(capsys.readouterr().out)
    assert r["status"] == "PASS" and r["physical_status"] == "INCONCLUSIVE"


def test_wrong_registration_or_phase_identity_cannot_prepare_a_receipt(tmp_path):
    make_station(tmp_path, source="synthetic")
    out = tmp_path / "form"
    assert (
        main(
            [
                "weighing",
                "prepare",
                "--registration",
                str(tmp_path / "reg-r1.json"),
                "--expect-registration-sha256",
                "0" * 64,
                "--evidence-root",
                str(tmp_path),
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert not out.exists()
