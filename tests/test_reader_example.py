import base64
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from simtrail import quality_readers

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/reader-study/generate.py"


def test_public_reader_example_generates_visible_frames_and_replays(tmp_path):
    output = tmp_path / "study"
    output.mkdir()
    cmd = [sys.executable, str(EXAMPLE), str(output)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    expected = json.loads((output / "expected.json").read_text())
    assert json.loads(result.stdout) == expected

    plan = json.loads((output / "plan.json").read_text())
    evidence = output / "evidence"
    originals = {}
    for case in plan["cases"]:
        raw = (evidence / case["source_ref"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == case["sha256"]
        original = json.loads(raw)
        frames = [
            base64.b64decode(f["gray8_b64"], validate=True) for f in original["frames"]
        ]
        assert original["source"] == "synthetic"
        assert all(
            len(frame) == original["width"] * original["height"] for frame in frames
        )
        originals[case["case_id"]] = frames
        # The center of the actual cue changes from dark to bright on frame 2.
        led = original["width"] * 18 + 18
        assert frames[1][led] < frames[2][led]

    assert originals["clear"][3] != originals["clear"][4]
    assert originals["late"][3] == originals["late"][4]
    assert originals["late"][7] != originals["late"][8]
    assert len(set(originals["boundary"][3:8])) == 5
    assert len(set(originals["obscured"][2:])) == 1
    packets = sorted((output / "blind").glob("*.html"))
    answers = sorted((output / "responses").glob("*.json"))
    assert len(packets) == len(answers) == 4
    for path in packets:
        text = path.read_text()
        assert "gray8_b64" in text and "simtrail.reader-packet/1" in text
        assert not any(c["source_ref"] in text for c in plan["cases"])

    sheets = [json.loads(p.read_text()) for p in answers]
    report = quality_readers.evaluate(plan, sheets, evidence_root=evidence)
    assert expected["status"] == report["status"] == "INCOMPLETE"
    assert (
        report["scored_reads"],
        report["missing_reads"],
        report["expected_reads"],
    ) == (12, 4, 16)
    summary = expected["cases"]
    assert summary["clear"]["verdicts"] == ["PASS"] * 4
    assert summary["late"]["verdicts"] == ["FAIL"] * 4
    assert summary["obscured"]["verdicts"] == ["INCONCLUSIVE"] * 4
    boundary = summary["boundary"]
    assert boundary["verdicts"] == ["PASS", "INCONCLUSIVE", "FAIL", "INCONCLUSIVE"]
    assert boundary["threshold_overlaps"] == 2 and boundary["decision_conflict"]
    assert set(boundary["within_reader_spread_ns"].values()) == {40_000_000}
    assert boundary["max_paired_difference_ns"] == 120_000_000

    fresh = tmp_path / "second-study"
    subprocess.run(
        [sys.executable, str(EXAMPLE), str(fresh)], capture_output=True, check=True
    )
    for asset in output.rglob("*"):
        if asset.is_file():
            assert (
                asset.read_bytes() == (fresh / asset.relative_to(output)).read_bytes()
            )

    # Public examples must not replace data or filled annotations on rerun.
    rerun = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert rerun.returncode != 0 and "new or empty" in rerun.stderr
    assert json.loads((output / "expected.json").read_text()) == expected
