"""Derive a replayable, offline frame sequence from one local video."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import zlib
from contextlib import ExitStack, contextmanager
from fractions import Fraction
from pathlib import Path

SOURCE_LIMIT = 128 * 1024 * 1024
PIXEL_BYTES_LIMIT = 20 * 1024 * 1024
FRAME_LIMIT = 1200
IDENTITY = {
    "source",
    "unit_id",
    "hardware_revision",
    "firmware",
    "fixture_id",
    "fixture_revision",
    "case_id",
    "clock_id",
}
INDEX = "simtrail.video-frames/1"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _encode(obj):
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def _metadata(data):
    if (
        not isinstance(data, dict)
        or set(data)
        not in ({"schema", *IDENTITY}, {"schema", *IDENTITY, "batch_binding"})
        or data["schema"] != "simtrail.video-acquisition/1"
    ):
        raise ValueError(
            "Expected simtrail.video-acquisition/1 with exactly the acquisition identity fields."
        )
    identity = {key: data[key] for key in sorted(IDENTITY)}
    if identity["source"] not in ("hardware", "synthetic") or any(
        not isinstance(v, str)
        or not v
        or len(v) > 256
        or not v.isprintable()
        or v != v.strip()
        for v in identity.values()
    ):
        raise ValueError("Invalid acquisition identity.")
    if "batch_binding" in data:
        binding = data["batch_binding"]
        if (
            not isinstance(binding, dict)
            or set(binding) != {"run_id", "registration_sha256"}
            or not isinstance(binding["run_id"], str)
            or not 1 <= len(binding["run_id"]) <= 96
            or not binding["run_id"].isprintable()
            or binding["run_id"] != binding["run_id"].strip()
            or not isinstance(binding["registration_sha256"], str)
            or not re.fullmatch("[a-f0-9]{64}", binding["registration_sha256"])
        ):
            raise ValueError(
                "Video batch binding requires its run ID and frozen registration SHA-256."
            )
        identity["batch_binding"] = {
            "run_id": binding["run_id"],
            "registration_sha256": binding["registration_sha256"],
        }
    return identity


def _selection(start, end, side):
    if (
        type(start) is not int
        or not 0 <= start <= 1_000_000
        or end is not None
        and (type(end) is not int or not 3 <= end - start <= FRAME_LIMIT)
        or type(side) is not int
        or not 1 <= side <= 1024
    ):
        raise ValueError(
            "Invalid crop or dimensions: choose 3–1200 consecutive frames and a max-side of 1–1024."
        )


def _png(width, height, raw):
    def chunk(name, payload):
        return (
            struct.pack(">I", len(payload))
            + name
            + payload
            + struct.pack(">I", zlib.crc32(name + payload))
        )

    rows = b"".join(b"\0" + raw[i : i + width] for i in range(0, len(raw), width))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def _copy_source(stream, path):
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= SOURCE_LIMIT:
        raise ValueError("Choose a nonempty regular video file of at most 128 MiB.")
    digest = hashlib.sha256()
    count = 0
    with path.open("xb") as out:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            count += len(block)
            if count > SOURCE_LIMIT:
                raise ValueError("Source exceeds the local video size limit.")
            digest.update(block)
            out.write(block)
    after = os.fstat(stream.fileno())
    if count != info.st_size or (after.st_mtime_ns, after.st_ctime_ns) != (
        info.st_mtime_ns,
        info.st_ctime_ns,
    ):
        raise ValueError("Video changed while it was being copied.")
    return digest.hexdigest()


def _decode(directory, start, end, side):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ValueError(
            "Install FFmpeg with the demux encoder time base and framehash muxer to import or replay videos."
        )
    trim = f"trim=start_frame={start}" + (
        f":end_frame={end}" if end is not None else ""
    )
    scale = f"scale='min(iw,{side})':'min(ih,{side})':force_original_aspect_ratio=decrease:flags=bilinear"
    command = [
        exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-n",
        "-xerror",
        "-copyts",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "mov,matroska",
        "-max_pixels",
        "8388608",
        "-threads",
        "1",
        "-i",
        "source.video",
        "-map",
        "0:V:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        f"{trim},{scale},format=gray",
        "-fps_mode",
        "passthrough",
        "-enc_time_base",
        "-1",
        "-threads:v",
        "1",
        "-frames:v",
        str(FRAME_LIMIT + 1),
        "-avoid_negative_ts",
        "disabled",
        "-c:v",
        "rawvideo",
        "-f",
        "tee",
        "[f=rawvideo]pipe:1|[f=framehash:hash=sha256]timeline.txt",
    ]
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(
            command,
            cwd=directory,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=errors,
        ) as proc,
    ):
        timer = threading.Timer(90, proc.kill)
        timer.start()
        try:
            raw = proc.stdout.read(PIXEL_BYTES_LIMIT + 1)
            if len(raw) > PIXEL_BYTES_LIMIT:
                raise ValueError(
                    "Decoded frames exceed 20 MiB. Select a shorter crop or smaller --max-side."
                )
            if proc.wait():
                errors.seek(0)
                detail = errors.read(800).decode(errors="replace").strip()
                raise ValueError(
                    f"FFmpeg decode failed or exceeded 90 seconds. {detail}"
                )
        finally:
            proc.kill()
            timer.cancel()
    clock = (directory / "timeline.txt").read_text()
    match = re.search(r"^#tb 0: (\d+)/(\d+)$", clock, re.MULTILINE)
    size = re.search(r"^#dimensions 0: (\d+)x(\d+)$", clock, re.MULTILINE)
    if not match or not size:
        raise ValueError("Framehash did not declare one video clock and dimensions.")
    numerator, denominator = map(int, match.groups())
    width, height = map(int, size.groups())
    if (
        not numerator
        or not denominator
        or not 0 < width <= side
        or not 0 < height <= side
    ):
        raise ValueError("Invalid decoded dimensions or presentation time base.")
    rows = [line for line in clock.splitlines() if line and not line.startswith("#")]
    if (
        not 3 <= len(rows) <= FRAME_LIMIT
        or end is not None
        and len(rows) != end - start
    ):
        raise ValueError(
            "Clip must contain the whole requested crop and 3–1200 frames."
        )
    if len(raw) != len(rows) * width * height:
        raise ValueError(
            "Frame count differs between pixels and presentation timeline."
        )
    frames = []
    for i, line in enumerate(rows):
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 6 or fields[0] != "0" or int(fields[4]) != width * height:
            raise ValueError("Invalid framehash row.")
        pixels = raw[i * width * height : (i + 1) * width * height]
        pts = int(fields[2])
        if _sha(pixels) != fields[5] or frames and pts <= frames[-1][0]:
            raise ValueError(
                "Pixels and presentation timestamps do not form an ordered sequence."
            )
        frames.append((pts, pixels))
    return width, height, numerator, denominator, frames


def _derive(folder, identity, source_hash, start, end, side):
    width, height, num, den, frames = _decode(folder, start, end, side)
    (folder / "frames").mkdir()
    index_rows = []
    sequence_rows = []
    origin = frames[0][0]
    for offset, (pts, pixels) in enumerate(frames):
        timestamp = round(Fraction((pts - origin) * num * 10**9, den))
        if sequence_rows and timestamp <= sequence_rows[-1]["timestamp_ns"]:
            raise ValueError(
                "Distinct presentation timestamps cannot be represented in nanoseconds."
            )
        ref = f"frames/{start + offset:08d}.png"
        png = _png(width, height, pixels)
        (folder / ref).write_bytes(png)
        index_rows.append(
            {
                "index": start + offset,
                "pts": pts,
                "ref": ref,
                "sha256": _sha(png),
                "gray8_sha256": _sha(pixels),
            }
        )
        sequence_rows.append(
            {
                "timestamp_ns": timestamp,
                "gray8_b64": base64.b64encode(pixels).decode("ascii"),
            }
        )
    index = {
        "schema": INDEX,
        "identity": identity,
        "source": {"ref": "source.video", "sha256": source_hash},
        "stream": "0:V:0",
        "time_base": {"num": num, "den": den},
        "origin_pts": origin,
        "max_side": side,
        "crop": {
            "start_frame": start,
            "end_frame_exclusive": end,
            "actual_end_exclusive": start + len(frames),
        },
        "width": width,
        "height": height,
        "frames": index_rows,
    }
    index_bytes = _encode(index)
    (folder / "index.json").write_bytes(index_bytes)
    sequence = {
        "schema": "simtrail.frame-sequence/1",
        **identity,
        "width": width,
        "height": height,
        "frames": sequence_rows,
        "video_provenance": {"index_ref": "index.json", "sha256": _sha(index_bytes)},
    }
    (folder / "sequence.json").write_bytes(_encode(sequence))
    (folder / "timeline.txt").unlink()
    return index


def import_video(source, metadata, out, *, start_frame=0, end_frame=None, max_side=256):
    identity = _metadata(metadata)
    _selection(start_frame, end_frame, max_side)
    source, out = Path(source), Path(out)
    if not source.is_file() or out.exists() or out.is_symlink():
        raise ValueError("Choose a regular input file and a new bundle path.")
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        staged = Path(temp) / "bundle"
        staged.mkdir(mode=0o700)
        fd = os.open(
            source,
            os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0),
        )
        with os.fdopen(fd, "rb") as stream:
            sha = _copy_source(stream, staged / "source.video")
        index = _derive(staged, identity, sha, start_frame, end_frame, max_side)
        if os.name == "nt":
            # On Windows rename refuses any preexisting directory.
            staged.rename(out)
        else:
            # Reserve an unused name, then atomically publish the complete bundle.
            out.mkdir(mode=0o700)
            try:
                os.replace(staged, out)
            except OSError:
                out.rmdir()
                raise
    return index


@contextmanager
def _open_member(folder, name):
    # The allowed paths all originate from our replay, not from field values in uploaded JSON.
    with ExitStack() as stack:
        parts = Path(name).parts
        if (
            os.open in os.supports_dir_fd
            and hasattr(os, "O_NOFOLLOW")
            and hasattr(os, "O_DIRECTORY")
        ):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
            fd = os.open(folder, flags)
            stack.callback(os.close, fd)
            for component in parts[:-1]:
                fd = os.open(component, flags, dir_fd=fd)
                stack.callback(os.close, fd)
            path_fd = os.open(
                parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
            )
            stream = stack.enter_context(os.fdopen(path_fd, "rb"))
        else:
            current = folder
            for component in parts:
                current = current / component
                if current.is_symlink():
                    raise ValueError("Linked bundle members are unsupported.")
            if (
                not current.resolve(strict=True).is_relative_to(
                    folder.resolve(strict=True)
                )
                or not current.is_file()
            ):
                raise ValueError(
                    "Bundle member is not a regular file below the bundle."
                )
            stream = stack.enter_context(current.open("rb"))
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Expected a regular bundle member.")
        yield stream


def verify_bundle(bundle_dir, *, expected_index_sha256=None):
    """Independently decode the retained source and compare exact index, sequence and PNGs."""
    folder = Path(bundle_dir)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Choose a local bundle directory.")
    with _open_member(folder, "index.json") as source:
        raw_index = source.read(2_000_001)
    if len(raw_index) > 2_000_000:
        raise ValueError("Video index exceeds 2 MB.")
    index_hash = _sha(raw_index)
    if expected_index_sha256 is not None and index_hash != expected_index_sha256:
        raise ValueError("Video index differs from the separately frozen SHA-256.")
    obj = json.loads(raw_index)
    if (
        not isinstance(obj, dict)
        or obj.get("schema") != INDEX
        or not isinstance(obj.get("identity"), dict)
        or not isinstance(obj.get("crop"), dict)
    ):
        raise ValueError("Unsupported video index.")
    identity = _metadata({**obj["identity"], "schema": "simtrail.video-acquisition/1"})
    start, end, side = (
        obj["crop"].get("start_frame"),
        obj["crop"].get("end_frame_exclusive"),
        obj.get("max_side"),
    )
    _selection(start, end, side)
    with tempfile.TemporaryDirectory() as temp:
        staged = Path(temp)
        with _open_member(folder, "source.video") as stream:
            sha = _copy_source(stream, staged / "source.video")
        if obj.get("source") != {"ref": "source.video", "sha256": sha}:
            raise ValueError("Retained source video differs from the import.")
        expected = _derive(staged, identity, sha, start, end, side)
        if raw_index != (staged / "index.json").read_bytes():
            raise ValueError("Video index differs from the source replay.")
        for name in ["sequence.json", *(row["ref"] for row in expected["frames"])]:
            replayed = (staged / name).read_bytes()
            with _open_member(folder, name) as stream:
                if stream.read(len(replayed) + 1) != replayed:
                    raise ValueError(f"Replay differs from {name}.")
            if name == "sequence.json":
                sequence_hash = _sha(replayed)
    return {
        "sequence_sha256": sequence_hash,
        "index_sha256": index_hash,
        "source_sha256": sha,
        "frames": len(expected["frames"]),
    }


def configure(parser):
    commands = parser.add_subparsers(dest="video_action", required=True)
    cmd = commands.add_parser(
        "import", help="Extract one local video for blinded review."
    )
    cmd.add_argument("video", type=Path)
    cmd.add_argument("--metadata", type=Path, required=True)
    cmd.add_argument("--out", type=Path, required=True)
    cmd.add_argument("--start-frame", type=int, default=0)
    cmd.add_argument("--end-frame", type=int)
    cmd.add_argument("--max-side", type=int, default=256)
    check = commands.add_parser(
        "verify", help="Re-decode the retained full video and verify the bundle."
    )
    check.add_argument("bundle", type=Path)
    check.add_argument(
        "--expect-index-sha256",
        help="Require the index digest recorded at acquisition.",
    )


def execute(args):
    try:
        if args.video_action == "import":
            from .intake import parse_input

            with args.metadata.open("rb") as stream:
                meta = stream.read(16385)
            if len(meta) > 16384:
                raise ValueError("Acquisition metadata exceeds 16 KiB.")
            obj = import_video(
                args.video,
                parse_input(meta),
                args.out,
                start_frame=args.start_frame,
                end_frame=args.end_frame,
                max_side=args.max_side,
            )
            with _open_member(args.out, "sequence.json") as sequence:
                sequence_hash = hashlib.file_digest(sequence, "sha256").hexdigest()
            result = {
                "frames": len(obj["frames"]),
                "sequence_sha256": sequence_hash,
                "source_sha256": obj["source"]["sha256"],
                "index_sha256": _sha(_encode(obj)),
                "sequence": "sequence.json",
            }
        else:
            result = verify_bundle(
                args.bundle, expected_index_sha256=args.expect_index_sha256
            )
        print(json.dumps(result))
        return 0
    except (ValueError, OSError, RuntimeError, RecursionError, TypeError) as exc:
        print(f"video: {exc}", file=sys.stderr)
        return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    configure(parser)
    return execute(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
