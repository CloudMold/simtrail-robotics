"""Software qualification and installation linkage, exercised with fictional original files."""

import copy
import json

import pytest
from test_as_built import put
from test_as_built import station as physical_fixture
from test_dossier_evidence import setup_station
from test_quality_ledger import bench_plan
from test_tool_contract_evidence import make_release

from simtrail import cli, dossier, quality, quality_evidence, tool_contract_evidence
from simtrail.intake_store import save


def release_station(root, **options):
    root.mkdir(exist_ok=True)
    reg, pin, raw_capture = make_release(root, **options)
    selected = [
        "--registration",
        str(root / f"reg-{reg['run_id']}.json"),
        "--expect-registration-sha256",
        pin,
        "--evidence-root",
        str(root),
    ]
    policy_path, capture_path = root / "stage.json", root / "capture.json"
    assert (
        cli.main(
            ["tool-contract", "station-plan", *selected, "--out", str(policy_path)]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "tool-contract",
                "receive",
                *selected,
                "--station-plan",
                str(policy_path),
                "--capture",
                raw_capture,
                "--out",
                str(capture_path),
            ]
        )
        == 0
    )
    policy, capture = [json.loads(x.read_bytes()) for x in (policy_path, capture_path)]
    record = save(root / "ledger.sqlite", capture, plan=policy, evidence_root=root)
    return reg, policy, capture, record


def release_requirement(reg, policy):
    return {
        "id": "software",
        "label": "Verify the tool contract of the installed release",
        "stage": policy["stage"],
        "source": "software-release",
        "scope": "release",
        "owner": "Release engineer",
        "action": "Inspect the original suite and device readback.",
        "piece_id": None,
        "pending_reason": None,
        "binding": {
            "station": "release",
            "profile": policy["profile"],
            "plan_sha256": quality.plan_digest(policy),
            "firmware": reg["software_version"],
            "evidence_unit_id": tool_contract_evidence.release_identity_sha256(reg),
            "check_id": policy["checks"][0]["id"],
        },
    }


def separate_plan(reg, policy):
    return {
        "schema": dossier.PLAN,
        "model": reg["model"],
        "hardware_revision": "future-unit-revision",
        "configuration": "target",
        "firmware": {"mode": "pending", "value": None},
        "unit_id": None,
        "requirements": [release_requirement(reg, policy)],
    }


def review(plan, root, **extra):
    ctx = {
        "release": {"ledger": root / "ledger.sqlite", "evidence_root": root},
        **extra,
    }
    return dossier.evaluate(
        plan, stations=ctx, expected_plan_sha256=dossier.plan_digest(plan)
    )


def test_release_ledger_and_required_full_suite(tmp_path, capsys):
    root = tmp_path / "release"
    reg, policy, form, saved = release_station(root, case_count=100)
    graded = saved["report"]["checks"][0]
    assert (
        graded["measured"]["valid_cases"] == 100
        and graded["measured"]["expected_cases"] == 100
    )
    assert saved["source"] == "software-release" and saved[
        "unit_id"
    ] == tool_contract_evidence.release_identity_sha256(reg)
    assert form["firmware"] == reg["software_version"] and graded["status"] == "PASS"
    standalone = separate_plan(reg, policy)
    output = review(standalone, root)
    assert output["status"] == "EVIDENCE_ONLY" and output["physical_status"] == "HOLD"
    assert (
        output["by_source"]["software-release"]["PASS"] == 1
        and output["by_source"]["hardware"]["PASS"] == 0
    )
    assert (
        review(dict(standalone, model="wrong-target"), root)["requirements"][0][
            "status"
        ]
        == "INCONCLUSIVE"
    )
    assert (
        cli.main(
            [
                "intake",
                "history",
                form["unit_id"],
                "--source",
                "software-release",
                "--db",
                str(root / "ledger.sqlite"),
            ]
        )
        == 0
    )
    cmd = [
        saved["record_id"],
        "--db",
        str(root / "ledger.sqlite"),
        "--evidence-root",
        str(root),
    ]
    assert quality_evidence.main(cmd) == 0
    capsys.readouterr()
    hplan = bench_plan(source="hardware")
    hplan["checks"][0].pop("evidence_pointer", None)
    fake = quality.template(hplan)
    fake.update(
        unit_id="bench-unit",
        run_id="bench-run",
        firmware="fw",
        recorded_at=form["recorded_at"],
    )
    fake["observations"]["signal"].update(
        run_id="bench-run",
        values=[True],
        evidence=form["observations"][policy["checks"][0]["id"]]["evidence"],
    )
    physical_lookalike = quality.evaluate(hplan, fake, evidence_root=root)["checks"][0]
    assert (
        physical_lookalike["status"] == "INCONCLUSIVE"
        and physical_lookalike["evidence"]["reason"] == "tool_contract_rule_required"
    )
    (root / reg["configuration"]["ref"]).write_bytes(b"changed")
    assert quality_evidence.main(cmd) == 3
    assert "UNVERIFIED" in capsys.readouterr().out
    assert review(standalone, root)["requirements"][0]["status"] == "INCONCLUSIVE"

    short = tmp_path / "short"
    short_reg, p, short_form, _ = release_station(short, case_count=3)
    # A three-case receipt cannot supply the frozen 100-case score, even on the same build.
    short_form["plan_sha256"] = quality.plan_digest(policy)
    assert (
        quality.evaluate(policy, short_form, evidence_root=short)["status"]
        == "INCONCLUSIVE"
    )
    assert tool_contract_evidence.station_policy_digest(
        short_reg
    ) != tool_contract_evidence.station_policy_digest(reg)
    for other_source in ("hardware", "synthetic", "digital-design"):
        wrong = copy.deepcopy(p)
        wrong["checks"][0]["source"] = other_source
        with pytest.raises(ValueError, match="software-release"):
            quality.validate_plan(wrong)
    generic = bench_plan(source="software-release")
    with pytest.raises(ValueError, match="tool contract"):
        quality.validate_plan(generic)


