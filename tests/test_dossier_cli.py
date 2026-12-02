import hashlib
import json

import pytest

from simtrail.cli import main
from simtrail.dossier_cli import station_paths


def store(path, obj):
    path.write_text(json.dumps(obj, indent=2))


def pending():
    return {
        "id": "dry-fit",
        "label": "Dry fit",
        "source": "hardware",
        "stage": "mechanical",
        "scope": "unit",
        "piece_id": None,
        "owner": "inspector",
        "action": "Record the first article and approved limits.",
        "binding": None,
        "pending_reason": "No approved fit tolerance.",
    }


def test_snapshot_is_pinned_replayable_and_non_overwriting(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    store(rows, [pending()])
    plan = tmp_path / "plan.json"
    assert (
        main(
            [
                "dossier",
                "assemble",
                str(rows),
                "--model",
                "test-unit",
                "--hardware-revision",
                "A",
                "--configuration",
                "fixture-free",
                "--firmware-mode",
                "pending",
                "--out",
                str(plan),
            ]
        )
        == 0
    )
    pin = json.loads(capsys.readouterr().out)["plan_sha256"]
    assert main(["dossier", "pin", str(plan)]) == 0
    pins = json.loads(capsys.readouterr().out)
    assert (
        pins["plan_sha256"] == pin
        and pins["file_sha256"] == hashlib.sha256(plan.read_bytes()).hexdigest()
    )
    paths = tmp_path / "locations.json"
    store(paths, {})
    opts = ["--expect-plan-sha256", pin, "--stations", str(paths)]
    assert main(["dossier", "review", str(plan), *opts, "--format", "html"]) == 0
    assert "Dry fit" in capsys.readouterr().out
    folder = tmp_path / "snapshot"
    freeze = [
        "dossier",
        "snapshot",
        str(plan),
        *opts,
        "--out",
        str(folder),
        "--language",
        "en",
    ]
    assert main(freeze) == 0
    receipt = json.loads(capsys.readouterr().out)
    verify = [
        "dossier",
        "recheck",
        str(folder),
        "--expect-receipt-sha256",
        receipt["receipt_sha256"],
        "--stations",
        str(paths),
    ]
    assert main(verify) == 0
    proven = json.loads(capsys.readouterr().out)
    assert (
        proven["review_comparison"] == "UNCHANGED"
        and not proven["changed_requirements"]
    )
    assert main(freeze) == 2
    (folder / "report.html").write_bytes(b"altered operator report")
    assert main(verify) == 2
    assert "Snapshot file changed" in capsys.readouterr().err


def test_changed_plan_does_not_create_a_snapshot(tmp_path):
    plan = tmp_path / "plan.json"
    store(
        plan,
        {
            "schema": "simtrail.dossier-plan/1",
            "model": "ref",
            "hardware_revision": "1",
            "configuration": "kit",
            "unit_id": None,
            "firmware": {"mode": "pending", "value": None},
            "requirements": [pending()],
        },
    )
    paths = tmp_path / "paths.json"
    store(paths, {})
    out = tmp_path / "snapshot"
    assert (
        main(
            [
                "dossier",
                "snapshot",
                str(plan),
                "--expect-plan-sha256",
                "0" * 64,
                "--stations",
                str(paths),
                "--out",
                str(out),
            ]
        )
        == 2
    )
    assert not out.exists()


def test_only_operator_selected_station_paths_are_resolved(tmp_path):
    path = tmp_path / "paths.json"
    store(
        path,
        {"receiving": {"ledger": "db/serial.sqlite3", "evidence_root": "incoming"}},
    )
    loaded = station_paths(path)
    assert loaded["receiving"]["ledger"] == tmp_path / "db/serial.sqlite3"
    assert loaded["receiving"]["evidence_root"] == tmp_path / "incoming"
    store(
        path,
        {"receiving": {"ledger": "x", "evidence_root": "e", "override": "/tmp/other"}},
    )
    with pytest.raises(ValueError):
        station_paths(path)


@pytest.mark.parametrize("source", ["synthetic", "hardware"])
def test_field_installation_worksheet_reaches_station_and_replays(
    tmp_path, capsys, source
):
    # Generated test images exercise both input branches; neither represents a real robot.
    from PIL import Image

    conf = {
        "schema": "simtrail.as-built-config/1",
        "model": "demo frame",
        "hardware_revision": "A",
        "configuration": "one bracket",
        "slots": [
            {
                "slot_id": "mount",
                "part_id": "bracket",
                "side": "left",
                "piece_id": "p-1",
                "lot_id": None,
            }
        ],
    }
    c = tmp_path / "bom.json"
    store(c, conf)
    cp = hashlib.sha256(c.read_bytes()).hexdigest()
    opts = ["--expect-configuration-sha256", cp, "--evidence-root", str(tmp_path)]
    draft = tmp_path / "worksheet.json"
    assert (
        main(
            [
                "dossier",
                "fit-worksheet",
                "bom.json",
                *opts,
                "--source",
                source,
                "--out",
                str(draft),
            ]
        )
        == 0
    )
    obj = json.loads(draft.read_bytes())
    assert obj["unit_id"] is None and obj["placements"][0]["piece_id"] is None
    obj.update(
        unit_id="U",
        run_id="run1",
        firmware="1",
        recorded_at="2026-01-02T10:00:00Z",
        operator_id="fixture",
        inspection_complete=True,
        assembly_label="label.png",
    )
    obj["placements"][0].update(
        part_id="bracket",
        side="left",
        piece_id="p-1",
        lot_id="l1",
        installed_photo="mount.png",
    )
    Image.new("RGB", (5, 5), "red").save(tmp_path / "label.png")
    Image.new("RGB", (5, 5), "green").save(tmp_path / "mount.png")
    store(draft, obj)
    rec = tmp_path / "installed.json"
    assert main(["dossier", "fit-record", str(draft), *opts, "--out", str(rec)]) == 0
    pin = json.loads(capsys.readouterr().out)["installation_sha256"]
    subject = [
        "--installation-ref",
        "installed.json",
        "--expect-installation-sha256",
        pin,
        "--source",
        source,
        "--unit-id",
        "U",
        "--run-id",
        "run1",
    ]
    assert main(["dossier", "fit-check", "bom.json", *opts, *subject]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "PASS" and report["release_status"] == "INCONCLUSIVE"
    stage = tmp_path / "station-plan.json"
    store(
        stage,
        {
            "schema": "simtrail.quality-plan/1",
            "profile": "demo",
            "hardware_revision": "A",
            "stage": "installation",
            "fixture_id": "bench",
            "fixture_revision": "1",
            "checks": [
                {
                    "id": "fit",
                    "kind": "boolean",
                    "label": "Inventory recorded",
                    "expected": True,
                    "basis": "Fictional installation record",
                    "source": source,
                    "evidence_pointer": "/inspection_complete",
                }
            ],
        },
    )
    capture = tmp_path / "station-capture.json"
    assert (
        main(
            [
                "dossier",
                "fit-capture",
                "bom.json",
                *opts,
                *subject,
                "--quality-plan",
                str(stage),
                "--check",
                "fit",
                "--out",
                str(capture),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "intake",
                "run",
                str(capture),
                "--plan",
                str(stage),
                "--evidence-root",
                str(tmp_path),
                "--db",
                str(tmp_path / "station.db"),
            ]
        )
        == 0
    )
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["capture"]["observations"]["fit"]["evidence"]["sha256"] == pin
    if source == "hardware":
        rows = tmp_path / "hardware-rows.json"
        assert (
            main(
                [
                    "dossier",
                    "station-rows",
                    "fit-station",
                    str(stage),
                    "--prefix",
                    "unit",
                    "--owner",
                    "inspector",
                    "--next-action",
                    "Recheck both labels against the frozen drawing.",
                    "--firmware",
                    "@unit",
                    "--out",
                    str(rows),
                ]
            )
            == 0
        )
        master = tmp_path / "unit-plan.json"
        assert (
            main(
                [
                    "dossier",
                    "assemble",
                    str(rows),
                    "--model",
                    conf["model"],
                    "--hardware-revision",
                    "A",
                    "--configuration",
                    conf["configuration"],
                    "--firmware-mode",
                    "exact",
                    "--firmware",
                    "1",
                    "--unit-id",
                    "U",
                    "--configuration-requirement-id",
                    "unit.fit",
                    "--configuration-sha256",
                    cp,
                    "--out",
                    str(master),
                ]
            )
            == 0
        )
        master_pin = json.loads(capsys.readouterr().out)["plan_sha256"]
        mapping = tmp_path / "stations.json"
        store(mapping, {"fit-station": {"ledger": "station.db", "evidence_root": "."}})
        folder = tmp_path / "ready"
        assert (
            main(
                [
                    "dossier",
                    "snapshot",
                    str(master),
                    "--expect-plan-sha256",
                    master_pin,
                    "--stations",
                    str(mapping),
                    "--out",
                    str(folder),
                ]
            )
            == 0
        )
        stamp = json.loads(capsys.readouterr().out)
        assert stamp["status"] == "READY_FOR_HUMAN_REVIEW"
    (tmp_path / "mount.png").unlink()
    if source == "hardware":
        assert (
            main(
                [
                    "dossier",
                    "recheck",
                    str(folder),
                    "--expect-receipt-sha256",
                    stamp["receipt_sha256"],
                    "--stations",
                    str(mapping),
                ]
            )
            == 1
        )
        current = json.loads(capsys.readouterr().out)
        assert (
            current["snapshot_integrity"] == "VERIFIED"
            and current["current_status"] == "HOLD"
        )
        assert [v["id"] for v in current["changed_requirements"]] == ["unit.fit"]

    assert main(["dossier", "fit-check", "bom.json", *opts, *subject]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "INCONCLUSIVE"
