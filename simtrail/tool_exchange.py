"""Optional local recorder for a caller's existing run. No model or tool dispatch."""

import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .intake import parse_input
from .reader_batch_evidence import _read, _root

RUN = "simtrail.tool-exchange-run/1"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _new(path, data):
    if not isinstance(data, bytes) or not 0 < len(data) <= 2_000_000:
        raise ValueError(
            "Supply the existing request or response body as 1–2,000,000 bytes."
        )
    with NamedTemporaryFile(dir=path.parent) as f:
        f.write(data)
        f.flush()
        os.link(f.name, path)


def _registration(path, expected):
    from .tool_contract_evidence import station_policy_digest

    with Path(path).open("rb") as f:
        raw = f.read(2_000_001)
    if _digest(raw) != expected:
        raise ValueError("Registration pin mismatch.")
    reg = parse_input(raw)
    station_policy_digest(reg)
    return reg


def open_log(folder, registration_path, *, expected_registration_sha256):
    """Create the directory once before dispatch. Return its path without making a request."""
    reg = _registration(registration_path, expected_registration_sha256)
    folder = Path(folder)
    folder.mkdir(mode=0o700)
    from .reader_cli import _json

    head = {
        "schema": RUN,
        "registration_sha256": expected_registration_sha256,
        "suite_id": reg["suite_id"],
        "run_id": reg["run_id"],
        "case_ids": [c["case_id"] for c in reg["cases"]],
    }
    try:
        _new(folder / "run.json", _json(head).encode())
    except BaseException:
        if not any(folder.iterdir()):
            folder.rmdir()
        raise
    return folder


def _header(folder):
    _, data = _read(_root(folder), "run.json")
    h = parse_input(data)
    if (
        not isinstance(h, dict)
        or set(h) != {"schema", "registration_sha256", "suite_id", "run_id", "case_ids"}
        or h["schema"] != RUN
        or not isinstance(h["case_ids"], list)
        or any(not isinstance(x, str) for x in h["case_ids"])
        or not 1 <= len(h["case_ids"]) <= 10_000
        or len(set(h["case_ids"])) != len(h["case_ids"])
    ):
        raise ValueError("Invalid exchange directory header.")
    return h


def _slot(folder, case_id, expected):
    h = _header(folder)
    if h["registration_sha256"] != expected or case_id not in h["case_ids"]:
        raise ValueError("Case is not part of this pinned run.")
    return Path(folder) / f"{h['case_ids'].index(case_id) + 1:05d}"


def begin_request(folder, case_id, request_bytes, *, expected_registration_sha256):
    """Save one exact outgoing JSON body before the caller's own dispatch."""
    path = _slot(folder, case_id, expected_registration_sha256)
    if not isinstance(request_bytes, bytes) or not request_bytes:
        raise ValueError("Supply the original nonempty request bytes.")
    doc = parse_input(request_bytes)
    if not isinstance(doc, dict) or "messages" not in doc:
        raise ValueError("Expected the existing request JSON object.")
    path.mkdir(mode=0o700)
    try:
        _new(path / "request.json", request_bytes)
    except BaseException:
        if not any(path.iterdir()):
            path.rmdir()
        raise
    return _digest(request_bytes)


def finish_response(
    folder,
    case_id,
    response_bytes,
    *,
    expected_registration_sha256,
    expected_request_sha256,
):
    """Preserve the returned bytes, including an API-error or malformed response, without retry selection."""
    path = _slot(folder, case_id, expected_registration_sha256)
    _read(_root(folder), path.name + "/request.json", expected_request_sha256)
    _new(path / "response.json", response_bytes)
    return _digest(response_bytes)


def returned(folder_ref, *, evidence_root, registration, pin):
    """Resolve the fixed run's existing request/response pairs. Missing cases stay missing."""
    root = _root(evidence_root)
    from .quality_evidence import _portable_ref

    if not _portable_ref(folder_ref):
        raise ValueError("Choose an exchange directory relative to the evidence root.")
    folder = (root / folder_ref).resolve(strict=True)
    if not folder.is_relative_to(root):
        raise ValueError("Exchange directory is outside the evidence root.")
    head = _header(folder)
    cases = [r["case_id"] for r in registration["cases"]]
    expected = {
        "schema": RUN,
        "registration_sha256": pin,
        "suite_id": registration["suite_id"],
        "run_id": registration["run_id"],
        "case_ids": cases,
    }
    if head != expected:
        raise ValueError("Wrong run or question order in exchange directory.")
    slots = {f"{n:05d}": cid for n, cid in enumerate(cases, 1)}
    if any(f.name != "run.json" and f.name not in slots for f in folder.iterdir()):
        raise ValueError("Unexpected files or cases in the exchange directory.")
    out = []
    for name, cid in slots.items():
        path = folder / name
        if not path.exists():
            continue
        if (
            path.is_symlink()
            or not path.is_dir()
            or any(
                f.name not in ("request.json", "response.json") for f in path.iterdir()
            )
        ):
            raise ValueError("Ambiguous exchange directory contents.")
        if not (path / "request.json").is_file():
            if (path / "response.json").exists():
                raise ValueError("A response has no corresponding saved request.")
            continue
        out.append(
            {
                "case_id": cid,
                "request_ref": f"{folder_ref}/{name}/request.json",
                "response_ref": f"{folder_ref}/{name}/response.json"
                if (path / "response.json").is_file()
                else None,
            }
        )
    return out
