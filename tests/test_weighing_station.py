"""Archive and replay labeled synthetic scale data, including fictional hardware-contract fixtures."""

import copy
import csv
import hashlib
import io
import json

import pytest
from test_weighing_evidence import make_station

from simtrail import cli, dossier, quality, quality_evidence, weighing_evidence
from simtrail.intake_store import history, save, show


def prepare(root, run, *, selected=(), edit=None, **options):
    reg, pin, acquisition = make_station(root, run_id=run, **options)
    if edit:
        original = json.loads((root / acquisition).read_bytes())
        edit(original)
        (root / acquisition).write_text(json.dumps(original))
    registered = root / f"reg-{run}.json"
    selection = ["--registration", str(registered), "--expect-registration-sha256", pin]
    stage, form = root / f"stage-{run}.json", root / f"form-{run}.json"
    flags = [v for criterion in selected for v in ("--criterion", criterion)]
    assert (
        cli.main(["weighing", "station-plan", *selection, *flags, "--out", str(stage)])
        == 0
    )
    assert (
        cli.main(
            [
                "weighing",
                "receive",
                *selection,
                "--station-plan",
                str(stage),
                "--acquisition",
                acquisition,
                "--evidence-root",
                str(root),
                "--out",
                str(form),
            ]
        )
        == 0
    )
    return reg, json.loads(stage.read_bytes()), json.loads(form.read_bytes())


def dossier_plan(assessed, plan):
    check = plan["checks"][0]
    return {
        "schema": dossier.PLAN,
        "unit_id": assessed["unit_id"],
        "hardware_revision": assessed["hardware_revision"],
        "model": assessed["model"],
        "configuration": assessed["configuration"],
        "firmware": {"mode": "exact", "value": assessed["firmware"]},
        "requirements": [
            {
                "id": "selected-static-quantity",
                "source": "hardware",
                "scope": "unit",
                "piece_id": None,
                "label": check["criterion"],
                "stage": plan["stage"],
                "owner": "Bench inspector",
                "action": "Verify placements and conditions.",
                "pending_reason": None,
                "binding": {
                    "station": "scales",
                    "profile": plan["profile"],
                    "check_id": check["id"],
                    "plan_sha256": quality.plan_digest(plan),
                    "firmware": "@unit",
                    "evidence_unit_id": None,
                },
            }
        ],
    }


def test_real_station_end_to_end_and_dossier_replay(tmp_path, capsys):
    root, db = tmp_path / "originals", tmp_path / "inspections.sqlite"

    def inspect(run, case, time, expected, parent=None):
        _, plan, _ = prepare(root, run, case=case, recorded_at=time)
        command = [
            "intake",
            "run" if parent is None else "retest",
            str(root / f"form-{run}.json"),
            "--plan",
            str(root / f"stage-{run}.json"),
            "--db",
            str(db),
            "--evidence-root",
            str(root),
        ]
        if parent:
            command += ["--against", parent["record_id"]]
        capsys.readouterr()
        assert cli.main(command) == expected
        return plan, json.loads(capsys.readouterr().out)

    first_plan, first = inspect("first", "mass_fail", "2026-01-01T09:00:00Z", 1)
    _, retest = inspect("repair", "pass", "2026-01-02T09:00:00Z", 0, first)
    assert retest["identity"]["recipe_sha256"] == first["identity"]["recipe_sha256"]
    assert (
        retest["parent_id"] == first["record_id"]
        and "weigh.mass_mg" in retest["comparison"]["resolved"]
    )
    row = next(r for r in retest["report"]["checks"] if r["id"] == "weigh.mass_mg")
    receipt = row["evidence"]["weighing"]
    assert (
        row["value_provenance"] == "replayed_static_weighing"
        and row["measured"]["setups"]
    )
    assert len(history(db, receipt["unit_id"])) == 2
    stations = {"scales": {"ledger": db, "evidence_root": root}}
    spec = dossier_plan(receipt, first_plan)

    def review(plan):
        return dossier.evaluate(
            plan, stations=stations, expected_plan_sha256=dossier.plan_digest(plan)
        )

    bound = review(spec)["requirements"][0]
    assert (
        bound["status"] == "PASS"
        and bound["record_id"] == retest["record_id"]
        and len(bound["chain"]) == 2
    )
    for change in ({"model": "other"}, {"configuration": "other"}):
        mismatched = review(dict(spec, **change))["requirements"][0]
        assert (
            mismatched["status"] == "INCONCLUSIVE"
            and mismatched["reason"] == "weighing_assembly_mismatch"
        )
    assert show(db, retest["record_id"]) == retest


