import json
from pathlib import Path
from runpy import run_path

from simtrail.cli import main


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2))


def test_timing_manifest_becomes_frozen_batch_protocol(tmp_path):
    manifest = {
        "schema": "simtrail.timing-manifest/1",
        "identity": {
            "source": "synthetic",
            "unit_id": "unit",
            "firmware": "f",
            "hardware_revision": "A",
            "fixture_id": "sensor",
            "fixture_revision": "1",
            "run_id": "trial-run",
        },
        "clock_id": "counter",
        "time_unit": "ns",
        "observation_ms": 100,
        "trial_ids": ["a", "b", "c"],
        "stimulus_channel": "lamp",
        "response_channel": "camera",
        "end_channel": "record-end",
    }
    quality = {
        "schema": "simtrail.quality-plan/1",
        "profile": "module",
        "stage": "readiness",
        "hardware_revision": "A",
        "fixture_id": "sensor",
        "fixture_revision": "1",
        "checks": [
            {
                "kind": "numeric",
                "id": "timing",
                "label": "timing",
                "basis": "fictional",
                "source": "synthetic",
                "unit": "ms",
                "stat": "p95",
                "min_samples": 3,
                "upper": {"value": 100, "inclusive": True},
            }
        ],
    }
    save(tmp_path / "plan.json", quality)
    save(tmp_path / "manifest.json", manifest)
    reg = tmp_path / "reg.json"
    cmd = [
        "readers",
        "protocol",
        "--quality-plan",
        str(tmp_path / "plan.json"),
        "--timing-manifest",
        str(tmp_path / "manifest.json"),
        "--check",
        "timing",
        "--reader",
        "a",
        "--reader",
        "b",
        "--stimulus-definition",
        "Light on",
        "--response-definition",
        "Arm crosses line",
        "--out",
        str(reg),
    ]
    assert main(cmd) == 0
    obj = json.loads(reg.read_bytes())
    assert obj["trial_ids"] == ["a", "b", "c"] and obj["deadline_ns"] == 100_000_000
    assert obj["error_bound_ns"] is None
    options = ["--registration", str(reg), "--registry", str(tmp_path / "registry.db")]
    assert main(["readers", "register", *options]) == 0
    meta = tmp_path / "meta.json"
    assert (
        main(
            [
                "readers",
                "acquisition",
                *options,
                "--trial",
                "b",
                "--clock-id",
                "camera",
                "--out",
                str(meta),
            ]
        )
        == 0
    )
    assert json.loads(meta.read_bytes())["batch_binding"]["run_id"] == "trial-run"
    obj["deadline_ns"] += 1
    save(reg, obj)
    assert (
        main(
            [
                "readers",
                "acquisition",
                *options,
                "--trial",
                "b",
                "--clock-id",
                "cam",
                "--out",
                str(tmp_path / "changed"),
            ]
        )
        == 2
    )
    manifest["trial_ids"].pop()
    save(tmp_path / "manifest.json", manifest)
    assert main(cmd[:-1] + [str(tmp_path / "tooshort")]) == 2


def test_operator_can_rebuild_index_and_archive_criterion(tmp_path, capsys):
    demo = Path(__file__).resolve().parents[1] / "examples/reader-batch/generate.py"
    root = tmp_path / "one"
    run_path(str(demo))["scenario"](root, "one", "p90", 2_000_000, False)
    opts = [
        "--registration",
        str(root / "registration.json"),
        "--registry",
        str(tmp_path / "station.sqlite3"),
    ]
    evidence = ["--evidence-root", str(root)]
    plan = root / "rebuilt.json"
    frames = sorted(
        p.relative_to(root).as_posix() for p in (root / "evidence").glob("*.json")
    )
    assert (
        main(["readers", "batch-plan", *opts, *evidence, *frames, "--out", str(plan)])
        == 0
    )
    assert json.loads(plan.read_bytes()) == json.loads(
        (root / "reader-plan.json").read_bytes()
    )
    sheets = sorted(
        p.relative_to(root).as_posix() for p in (root / "responses").glob("*.json")
    )
    assert (
        main(
            [
                "readers",
                "batch",
                *opts,
                *evidence,
                "--plan-ref",
                "rebuilt.json",
                *sheets,
                "--out",
                str(root / "review.json"),
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    idx = ["review.json", "--expect-index-sha256", result["index_sha256"]]
    assert (
        main(
            [
                "readers",
                "replay",
                *opts,
                *evidence,
                *idx,
                "--format",
                "html",
                "--out",
                str(root / "checked.html"),
            ]
        )
        == 0
    )
    stage = root / "stage.json"
    assert (
        main(
            [
                "readers",
                "station-plan",
                *opts,
                "--profile",
                "fixture",
                "--stage",
                "test",
                "--check",
                "clock",
                "--label",
                "Optical delay",
                "--basis",
                "Synthetic",
                "--out",
                str(stage),
            ]
        )
        == 0
    )
    cap = root / "capture.json"
    assert (
        main(
            [
                "readers",
                "capture",
                *opts,
                *evidence,
                *idx,
                "--quality-plan",
                str(stage),
                "--check",
                "clock",
                "--recorded-at",
                "2026-02-01T10:00:00Z",
                "--out",
                str(cap),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "intake",
                "run",
                str(cap),
                "--plan",
                str(stage),
                *evidence,
                "--registry",
                str(tmp_path / "station.sqlite3"),
                "--db",
                str(tmp_path / "ledger.db"),
            ]
        )
        == 0
    )
    archived = json.loads(capsys.readouterr().out)
    assert archived["report"]["status"] == "PASS" and archived["source"] == "synthetic"
