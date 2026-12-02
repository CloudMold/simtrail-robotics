"""Seal the exact reviewed files; later distinguish damaged files from new evidence."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__
from .inspection import _aware_time
from .intake import parse_input
from .quality_evidence import _pinned_attachment
from .quality_readers import _sha
from .reader_cli import _json

FILES = ("plan.json", "report.json", "report.html")
MAX_REPORT = 64 * 1024 * 1024


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _read_small(root, name, size_limit):
    with _pinned_attachment(root, name) as (stream, size):
        if size > size_limit:
            raise ValueError(f"Snapshot file exceeds size limit: {name}")
        return stream.read(size_limit + 1)


def snapshot(plan_bytes, *, expected_plan_sha256, stations, destination, language="zh"):
    from .dossier import evaluate
    from .dossier_report import render

    dest = Path(destination)
    if dest.exists() or dest.is_symlink():
        raise ValueError("Choose a new directory for the review snapshot.")
    result = evaluate(
        parse_input(plan_bytes),
        stations=stations,
        expected_plan_sha256=expected_plan_sha256,
    )
    files = {
        "plan.json": plan_bytes,
        "report.json": _json(result).encode(),
        "report.html": render(result, language=language).encode(),
    }
    if len(files["report.json"]) > MAX_REPORT:
        raise ValueError("Review report exceeds the 64 MiB snapshot limit.")
    receipt = {
        "schema": "simtrail.dossier-snapshot/1",
        "producer_version": __version__,
        "recorded_at": datetime.now(UTC).isoformat(timespec="microseconds"),
        "plan_sha256": expected_plan_sha256,
        "status_at_review": result["status"],
        "files": {name: _hash(data) for name, data in files.items()},
    }
    files["receipt.json"] = _json(receipt).encode()
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir(mode=0o700)
        for name, data in files.items():
            (stage / name).write_bytes(data)
        if os.name == "nt":
            stage.rename(dest)
        else:
            dest.mkdir(mode=0o700)
            try:
                os.replace(stage, dest)
            except OSError:
                dest.rmdir()
                raise
    return {
        "receipt_sha256": _hash(files["receipt.json"]),
        "status": result["status"],
        "recorded_at": receipt["recorded_at"],
    }


def recheck(folder, *, expected_receipt_sha256, stations):
    from .dossier import evaluate

    root = Path(folder).resolve(strict=True)
    raw = _read_small(root, "receipt.json", 16384)
    if _hash(raw) != expected_receipt_sha256:
        raise ValueError(
            "Snapshot receipt differs from the independently retained SHA-256."
        )
    receipt = parse_input(raw)
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema") != "simtrail.dossier-snapshot/1"
        or not isinstance(receipt.get("files"), dict)
        or set(receipt["files"]) != set(FILES)
        or not all(_sha(digest) for digest in receipt["files"].values())
        or not _sha(receipt.get("plan_sha256"))
        or not _aware_time(receipt.get("recorded_at"))
        or receipt.get("status_at_review")
        not in ("READY_FOR_HUMAN_REVIEW", "BLOCKED", "HOLD", "EVIDENCE_ONLY")
    ):
        raise ValueError("Invalid review snapshot receipt.")
    # Read the plan once: the bytes being evaluated must be the bytes actually verified.
    plan_raw = _read_small(root, "plan.json", 2_000_000)
    if _hash(plan_raw) != receipt["files"]["plan.json"]:
        raise ValueError("Snapshot file changed: plan.json")
    previous_raw = _read_small(root, "report.json", MAX_REPORT)
    if _hash(previous_raw) != receipt["files"]["report.json"]:
        raise ValueError("Snapshot file changed: report.json")
    with _pinned_attachment(root, "report.html") as (stream, _):
        if (
            hashlib.file_digest(stream, "sha256").hexdigest()
            != receipt["files"]["report.html"]
        ):
            raise ValueError("Snapshot file changed: report.html")
    previous = json.loads(previous_raw)
    plan = parse_input(plan_raw)
    from .dossier import REPORT, validate_plan

    validate_plan(plan)
    if (
        not isinstance(previous, dict)
        or previous.get("schema") != REPORT
        or previous.get("plan_sha256") != receipt["plan_sha256"]
        or previous.get("status") != receipt["status_at_review"]
        or not isinstance(previous.get("requirements"), list)
        or [
            r.get("id") if isinstance(r, dict) else None
            for r in previous["requirements"]
        ]
        != [r["id"] for r in plan["requirements"]]
    ):
        raise ValueError("Snapshot report does not describe its frozen review.")

    result = evaluate(
        plan,
        stations=stations,
        expected_plan_sha256=receipt["plan_sha256"],
    )
    fresh_sha = _hash(_json(result).encode())
    previous_rows = {row["id"]: row for row in previous["requirements"]}
    changes = []
    for row in result["requirements"]:
        old = previous_rows[row["id"]]
        if old != row:
            fields = ("status", "station_status", "reason", "record_id")
            changes.append(
                {
                    "id": row["id"],
                    "before": {k: old.get(k) for k in fields},
                    "current": {k: row.get(k) for k in fields},
                }
            )
    return {
        "schema": "simtrail.dossier-recheck/1",
        "snapshot_integrity": "VERIFIED",
        "review_comparison": "UNCHANGED"
        if fresh_sha == receipt["files"]["report.json"]
        else "CHANGED",
        "snapshot_producer_version": receipt.get("producer_version"),
        "replay_version": __version__,
        "status_at_review": receipt["status_at_review"],
        "current_status": result["status"],
        "snapshot_recorded_at": receipt["recorded_at"],
        "original_report_sha256": receipt["files"]["report.json"],
        "current_report_sha256": fresh_sha,
        "changed_requirements": changes,
        "current_report": result,
    }
