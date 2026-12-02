import hashlib
import json
import sqlite3

import pytest

from simtrail import cli, quality
from simtrail.intake_shadow import summarize
from simtrail.intake_store import history, save, show


def bench_plan(source="synthetic", **identity):
    return {
        "schema": quality.PLAN_SCHEMA,
        "profile": "bench",
        "hardware_revision": "A",
        "fixture_id": "indicator",
        "fixture_revision": "1",
        "stage": "assembly",
        **identity,
        "checks": [
            {
                "id": "signal",
                "kind": "boolean",
                "label": "Indicator responded",
                "basis": "Bench test procedure 1",
                "source": source,
                "expected": True,
                "evidence_pointer": "/signal",
            }
        ],
    }


def measurement(directory, plan, run, signal, unit="sample-1"):
    data = quality.template(plan)
    artifact = directory / f"trace-{run}.json"
    raw = json.dumps({"signal": signal}).encode()
    artifact.write_bytes(raw)
    run_id = f"reading-{run}"
    data.update(
        unit_id=unit,
        firmware="test",
        run_id=run_id,
        recorded_at=f"2025-01-{run:02d}T08:00:00Z",
    )
    data["observations"]["signal"].update(
        run_id=run_id,
        values=[signal],
        evidence={"ref": artifact.name, "sha256": hashlib.sha256(raw).hexdigest()},
    )
    return data


def test_command_lifecycle_with_local_plan(tmp_path, capsys):
    plan = bench_plan()
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    db = tmp_path / "history.sqlite"
    capture = tmp_path / "capture.json"
    selection = ["--plan", str(plan_path)]
    store = ["--db", str(db)]
    assert cli.main(["intake", "template", *selection]) == 0
    assert json.loads(capsys.readouterr().out) == quality.template(plan)

    first = measurement(tmp_path, plan, 1, False)
    capture.write_text(json.dumps(first))
    assert cli.main(["intake", "evaluate", str(capture)]) == 2
    assert "--plan" in capsys.readouterr().err
    assert cli.main(["intake", "run", str(capture), *store, *selection]) == 1
    initial = json.loads(capsys.readouterr().out)
    assert (
        initial["report"]["checks"][0]["value_provenance"] == "matched_attachment_json"
    )

    separate = tmp_path / "fixture"
    separate.mkdir()
    second = measurement(separate, plan, 2, True)
    capture.write_text(json.dumps(second))
    assert cli.main(["intake", "evaluate", str(capture), *selection]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "INCONCLUSIVE"
    retry = [
        "intake",
        "retest",
        str(capture),
        *store,
        *selection,
        "--evidence-root",
        str(separate),
        "--against",
        "latest",
        "--action",
        "Reseated connector",
    ]
    assert cli.main(retry) == 0
    repaired = json.loads(capsys.readouterr().out)
    assert repaired["comparison"]["resolved"] == ["signal"]
    assert repaired["parent_id"] == initial["record_id"]
    assert (
        repaired["identity"]["recipe_sha256"]
        == second["plan_sha256"]
        == quality.plan_digest(plan)
    )
    assert repaired["identity"]["stage"] == plan["stage"]
    assert repaired["recipe"] == plan
    assert str(separate) not in json.dumps(repaired)
    assert cli.main(retry) == 0
    assert json.loads(capsys.readouterr().out) == repaired

    (separate / "trace-2.json").write_text("{}")
    assert cli.main(retry) == 2
    assert "different evidence" in capsys.readouterr().err
    plan_path.unlink()
    assert show(db, repaired["record_id"]) == repaired
    assert len(history(db, second["unit_id"])) == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "simtrail.quality-capture/2"),
        ("source", "hardware"),
        ("plan_sha256", "a" * 64),
        ("stage", "other"),
        ("profile", "other"),
        ("hardware_revision", "other"),
        ("fixture_id", "other"),
        ("fixture_revision", "other"),
    ],
)
def test_archive_requires_capture_bound_to_supplied_plan(tmp_path, field, value):
    plan = bench_plan()
    capture = measurement(tmp_path, plan, 1, True)
    db = tmp_path / "history.sqlite"
    with pytest.raises(ValueError, match="explicit plan"):
        save(db, capture)
    capture[field] = value
    with pytest.raises(ValueError, match="selected plan"):
        save(db, capture, plan=plan, evidence_root=tmp_path)
    assert not db.exists()


def test_independent_stages_and_revised_criterion_retests(tmp_path):
    db = tmp_path / "history.sqlite"
    plan = bench_plan()
    baseline = save(
        db, measurement(tmp_path, plan, 1, False), plan=plan, evidence_root=tmp_path
    )
    other = bench_plan(stage="packaging")
    save(db, measurement(tmp_path, other, 2, True), plan=other, evidence_root=tmp_path)
    with pytest.raises(ValueError, match="Incompatible retest"):
        save(
            db,
            measurement(tmp_path, other, 3, True),
            plan=other,
            evidence_root=tmp_path,
            against=baseline["record_id"],
        )
    retry = measurement(tmp_path, plan, 4, True)
    repaired = save(db, retry, plan=plan, against="latest", evidence_root=tmp_path)
    assert repaired["parent_id"] == baseline["record_id"]

    changed = bench_plan()
    changed["checks"][0]["expected"] = False
    with pytest.raises(ValueError, match="recipe_sha256"):
        save(
            db,
            measurement(tmp_path, changed, 5, False),
            plan=changed,
            against="latest",
            evidence_root=tmp_path,
        )
    assert len(history(db, retry["unit_id"])) == 3


def test_digital_design_can_be_archived_but_cannot_enter_factory_cohort(tmp_path):
    db = tmp_path / "history.sqlite"
    plan = bench_plan("digital-design")
    capture = measurement(tmp_path, plan, 1, True)
    result = save(db, capture, plan=plan, evidence_root=tmp_path)
    assert result["report"]["status"] == "PASS"
    assert history(db, capture["unit_id"], "digital-design")[0]["profile"] == "bench"
    entry = {
        "record_id": result["record_id"],
        "unit_id": result["unit_id"],
        "reference_id": "manual-1",
        "reference": "good",
    }
    with pytest.raises(ValueError, match="factory reference"):
        summarize(
            db,
            {"schema": "simtrail.shadow-reference/1", "lot": "bench", "units": [entry]},
        )


def test_corrupt_stage_cannot_hide_latest_retest(tmp_path):
    db = tmp_path / "history.sqlite"
    plan = bench_plan()
    for run in (1, 2):
        capture = measurement(tmp_path, plan, run, True)
        latest = save(db, capture, plan=plan, evidence_root=tmp_path)
    with sqlite3.connect(db) as connection:
        (encoded,) = connection.execute(
            "SELECT envelope FROM inspections WHERE record_id=?", (latest["record_id"],)
        ).fetchone()
        envelope = json.loads(encoded)
        envelope["identity"]["stage"] = "different"
        connection.execute(
            "UPDATE inspections SET envelope=? WHERE record_id=?",
            (json.dumps(envelope), latest["record_id"]),
        )
    with pytest.raises(ValueError, match="integrity check"):
        save(
            db,
            measurement(tmp_path, plan, 3, True),
            plan=plan,
            evidence_root=tmp_path,
            against="latest",
        )
