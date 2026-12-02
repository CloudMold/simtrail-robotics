import base64
import json

import pytest

from simtrail.cli import main
from simtrail.quality_readers import case_token


def sequence():
    return {
        "schema": "simtrail.frame-sequence/1",
        "source": "synthetic",
        "unit_id": "unit-1",
        "firmware": "F1",
        "hardware_revision": "A",
        "fixture_id": "desk",
        "fixture_revision": "1",
        "case_id": "clip",
        "clock_id": "video-pts",
        "width": 1,
        "height": 1,
        "frames": [
            {
                "timestamp_ns": t * 1000000,
                "gray8_b64": base64.b64encode(bytes([i])).decode(),
            }
            for i, t in enumerate((0, 10, 30, 60, 70))
        ],
    }


def test_make_plan_collect_and_review(tmp_path, capsys):
    src = tmp_path / "clip.json"
    src.write_text(json.dumps(sequence()))
    plan_path = tmp_path / "study.json"
    create = [
        "readers",
        "plan",
        "clip.json",
        "--evidence-root",
        str(tmp_path),
        "--out",
        str(plan_path),
        "--study-id",
        "sample",
        "--reader",
        "a",
        "--reader",
        "b",
        "--rounds",
        "2",
        "--stimulus-definition",
        "visible <cue>",
        "--response-definition",
        "visible mark",
        "--deadline-ms",
        "62.000001",
    ]
    assert main(create) == 0
    plan = json.loads(plan_path.read_text())
    assert plan["deadline_ns"] == 62000001
    assert main(create) == 2  # preserve existing plan
    raw = tmp_path / "sheet.html"
    assert (
        main(
            [
                "readers",
                "packet",
                "--plan",
                str(plan_path),
                "--reader",
                "a",
                "--round",
                "1",
                "--out",
                str(raw),
            ]
        )
        == 0
    )
    assert "visible" in raw.read_text()
    compare = ["readers", "compare", "--plan", str(plan_path)]
    assert main(compare) == 0
    blank = json.loads(capsys.readouterr().out)
    assert blank["scored_reads"] == 0 and blank["expected_reads"] == 4
    answers = []
    for who in ("a", "b"):
        for turn in (1, 2):
            ans = tmp_path / f"{who}-{turn}.json"
            ans.write_text(
                json.dumps(
                    {
                        "schema": "simtrail.reader-sheet/1",
                        "plan_sha256": blank["plan_sha256"],
                        "reader_id": who,
                        "round_number": turn,
                        "session_id": ans.stem,
                        "annotations": [
                            {
                                "case_token": case_token(plan, who, turn, "clip"),
                                "stimulus_frame": 1,
                                "response_frame": 3,
                            }
                        ],
                    }
                )
            )
            answers.append(str(ans))
    assert main(compare + answers) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "COMPLETE"
    assert all(r["status"] == "PASS" for r in result["cases"][0]["reads"])
    assert main(compare + answers + ["--format", "html"]) == 0
    html = capsys.readouterr().out
    assert "visible &lt;cue&gt;" in html and "62.000001 ms" in html
    src.write_text("{}")
    assert main(compare + answers) == 0
    result = json.loads(capsys.readouterr().out)
    assert (
        result["scored_reads"] == 0
        and result["sources"]["clip"]["status"] == "UNVERIFIED"
    )


@pytest.mark.parametrize("value", ("0.0000001", "-2", "NaN", "10000000000000000"))
def test_deadline_must_be_exact_positive_nanoseconds(value):
    from argparse import ArgumentTypeError

    from simtrail.reader_cli import _deadline

    with pytest.raises(ArgumentTypeError):
        _deadline(value)