def test_four_quantities_replay_one_acquisition_and_do_not_infer_height_or_dynamic_balance(
    tmp_path, monkeypatch
):
    root = tmp_path / "inputs"
    _, plan, form = prepare(
        root,
        "one",
        selected=("mass_mg", "cop_x_um", "cop_y_um", "margin_um"),
        case="missing_contact",
    )
    original = weighing_evidence.replay_weighing
    reads = []

    def observed(*args, **kwargs):
        reads.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(weighing_evidence, "replay_weighing", observed)
    result = quality.evaluate(plan, form, evidence_root=root)
    assert len(reads) == 1 and len(result["checks"]) == 4
    rows = {r["measured"]["criterion"]: r for r in result["checks"]}
    assert (
        rows["mass_mg"]["status"] == "PASS"
        and rows["margin_um"]["status"] == "INCONCLUSIVE"
    )
    assert (
        rows["mass_mg"]["measured"]["setups"][0]["value"] is not None
        and result["status"] == "INCONCLUSIVE"
    )
    assert {
        r["evidence"]["weighing"]["acquisition_id"] for r in result["checks"]
    } and len(
        {r["evidence"]["weighing"]["acquisition_id"] for r in result["checks"]}
    ) == 1

    for unsupported in ("cg_height_um", "single_leg_dynamic"):
        wrong = copy.deepcopy(plan)
        wrong["checks"][0]["criterion"] = unsupported
        with pytest.raises(ValueError, match="static weighing policy"):
            quality.validate_plan(wrong)
    mixed = copy.deepcopy(form)
    mixed["observations"]["weigh.margin_um"]["evidence"]["sha256"] = "b" * 64
    assert all(
        r["evidence"]["reason"] == "mixed_weighing_acquisitions"
        for r in quality.evaluate(plan, mixed, evidence_root=root)["checks"]
    )
    asserted = copy.deepcopy(form)
    asserted["observations"]["weigh.mass_mg"]["values"] = [True]
    assert (
        quality.evaluate(plan, asserted, evidence_root=root)["checks"][0]["status"]
        == "INCONCLUSIVE"
    )


def test_station_retest_rejects_reused_session_and_evidence_recheck_finds_changed_original(
    tmp_path, capsys
):
    root, db = tmp_path / "inputs", tmp_path / "ledger.sqlite"
    _, plan, initial = prepare(root, "before", selected=("mass_mg",))
    base = save(db, initial, plan=plan, evidence_root=root)
    row = base["report"]["checks"][0]
    info = row["evidence"]["weighing"]
    _, same, copy_run = prepare(
        root,
        "reuse",
        selected=("mass_mg",),
        acquisition_id=info["acquisition_id"],
        recorded_at="2026-01-02T00:00:00Z",
    )
    assert same == plan
    with pytest.raises(ValueError, match="already has an inspection"):
        save(db, copy_run, plan=same, evidence_root=root, against=base["record_id"])
    again = [base["record_id"], "--db", str(db), "--evidence-root", str(root)]
    assert quality_evidence.main(again) == 0
    ref = initial["observations"][row["id"]]["evidence"]["ref"]
    (root / ref).write_bytes(b"{}")
    capsys.readouterr()
    assert quality_evidence.main(again) == 3
    assert (
        json.loads(capsys.readouterr().out)["attachments"][row["id"]]["status"]
        == "UNVERIFIED"
    )
    assert show(db, base["record_id"]) == base


