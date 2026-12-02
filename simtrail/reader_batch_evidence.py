"""Freeze relative input references and independently replay a local reader batch."""

import hashlib
import re
from pathlib import Path

from .quality_evidence import _pinned_attachment, _portable_ref

INDEX_SCHEMA = "simtrail.reader-batch-evidence/1"
MAX_FILE_BYTES = 2_000_000
MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_SHEETS = 256


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Supply a separately frozen lowercase SHA-256.")
    return value


def _file_ref(ref):
    if isinstance(ref, Path):
        ref = ref.as_posix()
    if not _portable_ref(ref):
        raise ValueError(
            "Batch evidence requires a relative reference beneath the evidence root."
        )
    return ref


def _root(evidence_root):
    if evidence_root is None:
        raise ValueError("Choose a local batch evidence root.")
    root = Path(evidence_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose a directory as the batch evidence root.")
    return root


def _read(root, ref, expected=None):
    ref = _file_ref(ref)
    if expected is not None:
        _digest(expected)
    try:
        with _pinned_attachment(root, ref) as (stream, size):
            if size > MAX_FILE_BYTES:
                raise ValueError("Metadata exceeds 2 MB.")
            raw = stream.read(size + 1)
            if len(raw) != size:
                raise ValueError("File changed during the read.")
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"Cannot verify local evidence {ref}.") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError(f"Frozen file digest mismatch: {ref}")
    return {"ref": ref, "sha256": digest}, raw


def _reference(obj):
    if not isinstance(obj, dict) or set(obj) != {"ref", "sha256"}:
        raise ValueError("Batch index entries require exactly ref and sha256.")
    _file_ref(obj["ref"])
    _digest(obj["sha256"])
    return obj


def _referenced_inputs(index):
    if (
        not isinstance(index, dict)
        or set(index) != {"schema", "run_id", "registration", "plan", "sheets"}
        or index["schema"] != INDEX_SCHEMA
    ):
        raise ValueError("Unsupported batch evidence index or unknown fields.")
    run = index["run_id"]
    if (
        not isinstance(run, str)
        or not 1 <= len(run) <= 96
        or not run.isprintable()
        or run != run.strip()
    ):
        raise ValueError("Batch index needs a run ID.")
    if not isinstance(index["sheets"], list) or len(index["sheets"]) > MAX_SHEETS:
        raise ValueError("Select at most 256 distinct reader sheets.")
    return [
        _reference(entry)
        for entry in [index["registration"], index["plan"], *index["sheets"]]
    ]


def _load(root, run_id, requests):
    from .intake import parse_input
    from .reader_batch import evaluate

    seen = set()
    total = 0
    links = []
    sheets = []
    for i, (ref, expected) in enumerate(requests):
        ref = _file_ref(ref)
        if ref.casefold() in seen:
            raise ValueError(f"Reused batch evidence path: {ref}")
        seen.add(ref.casefold())
        link, raw = _read(root, ref, expected)
        total += len(raw)
        if total > MAX_INPUT_BYTES:
            raise ValueError("Batch plans and sheets exceed the 16 MiB input budget.")
        links.append(link)
        document = parse_input(raw)
        if i == 0:
            registration = raw
            if not isinstance(document, dict) or document.get("run_id") != run_id:
                raise ValueError(
                    "Requested run does not match the frozen registration."
                )
        elif i == 1:
            plan = document
        else:
            sheets.append(document)
    index = {
        "schema": INDEX_SCHEMA,
        "run_id": run_id,
        "registration": links[0],
        "plan": links[1],
        "sheets": links[2:],
    }
    report = evaluate(
        registration,
        plan,
        sheets,
        expected_registration_sha256=links[0]["sha256"],
        evidence_root=root,
    )
    return index, report


def build_batch(
    registration_ref,
    plan_ref,
    sheet_refs,
    *,
    expected_registration_sha256,
    evidence_root,
    run_id,
):
    """Hash supplied files, enforce the independent registration pin, and calculate evidence coverage.

    All paths are relative to evidence_root. Save the returned index as JSON and freeze its
    exact file digest separately; the report is a view derived from the indexed originals.
    """
    _digest(expected_registration_sha256)
    if not isinstance(sheet_refs, (list, tuple)) or len(sheet_refs) > MAX_SHEETS:
        raise ValueError(
            "Provide a list of up to 256 distinct reader sheet references."
        )
    requests = [
        (registration_ref, expected_registration_sha256),
        (plan_ref, None),
        *((ref, None) for ref in sheet_refs),
    ]
    return _load(_root(evidence_root), run_id, requests)


def replay_batch(
    index_ref,
    *,
    expected_index_sha256,
    evidence_root,
    expected_registration_sha256=None,
):
    """Verify stored input bytes, rerun the complete study, and return its current report."""
    from .intake import parse_input

    root = _root(evidence_root)
    _digest(expected_index_sha256)
    _, raw = _read(root, index_ref, expected_index_sha256)
    index = parse_input(raw)
    entries = _referenced_inputs(index)
    if (
        expected_registration_sha256 is not None
        and _digest(expected_registration_sha256) != entries[0]["sha256"]
    ):
        raise ValueError(
            "Batch index does not bind the externally frozen registration."
        )
    if _file_ref(index_ref).casefold() in {
        entry["ref"].casefold() for entry in entries
    }:
        raise ValueError("The batch index cannot reference itself.")
    _, report = _load(
        root, index["run_id"], [(entry["ref"], entry["sha256"]) for entry in entries]
    )
    return report
