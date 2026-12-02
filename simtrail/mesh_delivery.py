"""Freeze and replay the file-level evidence for a complete STL delivery or a local overlay."""

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

from .mesh_repair_verify import MAX_MANIFEST_BYTES, MAX_STL_BYTES, verify_repair_bytes
from .quality_evidence import (
    _finite_float,
    _pinned_attachment,
    _portable_ref,
    _unique_pairs,
)
from .reader_cli import _json, _write_new

MANIFEST_SCHEMA = "simtrail.mesh-delivery/1"
REPORT_SCHEMA = "simtrail.mesh-delivery-report/1"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _sha(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{64}", value))


def _document(raw):
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("Mesh delivery JSON exceeds the 32 MiB limit.")
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_float=_finite_float,
            parse_constant=_finite_float,
        )
    except RecursionError as exc:
        raise ValueError("Mesh delivery JSON is nested too deeply.") from exc


def _read_document(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    return raw, _document(raw)


def _path(value):
    if not _portable_ref(value) or not value.casefold().endswith(".stl"):
        raise ValueError("Use a relative STL filename under the selected directory.")
    return unicodedata.normalize("NFC", value)


def _inventory(directory):
    root = Path(directory).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Select a directory of STL files.")
    paths = {}
    seen = set()

    def fail(error):
        raise error

    for folder, directories, files in os.walk(root, onerror=fail):
        folder = Path(folder)
        for name in directories:
            if (folder / name).is_symlink():
                raise ValueError("Linked subdirectories cannot be inventoried.")
        for name in files:
            if not name.casefold().endswith(".stl"):
                continue
            entry = folder / name
            if entry.is_symlink() or not entry.is_file():
                raise ValueError("An STL entry must be a regular file, not a link.")
            ref = entry.relative_to(root).as_posix()
            key = _path(ref)
            if key.casefold() in seen:
                raise ValueError(f"Duplicate or case-colliding STL path: {key}")
            seen.add(key.casefold())
            paths[key] = ref
    return root, paths


def _mesh(root, ref, *, need_bytes=False):
    with _pinned_attachment(root, ref) as (stream, size):
        if not need_bytes:
            return hashlib.file_digest(stream, "sha256").hexdigest(), None
        if size > MAX_STL_BYTES:
            raise ValueError("Mesh exceeds the local repair verifier's supported size.")
        raw = stream.read(size + 1)
        if len(raw) != size:
            raise ValueError("STL size changed during verification.")
        return _digest(raw), raw


def _validate(manifest):
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"schema", "parts"}
        or manifest["schema"] != MANIFEST_SCHEMA
        or not isinstance(manifest["parts"], list)
        or not manifest["parts"]
    ):
        raise ValueError("Expected a nonempty mesh delivery manifest.")
    paths = set()
    for part in manifest["parts"]:
        common = {"path", "action", "baseline_sha256"}
        if not isinstance(part, dict) or not common <= part.keys():
            raise ValueError("Invalid delivery part.")
        path = _path(part["path"])
        if path != part["path"] or path.casefold() in paths:
            raise ValueError(f"Noncanonical or duplicate delivery path: {path}")
        if not _sha(part["baseline_sha256"]):
            raise ValueError(f"Invalid baseline digest: {path}")
        paths.add(path.casefold())
        if part["action"] == "unchanged" and set(part) == common:
            continue
        if part["action"] != "repair" or set(part) != common | {
            "edit_manifest",
            "edit_manifest_sha256",
        }:
            raise ValueError(f"Unknown delivery action or fields: {path}")
        embedded = part["edit_manifest"]
        if (
            not isinstance(embedded, str)
            or _digest(embedded.encode("utf-8")) != part["edit_manifest_sha256"]
        ):
            raise ValueError(f"Embedded edit manifest digest mismatch: {path}")
        edits = _document(embedded.encode("utf-8"))
        if (
            not isinstance(edits, dict)
            or edits.get("schema") != "simtrail.mesh-repair/1"
            or edits.get("source_sha256") != part["baseline_sha256"]
            or not _sha(edits.get("candidate_sha256"))
        ):
            raise ValueError(
                f"Edit manifest does not describe this original and candidate: {path}"
            )