def test_station_binds_model_source_and_same_fixture_policy(tmp_path):
    root = tmp_path / "bench"
    _, plan, capture = prepare(
        root, "before", selected=("mass_mg",), source="synthetic"
    )
    assert quality.evaluate(plan, capture, evidence_root=root)["status"] == "PASS"
    for changed in (
        {"unit_id": "other"},
        {"firmware": "old"},
        {"run_id": "other"},
        {"source": "hardware"},
        {"fixture_revision": "other"},
    ):
        result = quality.evaluate(plan, dict(capture, **changed), evidence_root=root)
        assert result["status"] == "INCONCLUSIVE"
    other = copy.deepcopy(plan)
    other["checks"][0]["weighing_policy_sha256"] = "2" * 64
    result = quality.evaluate(
        other, dict(capture, plan_sha256=quality.plan_digest(other)), evidence_root=root
    )
    assert result["checks"][0]["evidence"]["reason"] == "weighing_policy_mismatch"
    wrong = copy.deepcopy(plan)
    wrong["checks"][0]["source"] = "digital-design"
    with pytest.raises(ValueError, match="static weighing"):
        quality.validate_plan(wrong)


def test_reencoding_old_placement_is_not_a_new_weighing(tmp_path):
    from PIL import Image, PngImagePlugin

    root, db = tmp_path / "evidence", tmp_path / "station.sqlite"
    _, plan, first = prepare(root, "one", selected=("mass_mg",))
    baseline = save(db, first, plan=plan, evidence_root=root)
    original_photo = root / "one/first/photo.png"

    def reuse(acquisition):
        placeholder = acquisition["setups"][0]["placement"]
        tags = PngImagePlugin.PngInfo()
        tags.add_text("remark", "Another run's filename and compression")
        with Image.open(original_photo) as image:
            image.save(root / placeholder["ref"], pnginfo=tags, compress_level=0)
        sha = hashlib.sha256((root / placeholder["ref"]).read_bytes()).hexdigest()
        assert sha != hashlib.sha256(original_photo.read_bytes()).hexdigest()
        placeholder["sha256"] = sha

    _, same, second = prepare(
        root,
        "two",
        selected=("mass_mg",),
        edit=reuse,
        recorded_at="2026-01-02T00:00:00Z",
    )
    assert quality.evaluate(same, second, evidence_root=root)["status"] == "PASS"
    with pytest.raises(ValueError, match="already has an inspection"):
        save(db, second, plan=same, evidence_root=root, against=baseline["record_id"])


