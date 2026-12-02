import base64
import copy
import hashlib
import json

import pytest

from simtrail.quality_readers import (
    case_token,
    evaluate,
    reader_packet,
    validate_plan,
    verify_sources,
)


def source_doc(case_id="trial", start=0):
    return {
        "schema": "simtrail.frame-sequence/1",
        "source": "synthetic",
        "unit_id": "bench",
        "hardware_revision": "board",
        "firmware": "firmware",
        "fixture_id": "camera",
        "fixture_revision": "fixture",
        "case_id": case_id,
        "clock_id": "acq-clock",
        "width": 2,
        "height": 2,
        "frames": [
            {
                "timestamp_ns": start + t,
                "gray8_b64": base64.b64encode(bytes([i, i + 1, i + 2, i + 3])).decode(),
            }
            for i, t in enumerate([0, 7, 19, 26, 39, 67, 100])
        ],
    }


def write(root, doc):
    path = root / (doc["case_id"] + ".json")
    data = json.dumps(doc).encode()
    path.write_bytes(data)
    return {
        "case_id": doc["case_id"],
        "source_ref": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def plan_for(root):
    doc = source_doc()
    return {
        "schema": "simtrail.reader-plan/1",
        "study_id": "reader-study",
        **{
            k: doc[k]
            for k in (
                "source",
                "unit_id",
                "firmware",
                "hardware_revision",
                "fixture_id",
                "fixture_revision",
            )
        },
        "deadline_ns": 40,
        "stimulus_definition": "First visible bright cue.",
        "response_definition": "First visible movement.",
        "readers": ["A", "B"],
        "rounds": 2,
        "cases": [write(root, doc)],
    }


def sheet(plan, root, reader, number, labels):
    packet = reader_packet(plan, reader, number, evidence_root=root)
    return {
        "schema": "simtrail.reader-sheet/1",
        "plan_sha256": packet["plan_sha256"],
        "reader_id": reader,
        "round_number": number,
        "session_id": f"{reader}-{number}",
        "annotations": [
            {
                "case_token": packet["cases"][0]["case_token"],
                "stimulus_frame": labels[0],
                "response_frame": labels[1],
            }
        ],
    }


def test_consistent_packet_assets_but_no_public_answer(tmp_path):
    plan = plan_for(tmp_path)
    plan["cases"].append(
        write(tmp_path, source_doc("second") | {"width": 4, "height": 1})
    )
    x = reader_packet(plan, "A", 1, evidence_root=tmp_path)
    y = reader_packet(plan, "B", 2, evidence_root=tmp_path)
    assert {c["case_token"] for c in x["cases"]}.isdisjoint(
        {c["case_token"] for c in y["cases"]}
    )
    assert x == reader_packet(plan, "A", 1, evidence_root=tmp_path)
    assert (
        "deadline_ns" not in x
        and "unit_id" not in x
        and x["stimulus_definition"] == plan["stimulus_definition"]
    )
    for case in x["cases"]:
        assert set(case) == {"case_token", "width", "height", "frames"}
        assert case["frames"][-1]["elapsed_ns"] == 100
        assert case_token(plan, "A", 1, "trial") in {
            c["case_token"] for c in x["cases"]
        }


def test_variable_intervals_reader_differences_and_missing(tmp_path):
    plan = plan_for(tmp_path)
    sheets = [
        sheet(plan, tmp_path, "A", 1, (1, 2)),
        sheet(plan, tmp_path, "A", 2, (1, 5)),
        sheet(plan, tmp_path, "B", 1, (1, 6)),
        sheet(plan, tmp_path, "B", 2, (1, 5)),
    ]
    report = evaluate(plan, sheets, evidence_root=tmp_path)
    assert (
        report["status"] == "COMPLETE" and report["disposition"] == "reader_study_only"
    )
    case = report["cases"][0]
    assert [
        (r["status"], r["point_ns"], r["lower_ns"], r["upper_ns"])
        for r in case["reads"]
    ] == [
        ("PASS", 12, 0, 19),
        ("INCONCLUSIVE", 60, 32, 67),
        ("FAIL", 93, 60, 100),
        ("INCONCLUSIVE", 60, 32, 67),
    ]
    assert case["decision_conflict"] and case["decision_disagreement"]
    assert case["within_reader"][0]["point_spread_ns"] == 48
    assert case["between_readers"][0]["max_point_difference_ns"] == 81
    assert case["between_readers"][0]["paired_rounds"] == 2
    assert case["between_readers"][0]["decision_conflict"]
    # One deleted annotation and one missing sheet stay in the frozen denominator.
    sheets[0]["annotations"].clear()
    report = evaluate(plan, sheets[:-1], evidence_root=tmp_path)
    assert (
        report["status"] == "INCOMPLETE"
        and report["expected_reads"] == 4
        and report["missing_reads"] == 2
    )
    assert report["cases"][0]["between_readers"][0]["paired_rounds"] == 0


@pytest.mark.parametrize(
    ("s", "r", "threshold", "expected"),
    [
        (1, 1, 6, "INCONCLUSIVE"),
        (1, 1, 7, "PASS"),
        (1, 5, 32, "INCONCLUSIVE"),
        (1, 5, 31, "FAIL"),
        (1, 5, 67, "PASS"),
        (0, 0, 1, "INCONCLUSIVE"),
        (1, None, 100, "INCONCLUSIVE"),
        (2, 1, 100, "INCONCLUSIVE"),
        (True, 1, 100, "INCONCLUSIVE"),
        (1, 100, 100, "INCONCLUSIVE"),
    ],
)
def test_closed_intervals_and_invalid_selections(tmp_path, s, r, threshold, expected):
    plan = plan_for(tmp_path) | {"deadline_ns": threshold}
    result = evaluate(
        plan, [sheet(plan, tmp_path, "A", 1, (s, r))], evidence_root=tmp_path
    )
    row = result["cases"][0]["reads"][0]
    assert row["status"] == expected
    if s == r == 1 and type(s) is int:
        assert (row["point_ns"], row["lower_ns"], row["upper_ns"]) == (0, 0, 7)


@pytest.mark.parametrize(
    "modification",
    [
        "device",
        "source",
        "hash",
        "missing_pixels",
        "invalid_pixels",
        "duplicate_time",
        "outside",
        "clone",
        "video",
    ],
)
def test_changed_evidence_never_supplies_an_interval(tmp_path, modification):
    plan = plan_for(tmp_path)
    marks = [sheet(plan, tmp_path, "A", 1, (1, 2))]
    doc = source_doc()
    if modification == "device":
        doc["firmware"] = "changed"
    elif modification == "source":
        doc["source"] = "hardware"
    elif modification == "missing_pixels":
        del doc["frames"][1]["gray8_b64"]
    elif modification == "invalid_pixels":
        doc["frames"][1]["gray8_b64"] = "!!@@"
    elif modification == "duplicate_time":
        doc["frames"][1]["timestamp_ns"] = 0
    elif modification == "video":
        doc["video_provenance"] = {"index_ref": "index.json", "sha256": "0" * 64}
    if modification in {
        "device",
        "source",
        "missing_pixels",
        "invalid_pixels",
        "duplicate_time",
        "video",
    }:
        plan["cases"] = [write(tmp_path, doc)]
    elif modification == "outside":
        path = tmp_path / "nested"
        path.mkdir()
        (path / "link").symlink_to(tmp_path / "trial.json")
        plan["cases"][0]["source_ref"] = "link"
        tmp_path = path
    elif modification == "hash":
        (tmp_path / "trial.json").write_text("{}")
    else:
        plan["cases"].append(write(tmp_path, source_doc("clone", start=12345)))
    report = evaluate(plan, [], evidence_root=tmp_path)
    assert report["scored_reads"] == 0 and report["status"] == "INCOMPLETE"
    assert all(
        v["status"] == "UNVERIFIED"
        for v in verify_sources(plan, evidence_root=tmp_path).values()
    )
    with pytest.raises(ValueError):
        reader_packet(plan, "A", 1, evidence_root=tmp_path)
    if modification == "hash":
        assert (
            evaluate(plan, marks, evidence_root=tmp_path)["cases"][0]["reads"][0][
                "reason"
            ]
            == "unverified_source"
        )


def test_annotation_binding_and_reused_session(tmp_path):
    plan = plan_for(tmp_path)
    a = sheet(plan, tmp_path, "A", 1, (1, 2))
    b = sheet(plan, tmp_path, "B", 1, (1, 2))
    for invalid in (
        [a, a],
        [a, b | {"session_id": a["session_id"]}],
        [a | {"reader_id": "B"}],
        [a | {"round_number": 2}],
        [a | {"plan_sha256": "0" * 64}],
        [a | {"annotations": 2 * a["annotations"]}],
        [a | {"reader_id": "missing"}],
    ):
        with pytest.raises(ValueError):
            evaluate(plan, invalid, evidence_root=tmp_path)


def test_plan_is_frozen_and_requires_replicates(tmp_path):
    plan = plan_for(tmp_path)
    record = copy.deepcopy(plan["cases"][0])
    for extra in (
        {"readers": ["only"]},
        {"readers": ["a", "A"]},
        {"rounds": 1},
        {"rounds": True},
        {"cases": []},
        {"cases": [record, record | {"case_id": "next"}]},
        {"deadline_ns": False},
        {"stimulus_definition": ""},
    ):
        with pytest.raises(ValueError):
            validate_plan(plan | extra)
    blank = evaluate(plan, [], evidence_root=None)
    assert blank["missing_reads"] == 4 and blank["status"] == "INCOMPLETE"


def test_verified_static_pixels_do_not_establish_event_onset(tmp_path):
    plan = plan_for(tmp_path)
    doc = source_doc()
    doc["frames"][2]["gray8_b64"] = doc["frames"][1]["gray8_b64"]
    plan["cases"] = [write(tmp_path, doc)]
    result = evaluate(
        plan, [sheet(plan, tmp_path, "A", 1, (1, 2))], evidence_root=tmp_path
    )
    assert result["scored_reads"] == 0
    assert (
        result["cases"][0]["reads"][0]["reason"]
        == "no_visible_change_from_preceding_frame"
    )


def test_replay_imported_video_and_reject_overlapping_source_frames(tmp_path):
    import shutil
    import subprocess

    from simtrail.quality_video import import_video

    if not shutil.which("ffmpeg"):
        pytest.skip("Video replay requires the optional local FFmpeg tools.")
    video = tmp_path / "test.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=40x32:rate=25",
            "-frames:v",
            "7",
            "-c:v",
            "ffv1",
            str(video),
        ],
        check=True,
        timeout=15,
    )
    plan = plan_for(tmp_path)
    identity = {
        k: plan[k]
        for k in (
            "source",
            "unit_id",
            "firmware",
            "hardware_revision",
            "fixture_id",
            "fixture_revision",
        )
    }
    plan["cases"] = []
    for cid, start, end in [("first", 0, 4), ("second", 2, 6)]:
        directory = tmp_path / cid
        import_video(
            video,
            {
                **identity,
                "schema": "simtrail.video-acquisition/1",
                "case_id": cid,
                "clock_id": "stream",
            },
            directory,
            start_frame=start,
            end_frame=end,
        )
        path = directory / "sequence.json"
        plan["cases"].append(
            {
                "case_id": cid,
                "source_ref": f"{cid}/sequence.json",
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
        if len(plan["cases"]) == 1:
            packet = reader_packet(plan, "A", 1, evidence_root=tmp_path)
            assert [x["elapsed_ns"] for x in packet["cases"][0]["frames"]] == [
                0,
                40_000_000,
                80_000_000,
                120_000_000,
            ]
    details = verify_sources(plan, evidence_root=tmp_path)
    assert {v["status"] for v in details.values()} == {"UNVERIFIED"}
    assert all("Overlapping" in v["reason"] for v in details.values())
