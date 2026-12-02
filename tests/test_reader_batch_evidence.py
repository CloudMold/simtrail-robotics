"""The 'hardware' flag in these fictional fixtures exercises the evidence contract only."""

import base64
import hashlib
import json
import shutil
import subprocess

import pytest

from simtrail import quality_readers, quality_video
from simtrail.inspection import _digest
from simtrail.reader_batch_evidence import build_batch, replay_batch


def write_json(root, ref, data):
    dest = root / ref
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    dest.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def setup_batch(
    root,
    *,
    missing_trial=False,
    source="synthetic",
    video=False,
    run_id="batch-A",
    frame_period_ns=40_000_000,
    pixel_offset=0,
):
    ident = {
        "source": source,
        "unit_id": "demo",
        "firmware": "v1",
        "hardware_revision": "r1",
        "fixture_id": "jig",
        "fixture_revision": "r1",
    }
    protocol = {
        **ident,
        "readers": ["r1", "r2"],
        "rounds": 2,
        "stimulus_definition": "visible cue",
        "response_definition": "visible response",
        "deadline_ns": 200_000_000,
    }
    calibration = None
    if source == "hardware":
        (root / "certificate.txt").write_text("Fictional test evidence.")
        cert = {
            "ref": "certificate.txt",
            "sha256": hashlib.sha256(
                (root / "certificate.txt").read_bytes()
            ).hexdigest(),
        }
        cal = {
            "schema": "simtrail.reader-calibration/1",
            **ident,
            "calibration_id": "fictional",
            "error_bound_ns": 5,
            "basis": "Example only",
            "clock_id": "recorder" if video else "demo-clock",
            "certificate": cert,
        }
        calibration = {
            "calibration_id": "fictional",
            "ref": "cal.json",
            "sha256": write_json(root, "cal.json", cal),
        }
    reg = {
        "schema": "simtrail.reader-batch-registration/1",
        **protocol,
        "run_id": run_id,
        "trial_ids": ["one", "two"] if missing_trial else ["one"],
        "statistic": "p95",
        "error_bound_ns": 5,
        "calibration": calibration,
    }
    reg_hash = write_json(root, "registered/batch.json", reg)
    binding = {"run_id": run_id, "registration_sha256": reg_hash}
    if video:
        if not shutil.which("ffmpeg"):
            pytest.skip("optional FFmpeg executable unavailable")
        original = root / "test.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=24x24:rate=25",
                "-frames:v",
                "5",
                "-c:v",
                "mpeg4",
                str(original),
            ],
            check=True,
            timeout=15,
        )
        metadata = {
            "schema": "simtrail.video-acquisition/1",
            **ident,
            "clock_id": "recorder",
            "case_id": "one",
            "batch_binding": binding,
        }
        quality_video.import_video(original, metadata, root / "acq")
        ref = "acq/sequence.json"
        assert json.loads((root / ref).read_bytes())["batch_binding"] == binding
        assert (
            json.loads((root / "acq/index.json").read_bytes())["identity"][
                "batch_binding"
            ]
            == binding
        )
        sequence_hash = hashlib.sha256((root / ref).read_bytes()).hexdigest()
    else:
        seq = {
            "schema": "simtrail.frame-sequence/1",
            **ident,
            "batch_binding": binding,
            "case_id": "one",
            "clock_id": "demo-clock",
            "width": 1,
            "height": 1,
            "frames": [
                {
                    "timestamp_ns": n * frame_period_ns,
                    "gray8_b64": base64.b64encode(bytes([pixel_offset + n])).decode(),
                }
                for n in range(5)
            ],
        }
        ref = "acq/sequence.json"
        sequence_hash = write_json(root, ref, seq)
    plan = {
        "schema": "simtrail.reader-plan/1",
        **protocol,
        "study_id": run_id,
        "cases": [{"case_id": "one", "source_ref": ref, "sha256": sequence_hash}],
    }
    write_json(root, "reader/plan.json", plan)
    refs = []
    for reader in protocol["readers"]:
        for round_id in range(1, 3):
            sheet = {
                "schema": "simtrail.reader-sheet/1",
                "plan_sha256": _digest(plan),
                "reader_id": reader,
                "round_number": round_id,
                "session_id": f"{run_id}-{reader}-{round_id}",
                "annotations": [
                    {
                        "case_token": quality_readers.case_token(
                            plan, reader, round_id, "one"
                        ),
                        "stimulus_frame": 1,
                        "response_frame": 3,
                    }
                ],
            }
            relative = f"sheets/{reader}-{round_id}.json"
            write_json(root, relative, sheet)
            refs.append(relative)
    return reg_hash, refs


