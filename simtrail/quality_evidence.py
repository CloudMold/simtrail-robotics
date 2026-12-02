"""Verify local attachment bytes for explicitly loaded acceptance plans."""

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

MAX_BOUND_JSON_BYTES = 32 * 1024 * 1024
TIMING_SCHEMA = "simtrail.timing-summary/1"


class AttachmentError(ValueError):
    pass


def valid_pointer(pointer):
    """A plain RFC 6901 pointer (not a URI fragment)."""
    return (
        isinstance(pointer, str)
        and (pointer == "" or pointer.startswith("/"))
        and not re.search(r"~(?![01])", pointer)
    )


def _leaf(document, pointer):
    value = document
    if pointer:
        for token in pointer[1:].split("/"):
            key = token.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
                if len(key) <= len(str(len(value))) and int(key) < len(value):
                    value = value[int(key)]
                    continue
            elif isinstance(value, dict) and key in value:
                value = value[key]
                continue
            raise AttachmentError("json_pointer_not_found")
    return value


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _finite_float(text):
    result = float(text)
    if not math.isfinite(result):
        raise ValueError("Nonfinite JSON number")
    return result


def _same_samples(leaf, values):
    samples = leaf if isinstance(leaf, list) else [leaf]
    if not isinstance(values, list) or not values or len(samples) != len(values):
        return False
    for actual, declared in zip(samples, values):
        if type(actual) not in (int, float, bool) or type(declared) not in (
            int,
            float,
            bool,
        ):
            return False
        if isinstance(actual, bool) != isinstance(declared, bool) or actual != declared:
            return False
    return True


def _portable_ref(value):
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isprintable()
    ):
        return False
    return not (
        ":" in value
        or "\\" in value
        or any(p in ("", ".", "..") for p in value.split("/"))
    )


