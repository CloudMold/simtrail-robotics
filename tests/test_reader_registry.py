import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from simtrail.reader_registry import lookup, register


def registration():
    return {
        "schema": "simtrail.reader-batch-registration/1",
        "source": "synthetic",
        "unit_id": "fixture-A",
        "hardware_revision": "A",
        "firmware": "test",
        "fixture_id": "f",
        "fixture_revision": "1",
        "run_id": "launch-1",
        "readers": ["reader-A", "reader-B"],
        "rounds": 2,
        "trial_ids": ["trial-1", "trial-2"],
        "statistic": "p95",
        "deadline_ns": 150000000,
        "stimulus_definition": "Lamp lights up",
        "response_definition": "Slider crosses notch",
        "error_bound_ns": None,
        "calibration": None,
    }


def test_registry_freezes_bytes_and_survives_concurrent_retries(tmp_path):
    db = tmp_path / "records" / "registry.db"
    obj = registration()
    raw = json.dumps(obj).encode()
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: register(db, raw), range(12)))
    assert all(x == results[0] for x in results)
    assert lookup(db, obj["source"], obj["unit_id"], obj["run_id"]) == results[0]
    with pytest.raises(ValueError, match="already have"):
        register(db, json.dumps(obj | {"trial_ids": ["trial-1"]}).encode())
    assert lookup(db, obj["source"], obj["unit_id"], obj["run_id"]) == results[0]
    with pytest.raises(ValueError):
        lookup(db, "hardware", obj["unit_id"], obj["run_id"])
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE registrations SET registered_at=?", ("2020-01-01T00:00:00Z",)
        )
    with pytest.raises(ValueError, match="integrity"):
        lookup(db, obj["source"], obj["unit_id"], obj["run_id"])


def test_unrelated_db_and_missing_registry_are_preserved(tmp_path):
    db = tmp_path / "other.sqlite3"
    with pytest.raises(ValueError):
        lookup(db, "hardware", "u", "r")
    assert not db.exists()
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE user_stuff(note)")
    with pytest.raises(ValueError):
        register(db, json.dumps(registration()).encode())
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT name FROM sqlite_master").fetchall() == [
            ("user_stuff",)
        ]