@pytest.mark.parametrize("incomplete,expected", [(True, "HOLD"), (False, "BLOCKED")])
def test_mass_only_dossier_does_not_erase_other_registered_obligations(
    tmp_path, incomplete, expected
):
    from test_as_built import put
    from test_as_built import station as fixture
    from test_dossier_evidence import setup_station
    from test_quality_ledger import bench_plan

    physical = tmp_path / "assembly"
    physical.mkdir()
    cfg, doc, _ = fixture.__wrapped__(physical)
    doc["source"] = "hardware"
    link = put(physical, "installation.json", doc)
    witness = bench_plan(source="hardware", hardware_revision=doc["hardware_revision"])
    witness["checks"][0]["evidence_pointer"] = "/inspection_complete"
    _, spec, stations = setup_station(physical, witness)
    spec.update(
        schema=dossier.PLAN,
        unit_id=doc["unit_id"],
        model=doc["model"],
        configuration=doc["configuration"],
        configuration_requirement_id="optical",
        configuration_sha256=cfg["sha256"],
        firmware={"mode": "exact", "value": doc["firmware"]},
    )
    spec["requirements"][0].update(
        label="As-built assembly",
        owner="Receiving",
        action="Verify placements",
        pending_reason=None,
    )
    form = quality.template(witness)
    form.update({k: doc[k] for k in ("unit_id", "run_id", "recorded_at", "firmware")})
    form["observations"]["signal"].update(
        run_id=doc["run_id"], values=[True], evidence=link
    )
    save(physical / "ledger.sqlite", form, plan=witness, evidence_root=physical)

    root = tmp_path / "weigh"

    def shift_load(acquisition):
        link = acquisition["raw"]
        path = root / link["ref"]
        rows = list(csv.DictReader(io.StringIO(path.read_text())))
        for row in rows:
            if row["phase"] == "loaded":
                row["value"] = str(
                    int(row["value"])
                    + (20000 if row["support_id"] in ("scale-1", "scale-2") else -20000)
                )
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        raw = stream.getvalue().encode()
        path.write_bytes(raw)
        link["sha256"] = hashlib.sha256(raw).hexdigest()

    _, wp, cap = prepare(
        root,
        "test",
        selected=("mass_mg",),
        case="missing_contact" if incomplete else "pass",
        edit=None if incomplete else shift_load,
        **{
            k: doc[k]
            for k in (
                "unit_id",
                "model",
                "configuration",
                "firmware",
                "hardware_revision",
            )
        },
    )
    record = save(root / "ledger.sqlite", cap, plan=wp, evidence_root=root)
    checked = record["report"]["checks"][0]
    assert checked["status"] == "PASS"
    spec["requirements"] += dossier_plan(checked["evidence"]["weighing"], wp)[
        "requirements"
    ]
    stations["scales"] = {"ledger": root / "ledger.sqlite", "evidence_root": root}
    result = dossier.evaluate(
        spec, stations=stations, expected_plan_sha256=dossier.plan_digest(spec)
    )
    assert result["status"] == expected and result["physical_status"] == expected
    assert result["requirements"][0]["status"] == "PASS"
    mass = result["requirements"][1]
    assert mass["status"] == "PASS" and mass["selected_status"] == "PASS"
    assert mass["evidence"]["static_weighing"]["unreviewed_registered_criteria"][
        "margin_um"
    ] == ("INCONCLUSIVE" if incomplete else "FAIL")
    assert "unreviewed_registered_weighing" in result["readiness_reasons"]


def test_missing_calibration_keeps_original_readings_with_an_inconclusive_verdict(
    tmp_path,
):
    root = tmp_path / "inputs"
    reg, plan, form = prepare(root, "before", selected=("mass_mg",))
    qualification = json.loads((root / reg["qualification"]["ref"]).read_bytes())
    certificate = next(iter(qualification["calibrations"].values()))["certificate"][
        "ref"
    ]
    (root / certificate).unlink()
    report = quality.evaluate(plan, form, evidence_root=root)
    row = report["checks"][0]
    assert report["status"] == row["status"] == "INCONCLUSIVE"
    assert (
        row["evidence"]["status"] == "UNVERIFIED"
        and row["code"] == "weighing_evidence_changed"
    )
    assert row["measured"]["setups"][0]["value"] == 400000
    assert (
        row["measured"]["height_observable"] is False
        and row["measured"]["motion_evaluated"] is False
    )


def test_weighing_artifacts_cannot_be_relabelled_as_a_height_or_dynamic_test(tmp_path):
    from test_quality_ledger import bench_plan

    root = tmp_path / "unit"
    _, p, form = prepare(root, "weigh", selected=("mass_mg",))
    index = form["observations"][p["checks"][0]["id"]]["evidence"]
    generic = bench_plan(source="hardware")
    generic["checks"][0].pop("evidence_pointer", None)
    declared = quality.template(generic)
    declared.update(
        unit_id=form["unit_id"],
        run_id="dynamic",
        firmware=form["firmware"],
        recorded_at=form["recorded_at"],
    )
    declared["observations"]["signal"].update(
        values=[True], run_id="dynamic", evidence=index
    )
    result = quality.evaluate(generic, declared, evidence_root=root)
    assert (
        result["status"] == "INCONCLUSIVE"
        and result["checks"][0]["evidence"]["reason"] == "weighing_rule_required"
    )