def build(root, reg_hash, sheets, **overrides):
    options = {
        "run_id": "batch-A",
        "evidence_root": root,
        "expected_registration_sha256": reg_hash,
    }
    return build_batch(
        "registered/batch.json", "reader/plan.json", sheets, **(options | overrides)
    )


def freeze(root, index):
    sha = write_json(root, "archives/index.json", index)
    return {
        "index_ref": "archives/index.json",
        "expected_index_sha256": sha,
        "evidence_root": root,
    }


def test_immutable_index_replays_originals_and_independent_pins(tmp_path):
    pin, sheets = setup_batch(tmp_path)
    index, report = build(tmp_path, pin, sheets)
    assert report["status"] == "PASS" and report["physical"]["status"] == "INCONCLUSIVE"
    assert index["registration"] == {"ref": "registered/batch.json", "sha256": pin}
    assert len(index["sheets"]) == 4 and report["registration_sha256"] == pin
    args = freeze(tmp_path, index)
    assert replay_batch(**args, expected_registration_sha256=pin) == report
    with pytest.raises(ValueError, match="externally frozen"):
        replay_batch(**args, expected_registration_sha256="a" * 64)
    with pytest.raises(ValueError, match="digest mismatch"):
        replay_batch(**(args | {"expected_index_sha256": "a" * 64}))
    first = tmp_path / sheets[0]
    first.write_bytes(first.read_bytes() + b" ")
    with pytest.raises(ValueError, match="digest mismatch"):
        replay_batch(**args)
    first.unlink()
    with pytest.raises(ValueError, match="Cannot verify"):
        replay_batch(**args)


def test_missing_registered_acquisition_and_unregistered_extra(tmp_path):
    pin, sheets = setup_batch(tmp_path, missing_trial=True)
    index, report = build(tmp_path, pin, sheets)
    assert report["status"] == "INCONCLUSIVE" and report["expected_trials"] == 2
    assert report["trials"][1]["reason"] == "missing_trial"
    assert replay_batch(**freeze(tmp_path, index)) == report
    plan = json.loads((tmp_path / "reader/plan.json").read_bytes())
    plan["cases"][0]["case_id"] = "unregistered"
    write_json(tmp_path, "reader/plan.json", plan)
    with pytest.raises(ValueError, match="Unregistered"):
        build(tmp_path, pin, sheets)


def test_supplied_frame_and_calibration_still_required_on_replay(tmp_path):
    pin, sheets = setup_batch(tmp_path, source="hardware")
    index, report = build(tmp_path, pin, sheets)
    args = freeze(tmp_path, index)
    assert report["physical"]["status"] == "PASS"
    (tmp_path / "certificate.txt").unlink()
    replay = replay_batch(**args)
    assert (
        replay["physical"]["status"] == "INCONCLUSIVE"
        and replay["calibration"]["status"] == "UNVERIFIED"
    )
    (tmp_path / "acq/sequence.json").write_text("{}")
    replay = replay_batch(**args)
    assert (
        replay["eligible_trials"] == 0
        and replay["trials"][0]["reason"] == "unverified_source"
    )


@pytest.mark.parametrize(
    "change",
    ["wrong_run", "wrong_pin", "duplicate", "escape", "foreign", "extra_index_field"],
)
def test_batch_cannot_change_run_or_open_paths_outside_root(tmp_path, change):
    root = tmp_path / "bundle"
    root.mkdir()
    pin, sheets = setup_batch(root)
    if change == "wrong_run":
        with pytest.raises(ValueError, match="run"):
            build(root, pin, sheets, run_id="batch-B")
    elif change == "wrong_pin":
        with pytest.raises(ValueError, match="digest mismatch"):
            build(root, "a" * 64, sheets)
    elif change == "duplicate":
        with pytest.raises(ValueError, match="Reused"):
            build(root, pin, [sheets[0], sheets[0]])
    elif change == "escape":
        with pytest.raises(ValueError, match="relative"):
            build(root, pin, ["../other-sheet"])
    elif change == "foreign":
        first = root / sheets[0]
        destination = tmp_path / "other-sheet"
        first.rename(destination)
        first.symlink_to(destination)
        with pytest.raises(ValueError, match="Cannot verify"):
            build(root, pin, sheets)
    else:
        index, _ = build(root, pin, sheets)
        index["status"] = "PASS"
        with pytest.raises(ValueError, match="unknown fields"):
            replay_batch(**freeze(root, index))


def test_video_replay_is_linked_to_registration_and_original(tmp_path):
    pin, sheets = setup_batch(tmp_path, video=True)
    index, report = build(tmp_path, pin, sheets)
    assert report["frame"]["status"] == "PASS"
    args = freeze(tmp_path, index)
    assert replay_batch(**args) == report
    (tmp_path / "acq/source.video").unlink()
    assert replay_batch(**args)["frame"]["status"] == "INCONCLUSIVE"
