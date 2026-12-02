import hashlib
import json
import subprocess
import sys
from pathlib import Path

from simtrail import servo_evidence, servo_probe, servo_roster

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "servo-receipt"


def test_public_servo_example_replays_original_packets_and_catches_planned_collision(
    tmp_path,
):
    out = tmp_path / "receiving"
    cmd = [sys.executable, str(EXAMPLE / "generate.py"), str(out)]
    result = subprocess.run(cmd, check=True, text=True, capture_output=True)
    summary = json.loads(result.stdout)
    assert summary["pieces"] == {
        "A1": "PASS",
        "B2": "PASS",
        "C3": "FAIL",
        "D4": "INCONCLUSIVE",
        "E5": "INCONCLUSIVE",
    }
    assert summary["issues"] == ["duplicate_primary_id"] and summary["roster"] == "FAIL"

    acquisition_ids = set()
    for tag, expected in summary["pieces"].items():
        path = out / "cases" / tag
        index_ref = (path / "index.json").relative_to(out).as_posix()
        report = servo_evidence.replay_servo(
            index_ref,
            expected_index_sha256=hashlib.sha256(
                (out / index_ref).read_bytes()
            ).hexdigest(),
            expected_registration_sha256=hashlib.sha256(
                (path / "registration.json").read_bytes()
            ).hexdigest(),
            evidence_root=out,
        )
        assert report == json.loads((path / "report.json").read_text())
        assert (
            report["status"] == expected and report["physical_status"] == "INCONCLUSIVE"
        )
        trace = json.loads((path / "trace.json").read_text())
        acquisition_ids.add(trace["identity"]["acquisition_id"])
        assert report["source"] == trace["identity"]["source"] == "synthetic"
        assert (path / "tag.png").is_file()
        for op in trace["operations"]:
            request = bytes.fromhex(op["tx_hex"])
            assert request in (
                servo_probe.ping_request(17),
                servo_probe.identity_request(17),
            )
        if tag == "D4":
            assert (
                trace["operations"][0]["rx_hex"] == ""
                and report["reason"] == "no_response"
            )
        if tag == "E5":
            assert report["observed_id"] is None and report["reason"] == "crc_mismatch"
    assert len(acquisition_ids) == 5

    roster = servo_roster.evaluate(
        "roster.json",
        "observations.json",
        evidence_root=out,
        expected_roster_sha256=hashlib.sha256(
            (out / "roster.json").read_bytes()
        ).hexdigest(),
    )
    assert (
        roster == json.loads((out / "roster-report.json").read_text())
        and roster["physical_status"] == "INCONCLUSIVE"
    )
    collision = roster["issues"][0]
    assert set(collision["slots"]) == {"inlet", "outlet"}
    assert collision["details"] == {"bus_id": "display-loop", "primary_id": 17}
    html = (out / "example.html").read_text()
    assert html == (EXAMPLE / "example.html").read_text()
    assert html.count("data:image/png;base64,") == 5 and "仅 PING / PING only" in html
    assert "<script" not in html and "∅" in html
    before = (out / "cases/A1/trace.json").read_bytes()
    retry = subprocess.run(cmd, check=False, text=True, capture_output=True)
    assert retry.returncode != 0 and "new or empty" in retry.stderr
    assert before == (out / "cases/A1/trace.json").read_bytes()
