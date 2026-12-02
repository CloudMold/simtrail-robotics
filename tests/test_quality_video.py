import base64
import hashlib
import json
import shutil
import subprocess

import pytest

from simtrail import quality_video as video


def identity():
    return {
        "schema": "simtrail.video-acquisition/1",
        "source": "synthetic",
        "unit_id": "fixture-example",
        "hardware_revision": "rev-A",
        "firmware": "test",
        "fixture_id": "bench",
        "fixture_revision": "a",
        "case_id": "sample-1",
        "clock_id": "video-stream",
    }


@pytest.fixture
def vfr(tmp_path):
    exe = shutil.which("ffmpeg")
    if not exe:
        pytest.skip("requires the optional offline FFmpeg executable")
    source = tmp_path / "nonuniform.mkv"
    subprocess.run(
        [
            exe,
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=32x24:rate=25",
            "-vf",
            r"setpts=(N+gte(N\,1)+3*gte(N\,2))/(25*TB)",
            "-frames:v",
            "4",
            "-fps_mode",
            "passthrough",
            "-c:v",
            "ffv1",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    return source


def test_vfr_and_exact_crop_replay(tmp_path, vfr):
    target = tmp_path / "bundle"
    index = video.import_video(vfr, identity(), target, start_frame=1, end_frame=4)
    assert index["time_base"] == {"num": 1, "den": 1000}
    assert [r["pts"] for r in index["frames"]] == [80, 240, 280]
    assert index["origin_pts"] == 80
    assert [r["index"] for r in index["frames"]] == [1, 2, 3]
    assert index["crop"] == {
        "start_frame": 1,
        "end_frame_exclusive": 4,
        "actual_end_exclusive": 4,
    }
    source_hash = hashlib.sha256(vfr.read_bytes()).hexdigest()
    assert source_hash == index["source"]["sha256"]
    sequence_path = target / "sequence.json"
    sequence = json.loads(sequence_path.read_bytes())
    assert sequence["firmware"] == "test"
    assert [r["timestamp_ns"] for r in sequence["frames"]] == [
        0,
        160_000_000,
        200_000_000,
    ]
    assert (
        sequence["video_provenance"]["sha256"]
        == hashlib.sha256((target / "index.json").read_bytes()).hexdigest()
    )
    for row, frame in zip(index["frames"], sequence["frames"]):
        png = target / row["ref"]
        assert hashlib.sha256(png.read_bytes()).hexdigest() == row["sha256"]
        decoded = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(png),
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "pipe:1",
            ],
            capture_output=True,
            check=True,
            timeout=10,
        ).stdout
        assert decoded == base64.b64decode(frame["gray8_b64"])
    result = video.verify_bundle(target)
    assert result["source_sha256"] == source_hash and result["frames"] == 3
    assert (
        result["sequence_sha256"]
        == hashlib.sha256(sequence_path.read_bytes()).hexdigest()
    )
    assert result["index_sha256"] == sequence["video_provenance"]["sha256"]


@pytest.mark.parametrize(
    "alter", ["source", "image", "sequence", "timeline", "crop", "link", "frame_link"]
)
def test_replay_rejects_tampering(tmp_path, vfr, alter):
    target = tmp_path / "bundle"
    index = video.import_video(vfr, identity(), target)
    png = target / index["frames"][0]["ref"]
    index_path = target / "index.json"
    if alter == "source":
        (target / "source.video").write_bytes(vfr.read_bytes() + b"changed")
    elif alter == "image":
        png.write_bytes((target / index["frames"][1]["ref"]).read_bytes())
    elif alter == "sequence":
        field = target / "sequence.json"
        obj = json.loads(field.read_bytes())
        obj["frames"][1]["timestamp_ns"] += 1
        field.write_text(json.dumps(obj))
    elif alter == "timeline":
        index["frames"][1]["pts"] -= 2
        index_path.write_text(json.dumps(index))
    elif alter == "crop":
        index["crop"]["start_frame"] = 1
        index_path.write_text(json.dumps(index))
    elif alter == "link":
        (target / "source.video").unlink()
        (target / "source.video").symlink_to(vfr)
    else:
        dest = tmp_path / "elsewhere"
        (target / "frames").rename(dest)
        (target / "frames").symlink_to(dest, target_is_directory=True)
    with pytest.raises((ValueError, OSError)):
        video.verify_bundle(target)


def test_cli_rejects_existing_dest_and_partial_requested_crop(tmp_path, vfr, capsys):
    metadata = tmp_path / "metadata.json"
    metadata.write_text(json.dumps(identity()))
    bundle = tmp_path / "bundle"
    cmd = ["import", str(vfr), "--metadata", str(metadata), "--out", str(bundle)]
    assert video.main([*cmd, "--end-frame", "7"]) == 2
    assert not bundle.exists()
    assert video.main(cmd) == 0
    assert video.main(cmd) == 2
    assert video.main(["verify", str(bundle)]) == 0
    assert video.main([*cmd[:-1], str(vfr)]) == 2


def test_frame_and_source_guards(tmp_path, vfr, monkeypatch):
    monkeypatch.setattr(video, "PIXEL_BYTES_LIMIT", 100)
    target = tmp_path / "bundle"
    with pytest.raises(ValueError, match="Decoded frames"):
        video.import_video(vfr, identity(), target)
    assert not target.exists()
    monkeypatch.setattr(video, "SOURCE_LIMIT", 8)
    with pytest.raises(ValueError, match="regular video"):
        video.import_video(vfr, identity(), target)
    assert not target.exists()


def test_acquisition_identity_and_selection_required(tmp_path):
    meta = identity()
    del meta["firmware"]
    with pytest.raises(ValueError, match="identity"):
        video.import_video(tmp_path / "absent", meta, tmp_path / "dest")
    for start, end, side in [
        (-1, None, 256),
        (0, 2, 256),
        (0, 2000, 256),
        (True, None, 256),
        (0, None, 0),
    ]:
        with pytest.raises(ValueError, match="crop"):
            video.import_video(
                tmp_path / "absent",
                identity(),
                tmp_path / "dest",
                start_frame=start,
                end_frame=end,
                max_side=side,
            )


def test_external_pin_detects_relabelled_but_internally_consistent_bundle(
    tmp_path, vfr
):
    target = tmp_path / "first"
    video.import_video(vfr, identity(), target)
    frozen_index = hashlib.sha256((target / "index.json").read_bytes()).hexdigest()
    different = tmp_path / "second"
    video.import_video(vfr, {**identity(), "unit_id": "different-device"}, different)
    assert video.verify_bundle(different)["frames"] == 4
    with pytest.raises(ValueError, match="separately frozen"):
        video.verify_bundle(different, expected_index_sha256=frozen_index)
    assert (
        video.verify_bundle(target, expected_index_sha256=frozen_index)["frames"] == 4
    )


def test_mp4_with_b_frames_preserves_display_order(tmp_path, vfr):
    source = tmp_path / "reordered.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(vfr),
            "-fps_mode",
            "passthrough",
            "-c:v",
            "mpeg4",
            "-bf",
            "2",
            str(source),
        ],
        check=True,
        timeout=10,
    )
    target = tmp_path / "review"
    index = video.import_video(source, identity(), target, max_side=16)
    scale = index["time_base"]
    assert [r["pts"] * scale["num"] * 1000 / scale["den"] for r in index["frames"]] == [
        0,
        80,
        240,
        280,
    ]
    assert max(index["width"], index["height"]) == 16
    assert video.verify_bundle(target)["frames"] == 4