def install(path, *, release_reg, release_check, mutation=None, omit=False, pin=True):
    path.mkdir()
    config_link, doc, _ = physical_fixture.__wrapped__(path)
    config = json.loads((path / config_link["ref"]).read_bytes())
    release_id = tool_contract_evidence.release_identity_sha256(release_reg)
    if pin:
        config["software_release_identity_sha256"] = release_id
    config_link = put(path, "config.json", config)
    doc.update(source="hardware", configuration_document=config_link)
    descriptor = {
        "source": "software-release",
        **{
            k: release_check[k]
            for k in (
                "model",
                "model_revision",
                "software_version",
                "catalogue_sha256",
                "configuration_revision",
                "configuration_sha256",
                "release_artifact_sha256",
            )
        },
    }
    readback = {
        "schema": "simtrail.installed-software/1",
        **{
            k: doc[k]
            for k in (
                "source",
                "model",
                "hardware_revision",
                "configuration",
                "unit_id",
                "firmware",
                "run_id",
                "recorded_at",
            )
        },
        "release": descriptor,
    }
    if mutation:
        mutation(readback)
    if not omit:
        doc["installed_software"] = put(path, "unit-software.json", readback)
    record = put(path, "installation.json", doc)
    station_plan = bench_plan(
        source="hardware", hardware_revision=doc["hardware_revision"]
    )
    station_plan["checks"][0]["evidence_pointer"] = "/inspection_complete"
    _, spec, stations = setup_station(path, station_plan)
    spec.update(
        schema=dossier.PLAN,
        model=doc["model"],
        configuration=doc["configuration"],
        unit_id=doc["unit_id"],
        firmware={"mode": "exact", "value": doc["firmware"]},
        configuration_requirement_id="optical",
        configuration_sha256=config_link["sha256"],
    )
    spec["requirements"][0].update(
        label="As-built assembly",
        pending_reason=None,
        owner="Receiving",
        action="Check installation.",
    )
    capture = quality.template(station_plan)
    capture.update(
        **{k: doc[k] for k in ("unit_id", "firmware", "recorded_at", "run_id")}
    )
    capture["observations"]["signal"].update(
        run_id=doc["run_id"], values=[True], evidence=record
    )
    save(path / "ledger.sqlite", capture, plan=station_plan, evidence_root=path)
    return spec, stations


