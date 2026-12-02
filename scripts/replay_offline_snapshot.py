"""Check a transferred snapshot ZIP and re-evaluate it in a newly extracted directory.

Run with Python 3.11+. The selected Python environment must have SimTrail installed.
The snapshot and transfer digests must be supplied by the review owner independently.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from unicodedata import normalize
from zipfile import BadZipFile, ZipFile


def _pin(text):
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        raise argparse.ArgumentTypeError(
            "Supply an independently retained lowercase SHA-256."
        )
    return text


def _members(archive):
    seen = set()
    nodes = {}
    for item in archive.infolist():
        name = item.filename.removesuffix("/")
        bits = name.split("/")
        if (
            not name
            or not name.isprintable()
            or "\\" in name
            or ":" in name
            or any(bit in ("", ".", "..") for bit in bits)
        ):
            raise ValueError(f"Invalid portable archive path: {item.filename!r}")
        kind = stat.S_IFMT(item.external_attr >> 16)
        if kind not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG):
            raise ValueError(f"Expected regular files and directories: {name}")
        # Reject aliases on case-insensitive and Unicode-normalising target filesystems.
        for length in range(1, len(bits) + 1):
            prefix = "/".join(bits[:length])
            key = normalize("NFC", prefix).casefold()
            node = (prefix, length < len(bits) or item.is_dir())
            if nodes.setdefault(key, node) != node:
                raise ValueError(f"Ambiguous archive path or type: {prefix}")
        if key in seen:
            raise ValueError(f"Duplicate archive entry: {name}")
        seen.add(key)
        yield item, bits


def _locations(folder):
    config = json.loads((folder / "stations.json").read_bytes())
    if not isinstance(config, dict) or any(not name.strip() for name in config):
        raise ValueError("Provide a station location map.")
    for entry in config.values():
        if not isinstance(entry, dict) or not {
            "ledger",
            "evidence_root",
        } <= entry.keys() <= {"ledger", "evidence_root", "registry"}:
            raise ValueError("Unexpected station configuration.")
        for key, value in entry.items():
            if key == "registry" and value is None:
                continue
            if (
                not isinstance(value, str)
                or not value.strip()
                or value.startswith("~")
                or "\\" in value
                or ":" in value
                or Path(value).is_absolute()
            ):
                raise ValueError("Station locations must be portable, relative paths.")
            if not (folder / value).resolve().is_relative_to(folder):
                raise ValueError(
                    "A station location leaves the extracted evidence directory."
                )


def restore(
    archive_path, destination, *, bundle_pin, receipt_pin, python, language="zh"
):
    executable = shutil.which(str(python))
    if not executable:
        raise ValueError("The selected Python interpreter was not found.")
    executable = os.path.abspath(executable)
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose an unused destination; earlier reviews are retained.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp).resolve() / "review"
        folder.mkdir(mode=0o700)
        with Path(archive_path).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != bundle_pin:
                raise ValueError(
                    "Transferred ZIP differs from its independent SHA-256."
                )
            source.seek(0)
            with ZipFile(source) as archive:
                for item, bits in _members(archive):
                    p = folder.joinpath(*bits)
                    if item.is_dir():
                        p.mkdir(parents=True, exist_ok=True)
                        continue
                    p.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as stream, p.open("xb") as target:
                        shutil.copyfileobj(stream, target)
            source.seek(0)
            if hashlib.file_digest(source, "sha256").hexdigest() != bundle_pin:
                raise ValueError("The ZIP changed during extraction.")
        _locations(folder)
        if any((folder / name).exists() for name in ("recheck.json", "current.html")):
            raise ValueError(
                "The ZIP contains a reserved receiver output (recheck.json or current.html)."
            )
        run = subprocess.run(
            [
                executable,
                "-I",
                "-m",
                "simtrail",
                "dossier",
                "recheck",
                "snapshot",
                "--expect-receipt-sha256",
                receipt_pin,
                "--stations",
                "stations.json",
                "--out",
                "recheck.json",
            ],
            cwd=folder,
            check=False,
        )
        if run.returncode not in (0, 1) or not (folder / "recheck.json").is_file():
            raise ValueError(
                f"Installed verifier could not replay the snapshot (exit {run.returncode})."
            )
        result = json.loads((folder / "recheck.json").read_bytes())
        expected = "UNCHANGED" if run.returncode == 0 else "CHANGED"
        if (
            result.get("snapshot_integrity") != "VERIFIED"
            or result.get("review_comparison") != expected
        ):
            raise ValueError("Unexpected response from the installed verifier.")
        # Render the very report we just computed; do not rerun against a different station state.
        rendered = subprocess.run(
            [
                executable,
                "-I",
                "-c",
                """import json, sys
from pathlib import Path
from simtrail.dossier_report import render
report = json.loads(Path("recheck.json").read_bytes())["current_report"]
Path("current.html").write_text(render(report, language=sys.argv[1]), encoding="utf-8")
""",
                language,
            ],
            cwd=folder,
            check=False,
        )
        if rendered.returncode or not (folder / "current.html").is_file():
            raise ValueError("The current review could not be rendered.")
        if os.name == "nt":
            folder.rename(destination)
        else:
            destination.mkdir(mode=0o700)
            try:
                os.replace(folder, destination)
            except OSError:
                destination.rmdir()
                raise
    return {
        k: result[k]
        for k in (
            "snapshot_integrity",
            "review_comparison",
            "status_at_review",
            "current_status",
            "changed_requirements",
        )
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    parser.add_argument("--expect-zip-sha256", type=_pin, required=True)
    parser.add_argument("--expect-receipt-sha256", type=_pin, required=True)
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python interpreter containing the verified SimTrail installation.",
    )
    args = parser.parse_args(argv)
    try:
        summary = restore(
            args.archive,
            args.out,
            bundle_pin=args.expect_zip_sha256,
            receipt_pin=args.expect_receipt_sha256,
            python=args.python,
            language=args.language,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return int(summary["review_comparison"] != "UNCHANGED")
    except (BadZipFile, OSError, ValueError, RuntimeError) as exc:
        print(f"replay: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
