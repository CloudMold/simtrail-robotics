from concurrent.futures import ThreadPoolExecutor
import copy
import json
import sqlite3

import pytest

from simtrail import cli, intake, intake_store
from simtrail.inspection_fixture import example_captures


def test_lifecycle_and_report_export(tmp_path, capsys):
    db = tmp_path / "history.sqlite3"
    cases = example_captures()
    baseline = None
    for name, action, expected in [("faulty", "run", 1), ("repaired", "retest", 0)]:
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(cases[name]))
        args = ["intake", action, str(path), "--db", str(db)]
        if action == "retest":
            assert baseline is not None
            args += ["--against", baseline["record_id"], "--action", "重新校准并复测"]
        assert cli.main(args) == expected
        result = json.loads(capsys.readouterr().out)
        if action == "run":
            baseline = result
            assert result["parent_id"] is None
        else:
            assert result["parent_id"] == baseline["record_id"]
            assert result["comparison"]["before_status"] == "FAIL"
            assert result["comparison"]["after_status"] == "PASS"
            assert "joint.right_knee" in result["comparison"]["resolved"]
            assert result["comparison"]["regressed"] == []
    assert cli.main(["intake", "show", result["record_id"], "--db", str(db)]) == 0
    assert json.loads(capsys.readouterr().out) == result
    assert result["capture"] == cases["repaired"]
    assert result["action_note"] == "重新校准并复测"
    assert len(result["identity"]["fixture_identity_sha256"]) == 64
    assert result["identity"]["recipe_sha256"] == result["report"]["recipe_sha256"]
    assert len(intake_store.history(db, baseline["unit_id"])) == 2


def test_parallel_retries_and_id_conflict(tmp_path):
    db = tmp_path / "inspection.sqlite3"
    cases = example_captures()
    with ThreadPoolExecutor(max_workers=4) as pool:
        first = list(
            pool.map(lambda _: intake_store.save(db, cases["faulty"]), range(4))
        )
    assert len({x["record_id"] for x in first}) == 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        next_ = list(
            pool.map(
                lambda _: intake_store.save(db, cases["repaired"], against="latest"),
                range(4),
            )
        )
    assert len({x["record_id"] for x in next_}) == 1
    edited = dict(cases["repaired"], firmware="changed")
    with pytest.raises(ValueError, match="run_id"):
        intake_store.save(db, edited, against="latest")
    assert len(intake_store.history(db, cases["faulty"]["unit_id"])) == 2


@pytest.mark.parametrize(
    "key,value",
    [
        ("source", "hardware"),
        ("unit_id", "a-different-duck"),
        ("firmware", "2.0"),
        ("fixture_id", "other"),
        ("fixture_revision", "vB"),
        ("hardware_revision", "vB"),
        ("fixture_manifest_sha256", "a" * 64),
    ],
)
def test_refuses_mismatched_retests_atomically(tmp_path, key, value):
    db = tmp_path / "qc.sqlite3"
    cases = example_captures()
    baseline = intake_store.save(db, cases["faulty"])
    changed = dict(cases["repaired"], **{key: value})
    with pytest.raises(ValueError, match="Incompatible"):
        intake_store.save(db, changed, against=baseline["record_id"])
    assert len(intake_store.history(db, baseline["unit_id"])) == 1


def test_retest_requires_fresh_observations_and_current_parent(tmp_path):
    db = tmp_path / "records.sqlite3"
    cases = example_captures()
    with pytest.raises(ValueError, match="baseline"):
        intake_store.save(db, cases["repaired"], against="latest")
    assert not db.exists()
    initial = intake_store.save(db, cases["faulty"])
    late = dict(cases["repaired"], recorded_at="2026-12-01T10:10:00+02:00")
    with pytest.raises(ValueError, match="later"):
        intake_store.save(db, late, against=initial["record_id"])
    retest = intake_store.save(db, cases["repaired"], against="latest")
    third = copy.deepcopy(cases["repaired"])
    third["run_id"] += "-3"
    third["recorded_at"] = "2026-12-01T12:10:00Z"
    with pytest.raises(ValueError, match="latest inspection"):
        intake_store.save(db, third, against=initial["record_id"])
    assert [r["record_id"] for r in intake_store.history(db, initial["unit_id"])] == [
        initial["record_id"],
        retest["record_id"],
    ]


def test_hardware_comparison_requires_declared_revisions(tmp_path):
    cases = example_captures()
    hardware = dict(cases["faulty"], source="hardware")
    hardware.pop("hardware_revision")
    first = intake_store.save(tmp_path / "qc.sqlite3", hardware)
    other = dict(cases["repaired"], source="hardware")
    other.pop("hardware_revision")
    with pytest.raises(ValueError, match="hardware_revision"):
        intake_store.save(tmp_path / "qc.sqlite3", other, against=first["record_id"])


def test_tampered_archive_and_wrong_database_are_rejected(tmp_path):
    db = tmp_path / "records.sqlite3"
    capture = example_captures()["healthy"]
    row = intake_store.save(db, capture)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE inspections SET envelope='{}'")
    with pytest.raises(ValueError, match="integrity"):
        intake_store.show(db, row["record_id"])
    other = tmp_path / "unrelated.sqlite3"
    with sqlite3.connect(other) as conn:
        conn.execute("CREATE TABLE unrelated (val INTEGER)")
    with pytest.raises(ValueError, match="Unrecognized"):
        intake_store.save(other, capture)


@pytest.mark.parametrize(
    "raw", [b'{"x":{"y":0,"y":1}}', b'{"v":NaN}', b'{"v":1e999}', b" " * 2_000_001]
)
def test_read_rejects_ambiguous_or_unbounded_input(raw):
    with pytest.raises(ValueError):
        intake.parse_input(raw)