def test_actual_unit_needs_matching_deployment_readback(tmp_path):
    root = tmp_path / "release"
    model = physical_fixture.__wrapped__(tmp_path)[1]["model"]
    reg, p, _, saved = release_station(root, model=model)
    audited = saved["report"]["checks"][0]["evidence"]["software_release"]
    req = release_requirement(reg, p)

    def assess(name, **opts):
        spec, ctx = install(
            tmp_path / name, release_reg=reg, release_check=audited, **opts
        )
        spec["requirements"].append(copy.deepcopy(req))
        return review(spec, root, **ctx)

    healthy = assess("installed")
    assert healthy["status"] == "READY_FOR_HUMAN_REVIEW"
    assert (
        healthy["requirements"][1]["status"] == "PASS"
        and healthy["by_source"]["hardware"]["PASS"] == 1
    )
    assert healthy["by_source"]["software-release"]["PASS"] == 1
    assert (
        healthy["requirements"][0]["evidence"]["as_built"]["installed_software"][
            "release_identity_sha256"
        ]
        == saved["unit_id"]
    )
    for name, opts in [
        ("no-installed-manifest", {"omit": True}),
        ("legacy-assembly", {"omit": True, "pin": False}),
        (
            "other-catalogue",
            {"mutation": lambda d: d["release"].update(catalogue_sha256="1" * 64)},
        ),
        (
            "other-model-revision",
            {"mutation": lambda d: d["release"].update(model_revision="other-model")},
        ),
        (
            "other-deployment",
            {"mutation": lambda d: d["release"].update(configuration_sha256="2" * 64)},
        ),
        (
            "other-build",
            {
                "mutation": lambda d: d["release"].update(
                    release_artifact_sha256="3" * 64
                )
            },
        ),
        ("other-device", {"mutation": lambda d: d.update(unit_id="different-unit")}),
        (
            "wrong-firmware",
            {"mutation": lambda d: d.update(firmware="different-firmware")},
        ),
    ]:
        outcome = assess(name, **opts)
        row = outcome["requirements"][1]
        assert outcome["physical_status"] != "READY_FOR_HUMAN_REVIEW"
        assert row["status"] == "INCONCLUSIVE" and row["selected_status"] == "PASS"
        assert (
            row["evidence"]["software_release"]["release_identity_sha256"]
            == saved["unit_id"]
        )


def test_preserve_scores_for_incomplete_or_unidentified_software(tmp_path):
    cases = [({"missing": (2,)}, 2, 1), ({"release_artifact": False}, 3, 0)]
    for n, (options, valid, unknown) in enumerate(cases):
        _, _, _, archive = release_station(tmp_path / f"case-{n}", **options)
        row = archive["report"]["checks"][0]
        assert (
            row["status"] == "INCONCLUSIVE" and row["measured"]["valid_cases"] == valid
        )
        assert row["measured"]["inconclusive_cases"] == unknown


def test_fit_cli_pins_machine_readback_and_rechecks_its_original_bytes(tmp_path):
    release_root = tmp_path / "release"
    model = physical_fixture.__wrapped__(tmp_path)[1]["model"]
    reg, _, _, saved = release_station(release_root, model=model)
    audit = saved["report"]["checks"][0]["evidence"]["software_release"]
    hw = tmp_path / "hardware"
    install(hw, release_reg=reg, release_check=audit)
    linked = json.loads((hw / "installation.json").read_bytes())
    config = linked["configuration_document"]
    pin = [
        "--expect-configuration-sha256",
        config["sha256"],
        "--evidence-root",
        str(hw),
    ]
    assert (
        cli.main(
            [
                "dossier",
                "fit-worksheet",
                config["ref"],
                "--source",
                "hardware",
                *pin,
                "--out",
                str(hw / "blank.json"),
            ]
        )
        == 0
    )
    draft = json.loads((hw / "blank.json").read_bytes())
    assert "installed_software" in draft and draft["installed_software"] is None
    draft.update(
        {
            k: linked[k]
            for k in (
                "unit_id",
                "run_id",
                "firmware",
                "recorded_at",
                "operator_id",
                "inspection_complete",
            )
        }
    )
    draft["assembly_label"] = linked["assembly_label"]["ref"]
    draft["placements"] = [
        dict(r, installed_photo=r["installed_photo"]["ref"])
        for r in linked["placements"]
    ]
    draft["installed_software"] = "unit-software.json"
    put(hw, "filled.json", draft)
    assert (
        cli.main(
            [
                "dossier",
                "fit-record",
                str(hw / "filled.json"),
                *pin,
                "--out",
                str(hw / "new-installation.json"),
            ]
        )
        == 0
    )
    doc = json.loads((hw / "new-installation.json").read_bytes())
    assert doc["installed_software"] == linked["installed_software"]
    (hw / "unit-software.json").write_text("{}")
    from simtrail import as_built

    link = put(hw, "copy.json", doc)
    after = as_built.replay(
        link["ref"],
        expected_installation_sha256=link["sha256"],
        expected_config_sha256=config["sha256"],
        expected_unit_id=doc["unit_id"],
        expected_run_id=doc["run_id"],
        expected_source="hardware",
        evidence_root=hw,
    )
    assert (
        after["status"] == "INCONCLUSIVE"
        and after["installed_software"]["status"] == "INCONCLUSIVE"
    )