def build_manifest(baseline, unchanged, repairs):
    """Freeze exact original digests and self-contained edit-map bytes."""
    root, listed = _inventory(baseline)
    parts = []
    selected = set()
    for path, edits_path in [(p, None) for p in unchanged] + list(repairs):
        path = _path(path)
        if path.casefold() in selected or path not in listed:
            raise ValueError(f"Duplicate or absent declared STL: {path}")
        selected.add(path.casefold())
        sha, _ = _mesh(root, listed[path])
        part = {"path": path, "action": "unchanged", "baseline_sha256": sha}
        if edits_path is not None:
            raw, _ = _read_document(edits_path)
            part.update(
                action="repair",
                edit_manifest=raw.decode("utf-8"),
                edit_manifest_sha256=_digest(raw),
            )
        parts.append(part)
    omitted = sorted(path for path in listed if path.casefold() not in selected)
    if omitted:
        raise ValueError(f"Declare every baseline STL, including: {', '.join(omitted)}")
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "parts": sorted(parts, key=lambda p: p["path"]),
    }
    _validate(manifest)
    if len(_json(manifest).encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise ValueError("Combined mesh delivery manifest exceeds 32 MiB.")
    if _inventory(root)[1] != listed:
        raise ValueError("Baseline inventory changed while freezing the manifest.")
    return manifest


def verify_delivery(
    manifest_bytes, *, baseline, candidate, mode, expected_manifest_sha256=None
):
    """Compare a complete candidate or inherit declared unchanged files from the trusted baseline."""
    if mode not in ("complete", "overlay"):
        raise ValueError("Choose complete or overlay verification explicitly.")
    digest = _digest(manifest_bytes)
    if expected_manifest_sha256 is not None and digest != expected_manifest_sha256:
        raise ValueError(
            "Selected delivery manifest differs from the expected SHA-256."
        )
    manifest = _document(manifest_bytes)
    _validate(manifest)
    base, original = _inventory(baseline)
    dest, received = _inventory(candidate)
    if base == dest:
        raise ValueError("Choose separate baseline and candidate directories.")
    declared = {p["path"] for p in manifest["parts"]}
    expected = (
        declared
        if mode == "complete"
        else {p["path"] for p in manifest["parts"] if p["action"] == "repair"}
    )
    issues = [
        {"code": code, "path": path}
        for code, paths in (
            ("unexpected_baseline_stl", original.keys() - declared),
            ("unexpected_candidate_stl", received.keys() - expected),
        )
        for path in sorted(paths)
    ]
    rows = []
    candidate_hashes = {}
    for part in manifest["parts"]:
        path = part["path"]
        inherited = mode == "overlay" and part["action"] == "unchanged"
        row = {
            "path": path,
            "action": part["action"],
            "status": "UNVERIFIED",
            "source_sha256": None,
            "expected_source_sha256": part["baseline_sha256"],
            "candidate_sha256": None,
            "origin": "inherited_baseline" if inherited else "candidate_" + mode,
        }
        rows.append(row)
        repair = part["action"] == "repair"
        if repair:
            row["edit_manifest_sha256"] = part["edit_manifest_sha256"]
        try:
            source_raw = candidate_raw = None
            if path in original:
                row["source_sha256"], source_raw = _mesh(
                    base, original[path], need_bytes=repair
                )
            source_hash = row["source_sha256"]
            if path in received:
                row["candidate_sha256"], candidate_raw = _mesh(
                    dest, received[path], need_bytes=repair
                )
            elif inherited:
                row["candidate_sha256"] = source_hash
            candidate_hash = row["candidate_sha256"]
            if candidate_hash is not None:
                candidate_hashes.setdefault(candidate_hash, []).append(row)
            if inherited and path in received:
                row["origin"] = "unexpected_overlay_file"
                raise ValueError("unchanged_file_supplied_in_overlay")
            if source_hash is None:
                raise ValueError("missing_baseline_stl")
            if candidate_hash is None:
                raise ValueError("missing_candidate_stl")
            if source_hash != part["baseline_sha256"]:
                raise ValueError("baseline_sha256_mismatch")
            if repair:
                proof = verify_repair_bytes(
                    source_raw, candidate_raw, part["edit_manifest"].encode("utf-8")
                )
                if (
                    proof["status"] != "VERIFIED"
                    or proof["source_sha256"] != source_hash
                    or proof["candidate_sha256"] != candidate_hash
                    or proof["manifest_sha256"] != part["edit_manifest_sha256"]
                ):
                    raise ValueError(
                        "Local repair verifier did not attest to these exact bytes."
                    )
                row["verification"] = "independent_local_repair"
            elif source_hash != candidate_hash:
                raise ValueError("unchanged_sha256_mismatch")
            else:
                row["verification"] = (
                    "baseline_digest_inherited" if inherited else "identical_bytes"
                )
            row["status"] = "VERIFIED"
        except (ValueError, OSError) as exc:
            row["reason"] = (
                str(exc) if isinstance(exc, ValueError) else "unreadable_stl"
            )
    aliases = [
        {"sha256": sha, "paths": [row["path"] for row in matches]}
        for sha, matches in candidate_hashes.items()
        if len(matches) > 1
    ]
    if _inventory(base)[1] != original or _inventory(dest)[1] != received:
        issues.append({"code": "inventory_changed_during_verification"})
    return {
        "schema": REPORT_SCHEMA,
        "scope": "digital_stl_files_only",
        "mode": mode,
        "status": "VERIFIED"
        if not issues and all(r["status"] == "VERIFIED" for r in rows)
        else "UNVERIFIED",
        "manifest_sha256": digest,
        "manifest_pin_status": "MATCHED"
        if expected_manifest_sha256 is not None
        else "NOT_SUPPLIED",
        "replay": [
            "simtrail",
            "mesh-delivery",
            "verify",
            "<manifest.json>",
            "--baseline",
            "<baseline-directory>",
            "--candidate",
            "<candidate-directory>",
            "--mode",
            mode,
            "--expect-manifest-sha256",
            digest,
        ],
        "declared_stls": len(rows),
        "baseline_stls": len(original),
        "candidate_stls": len(received),
        "content_aliases": aliases,
        "issues": issues,
        "parts": rows,
    }


def configure(parser):
    actions = parser.add_subparsers(dest="delivery_action", required=True)
    freeze = actions.add_parser(
        "manifest", help="Freeze a full list of expected STL paths and local edit maps."
    )
    freeze.add_argument("--baseline", required=True, type=Path)
    freeze.add_argument(
        "--unchanged", action="append", default=[], metavar="RELATIVE_STL"
    )
    freeze.add_argument(
        "--repair",
        action="append",
        default=[],
        nargs=2,
        metavar=("RELATIVE_STL", "EDITS_JSON"),
    )
    freeze.add_argument("--out", type=Path, required=True)
    check = actions.add_parser(
        "verify",
        help="Replay all frozen components and identify the origins of inherited files.",
    )
    check.add_argument("manifest", type=Path)
    check.add_argument("--baseline", required=True, type=Path)
    check.add_argument("--candidate", required=True, type=Path)
    check.add_argument("--mode", choices=("complete", "overlay"), required=True)
    check.add_argument(
        "--expect-manifest-sha256",
        help="Independent pin of the exact delivery manifest bytes.",
    )
    check.add_argument("--out", type=Path)


def execute(args):
    if args.out and args.out.suffix.casefold() == ".stl":
        raise ValueError("Use a JSON output path separate from the mesh inventory.")
    if args.delivery_action == "manifest":
        result = build_manifest(args.baseline, args.unchanged, args.repair)
        contents = _json(result)
        _write_new(args.out, contents)
        print(f"Delivery manifest SHA-256 {_digest(args.out.read_bytes())}")
        return 0
    with args.manifest.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    result = verify_delivery(
        raw,
        baseline=args.baseline,
        candidate=args.candidate,
        mode=args.mode,
        expected_manifest_sha256=args.expect_manifest_sha256,
    )
    _write_new(args.out, _json(result))
    return 0 if result["status"] == "VERIFIED" else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    configure(parser)
    try:
        return execute(parser.parse_args(argv))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"mesh-delivery: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