def _stat_key(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read_attachment(root, ref, parse_json, *, timing_input=False):
    """Resolve in-bundle links, then pin directories during the read on POSIX."""
    resolved = (root / ref).resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise AttachmentError("outside_evidence_root")
    parts = resolved.relative_to(root).parts
    if not parts or not stat.S_ISREG(resolved.stat().st_mode):
        raise AttachmentError("not_a_regular_file")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with ExitStack() as stack:
        if (
            os.open in os.supports_dir_fd
            and hasattr(os, "O_NOFOLLOW")
            and hasattr(os, "O_DIRECTORY")
        ):
            directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(root, directory_flags)
            stack.callback(os.close, directory)
            for name in parts[:-1]:
                directory = os.open(name, directory_flags, dir_fd=directory)
                stack.callback(os.close, directory)
            fd = os.open(parts[-1], flags | os.O_NOFOLLOW, dir_fd=directory)
        else:
            fd = os.open(resolved, flags)
        stream = stack.enter_context(os.fdopen(fd, "rb"))
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise AttachmentError("not_a_regular_file")
        current = (root / ref).resolve(strict=True)
        if current != resolved or not os.path.samestat(before, current.stat()):
            raise AttachmentError("attachment_changed")
        if timing_input and before.st_size > 2_000_000:
            raise AttachmentError("timing_input_too_large")
        document, json_error = None, None
        if parse_json and before.st_size <= MAX_BOUND_JSON_BYTES:
            # Hash the very same bytes used to compare the declared values, in one read.
            raw = stream.read(MAX_BOUND_JSON_BYTES + 1)
            if len(raw) != before.st_size:
                raise AttachmentError("attachment_changed")
            digest = hashlib.sha256(raw).hexdigest()
            try:
                if timing_input:
                    from .intake import parse_input

                    document = parse_input(raw)
                else:
                    document = json.loads(
                        raw,
                        object_pairs_hook=_unique_pairs,
                        parse_float=_finite_float,
                        parse_constant=_finite_float,
                    )
            except (ValueError, RecursionError):
                json_error = "invalid_json_attachment"
        else:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if parse_json:
                json_error = "json_attachment_too_large"
        if (
            _stat_key(before) != _stat_key(os.fstat(fd))
            or (root / ref).resolve(strict=True) != resolved
        ):
            raise AttachmentError("attachment_changed")
        if not os.path.samestat(before, resolved.stat()):
            raise AttachmentError("attachment_changed")
        return digest, document, json_error


def _check_timing_replay(root, ref, summary, capture):
    from .quality_timing import IDENTITY, replay

    actual_identity = summary.get("identity")
    if not isinstance(actual_identity, dict) or actual_identity != {
        key: capture.get(key) for key in IDENTITY
    }:
        return "timing_capture_identity_mismatch"
    inputs = []
    for kind in ("manifest", "trace"):
        name = summary.get(f"{kind}_ref")
        if not _portable_ref(name):
            return f"timing_invalid_{kind}_ref"
        relative = (Path(ref).parent / name).as_posix()
        try:
            digest, document, error = _read_attachment(
                root, relative, True, timing_input=True
            )
        except AttachmentError as exc:
            return str(exc)
        except (FileNotFoundError, NotADirectoryError):
            return f"timing_missing_{kind}"
        except (OSError, RuntimeError, ValueError):
            return f"timing_unreadable_{kind}"
        if digest != summary.get(f"{kind}_sha256"):
            return f"timing_{kind}_sha256_mismatch"
        if error:
            return f"timing_invalid_{kind}"
        inputs.extend([document, digest])
    try:
        reconstructed = replay(*inputs)
        reconstructed.update(
            manifest_ref=summary["manifest_ref"], trace_ref=summary["trace_ref"]
        )
        # Canonical JSON also distinguishes booleans from numbers in non-pointer fields.
        if json.dumps(reconstructed, sort_keys=True) != json.dumps(
            summary, sort_keys=True
        ):
            return "timing_summary_differs_from_replay"
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return "timing_invalid_raw_evidence"
    return "matched"


def verify_evidence(
    capture, evidence_root=None, *, pointers=None, schemas=None, deadlines=None
):
    """Return a per-observation result. File references never select their own root."""
    observations = capture.get("observations") if isinstance(capture, dict) else None
    if not isinstance(observations, dict):
        return {}
    pointers = pointers or {}
    schemas = schemas or {}
    deadlines = deadlines or {}
    json_refs = {
        obs["evidence"]["ref"]
        for key, obs in observations.items()
        if key in pointers
        and isinstance(obs, dict)
        and isinstance(obs.get("evidence"), dict)
        and _portable_ref(obs["evidence"].get("ref"))
    }
    root = None
    if evidence_root is not None:
        try:
            candidate = Path(evidence_root).resolve(strict=True)
            if candidate.is_dir():
                root = candidate
        except (OSError, ValueError, RuntimeError):
            pass
    results = {}
    cache = {}
    replayed = {}
    for check_id, observation in observations.items():
        evidence = (
            observation.get("evidence") if isinstance(observation, dict) else None
        )
        evidence = evidence if isinstance(evidence, dict) else {}
        ref = evidence.get("ref")
        expected = evidence.get("sha256")
        safe_ref = ref if _portable_ref(ref) else None
        digest = (
            expected
            if isinstance(expected, str) and re.fullmatch(r"[a-f0-9]{64}", expected)
            else None
        )
        if not safe_ref:
            reason = "invalid_relative_ref"
        elif not digest:
            reason = "invalid_sha256"
        elif check_id in pointers and not valid_pointer(pointers[check_id]):
            reason = "invalid_json_pointer"
        elif check_id in schemas and (
            schemas[check_id] != TIMING_SCHEMA or check_id not in pointers
        ):
            reason = "invalid_evidence_schema"
        elif check_id in deadlines and (
            schemas.get(check_id) != TIMING_SCHEMA
            or type(deadlines[check_id]) is not int
            or deadlines[check_id] <= 0
        ):
            reason = "invalid_timing_deadline"
        elif root is None:
            reason = (
                "no_evidence_root"
                if evidence_root is None
                else "unavailable_evidence_root"
            )
        else:
            if ref not in cache:
                try:
                    cache[ref] = (*_read_attachment(root, ref, ref in json_refs), None)
                except AttachmentError as exc:
                    cache[ref] = (None, None, None, str(exc))
                except (FileNotFoundError, NotADirectoryError):
                    cache[ref] = (None, None, None, "missing_attachment")
                except (RuntimeError, OSError, ValueError):
                    cache[ref] = (None, None, None, "unreadable_attachment")
            actual, document, json_error, error = cache[ref]
            reason = error or ("matched" if digest == actual else "sha256_mismatch")
            if reason == "matched" and check_id in pointers:
                schema = document.get("schema") if isinstance(document, dict) else None
                if json_error:
                    reason = json_error
                elif check_id in schemas and schemas[check_id] != schema:
                    reason = "evidence_schema_mismatch"
                elif schema == TIMING_SCHEMA:
                    if ref not in replayed:
                        replayed[ref] = _check_timing_replay(
                            root, ref, document, capture
                        )
                    reason = replayed[ref]
                    if (
                        reason == "matched"
                        and check_id in deadlines
                        and document.get("observation_ms") != deadlines[check_id]
                    ):
                        reason = "timing_observation_window_mismatch"
                if reason == "matched":
                    try:
                        if not _same_samples(
                            _leaf(document, pointers[check_id]),
                            observation.get("values"),
                        ):
                            reason = "json_value_mismatch"
                    except AttachmentError as exc:
                        reason = str(exc)
        results[check_id] = {
            "status": "VERIFIED" if reason == "matched" else "UNVERIFIED",
            "reason": reason,
            "ref": safe_ref,
            "sha256": digest,
            "binding": "json_pointer" if check_id in pointers else "file_bytes",
        }
        if check_id in schemas:
            results[check_id]["required_schema"] = schemas[check_id]
        if reason == "matched" and ref in replayed and check_id in pointers:
            results[check_id]["provenance"] = "replayed_manifest_and_trace"
        if check_id in pointers and valid_pointer(pointers[check_id]):
            results[check_id]["pointer"] = pointers[check_id]
    return results


def main(argv=None):
    from .intake_store import show
    from .quality import IDENTITY, plan_digest, validate_plan

    p = argparse.ArgumentParser(
        description="Recheck attachment bytes referenced by an archived local quality capture."
    )
    p.add_argument("record_id")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--evidence-root", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        stored = show(args.db, args.record_id)
        capture = stored["capture"]
        if capture.get("schema") != "simtrail.quality-capture/1":
            raise ValueError("Expected a saved quality capture.")
        plan = validate_plan(stored["recipe"])
        rules = plan["checks"]
        if (
            capture.get("plan_sha256") != plan_digest(plan)
            or any(capture.get(key) != plan[key] for key in IDENTITY)
            or capture.get("source") != rules[0]["source"]
        ):
            raise ValueError("Archived acquisition does not match its acceptance plan.")
        pointers = {
            rule["id"]: rule["evidence_pointer"]
            for rule in rules
            if "evidence_pointer" in rule
        }
        schemas = {
            rule["id"]: rule["evidence_schema"]
            for rule in rules
            if "evidence_schema" in rule
        }
        deadlines = {
            rule["id"]: rule["observation_ms"]
            for rule in rules
            if "observation_ms" in rule
        }
        results = verify_evidence(
            capture,
            args.evidence_root,
            pointers=pointers,
            schemas=schemas,
            deadlines=deadlines,
        )
        print(
            json.dumps(
                {
                    "scope": "attachments_and_declared_values",
                    "record_id": args.record_id,
                    "attachments": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        expected = {rule["id"] for rule in rules if rule["kind"] != "unresolved"}
        return (
            0
            if expected
            and all(results.get(k, {}).get("status") == "VERIFIED" for k in expected)
            else 3
        )
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        print(f"quality-evidence: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
