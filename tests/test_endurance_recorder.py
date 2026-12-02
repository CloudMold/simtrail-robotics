import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from runpy import run_path

from test_endurance_capture import station


def test_standalone_zipapp_records_a_live_fixture_without_site_packages(tmp_path):
    from simtrail.endurance_evidence import build_endurance

    registration, _ = station(tmp_path)
    registration.update(duration_ns=600_000_000, max_gap_ns=450_000_000)
    map_path = tmp_path / "inputs.json"
    inputs = json.loads(map_path.read_bytes())
    inputs["max_feed_age_ns"] = 400_000_000
    map_path.write_text(json.dumps(inputs))
    registration["collector_config"] = {
        "ref": "inputs.json",
        "sha256": hashlib.sha256(map_path.read_bytes()).hexdigest(),
    }
    reg_path = tmp_path / "reg.json"
    reg_path.write_text(json.dumps(registration))
    digest = hashlib.sha256(reg_path.read_bytes()).hexdigest()
    builder = (
        Path(__file__).resolve().parents[1] / "scripts/build_endurance_recorder.py"
    )
    program = tmp_path / "recorder.pyz"
    run_path(str(builder))["build"](program)
    stop = threading.Event()
    ready = threading.Event()

    def monitor():
        while not stop.is_set():
            feed = {
                "schema": "simtrail.endurance-live/1",
                "clock_id": registration["clock_id"],
                "boot_id": "virtual-boot",
                "t_ns": time.monotonic_ns(),
                "unit_id": registration["unit_id"],
                "run_id": registration["run_id"],
                "dropped_total": 0,
                "conditions": {
                    k: registration[k]
                    for k in ("workload_id", "power_id", "environment_id")
                },
                "channels": {
                    "stalls": {"value": 7, "epoch": "fixture-counter", "valid": True}
                },
            }
            temp = tmp_path / "feed-next.json"
            temp.write_text(json.dumps(feed))
            os.replace(temp, tmp_path / "feed.json")
            ready.set()
            stop.wait(0.01)

    worker = threading.Thread(target=monitor)
    worker.start()
    try:
        assert ready.wait(2)
        # -I -S disables the checkout, user packages and site initialization.
        run = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                str(program),
                "collect",
                "--registration",
                "reg.json",
                "--expect-registration-sha256",
                digest,
                "--inputs",
                "inputs.json",
                "--period-ms",
                "100",
                "--evidence-root",
                ".",
                "--out",
                "live",
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert run.returncode == 0, run.stderr
    finally:
        stop.set()
        worker.join(timeout=2)
    receipt = json.loads(run.stdout)
    assert receipt["complete"] and receipt["stop_reason"] == "planned_window_elapsed"
    _, r = build_endurance(
        "reg.json",
        "live/acquisition.json",
        expected_registration_sha256=digest,
        evidence_root=tmp_path,
        run_id=registration["run_id"],
    )
    assert (
        r["evidence_integrity"] == "VERIFIED" and r["physical_status"] == "INCONCLUSIVE"
    )
    rows = [
        json.loads(row)
        for row in (tmp_path / "live/samples.jsonl").read_bytes().splitlines()
    ]
    assert (
        len(rows) >= 2
        and rows[-1]["t_ns"] - rows[0]["t_ns"] >= registration["duration_ns"]
    )
    assert any(row["channels"]["stalls"]["value"] == 7 for row in rows)
