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
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

MAX_BOUND_JSON_BYTES = 32 * 1024 * 1024
TIMING_SCHEMA = "simtrail.timing-summary/1"
MESH_SCHEMA = "simtrail.quality-mesh/1"
_EDGE_COUNTS = (
    "edge_count",
    "boundary_edges",
    "nonmanifold_edges",
    "non_two_incident_edges",
    "orientation_imbalanced_edges",
    "two_incident_orientation_imbalanced_edges",
)
MESH_COUNT_POINTERS = frozenset(
    {
        "/triangle_count",
        "/repeated_vertex_faces",
        "/zero_area_faces",
        "/raw_edges/self_loop_edges",
        "/raw_edges/self_loop_traversals",
    }
    | {
        f"{prefix}/{key}"
        for key in _EDGE_COUNTS
        for prefix in ("", "/raw_edges", "/raw_edges_without_self_loops")
    }
)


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


@contextmanager
def _pinned_attachment(root, ref):
    """Open one local relative file and check that it remains the same file during the read."""
    if not _portable_ref(ref):
        raise AttachmentError("invalid_relative_ref")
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
        yield stream, before.st_size
        if (
            _stat_key(before) != _stat_key(os.fstat(fd))
            or (root / ref).resolve(strict=True) != resolved
        ):
            raise AttachmentError("attachment_changed")
        if not os.path.samestat(before, resolved.stat()):
            raise AttachmentError("attachment_changed")


def _read_attachment(root, ref, parse_json, *, timing_input=False):
    with _pinned_attachment(root, ref) as (stream, size):
        if timing_input and size > 2_000_000:
            raise AttachmentError("timing_input_too_large")
        document, json_error = None, None
        if parse_json and size <= MAX_BOUND_JSON_BYTES:
            # Hash the very same bytes used to compare the declared values, in one read.
            raw = stream.read(MAX_BOUND_JSON_BYTES + 1)
            if len(raw) != size:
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


def evidence_options(rules):
    """Apply the same plan-owned bindings during evaluation and archived rechecks."""

    def fields(key):
        return {r["id"]: r[key] for r in rules if key in r}

    return {
        "pointers": fields("evidence_pointer"),
        "schemas": fields("evidence_schema"),
        "mesh_digests": fields("mesh_sha256"),
        "deadlines": fields("observation_ms"),
        "batch_policies": fields("batch_policy_sha256"),
        "endurance_policies": fields("endurance_policy_sha256"),
        "weighing_rules": {r["id"]: r for r in rules if r["kind"] == "static_weighing"},
        "tool_contract_policies": fields("tool_contract_policy_sha256"),
        "dimensional_rules": {r["id"]: r for r in rules if r["kind"] == "dimensional"},
        "servo_rules": {r["id"]: r for r in rules if r["kind"] == "servo_identity"},
    }


def _reader_batch(root, ref, digest, capture, registry, policy):
    from .reader_batch_evidence import replay_batch
    from .reader_registry import lookup

    if not registry:
        raise AttachmentError("missing_independent_registration_database")
    try:
        receipt = lookup(
            registry, capture["source"], capture["unit_id"], capture["run_id"]
        )
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
        raise AttachmentError("missing_or_invalid_independent_registration") from exc
    if capture["source"] == "hardware":
        captured = datetime.fromisoformat(capture["recorded_at"])
        registered = datetime.fromisoformat(receipt["registered_at"])
        if captured < registered:
            raise AttachmentError("capture_predates_independent_registration")
    report = replay_batch(
        ref,
        expected_index_sha256=digest,
        evidence_root=root,
        expected_registration_sha256=receipt["registration_sha256"],
    )
    fields = (
        "source",
        "unit_id",
        "run_id",
        "firmware",
        "hardware_revision",
        "fixture_id",
        "fixture_revision",
    )
    if any(report[k] != capture[k] for k in fields):
        raise AttachmentError("reader_batch_capture_identity_mismatch")
    if report["registration_sha256"] != receipt["registration_sha256"]:
        raise AttachmentError("reader_batch_registration_mismatch")
    if report["policy_sha256"] != policy:
        raise AttachmentError("reader_batch_policy_mismatch")
    selected = (
        report["physical"] if capture["source"] == "hardware" else report["adjusted"]
    )
    if selected["status"] not in ("PASS", "FAIL", "INCONCLUSIVE"):
        raise AttachmentError("invalid_reader_batch_verdict")
    if (
        report["eligible_trials"] != report["expected_trials"]
        and selected["status"] != "INCONCLUSIVE"
    ):
        raise AttachmentError("incomplete_reader_batch")
    contributing_readers = set()
    for trial in report["trials"]:
        missing = Counter(entry["reader_id"] for entry in trial["missing_reads"])
        contributing_readers.update(
            reader for reader in report["readers"] if missing[reader] < report["rounds"]
        )
    return {
        "status": selected["status"],
        "reason": selected.get("reason")
        or "Recomputed the registered batch criterion.",
        "lower_ns": selected["lower_ns"],
        "upper_ns": selected["upper_ns"],
        "policy_sha256": policy,
        "registration_sha256": receipt["registration_sha256"],
        "registered_at": receipt["registered_at"],
        "registration_receipt_sha256": receipt["receipt_sha256"],
        **{
            key: report[key]
            for key in (
                "statistic",
                "rank",
                "deadline_ns",
                "error_bound_ns",
                "expected_trials",
                "eligible_trials",
            )
        },
        "reader_count": len(report["readers"]),
        "scored_reader_count": len(contributing_readers),
        "rounds": report["rounds"],
        "expected_reads": sum(t["expected_reads"] for t in report["trials"]),
        "scored_reads": sum(t["scored_reads"] for t in report["trials"]),
        "pending_trials": [
            {
                "trial_id": t["case_id"],
                "reason": t["reason"],
                "scored_reads": t["scored_reads"],
                "expected_reads": t["expected_reads"],
            }
            for t in report["trials"]
            if t["reason"] != "measured"
        ],
        "calibration": report["calibration"],
        "acquisitions": [
            {k: t[k] for k in ("case_id", "pixel_sha256", "video_clip") if k in t}
            for t in report["trials"]
            if t.get("pixel_sha256")
        ],
    }


def _dimensional(root, ref, digest, capture, rule):
    from .dimensional_evidence import replay_dimensional

    report = replay_dimensional(ref, expected_index_sha256=digest, evidence_root=root)
    if report.get("evidence_integrity") != "VERIFIED":
        evidence = report.get("evidence", {})
        invalid = [
            name
            for name, item in evidence.items()
            if name != "setups" and item.get("status") == "UNVERIFIED"
        ]
        invalid.extend(
            f"setup {name}"
            for name, item in evidence.get("setups", {}).items()
            if item.get("status") == "UNVERIFIED"
        )
        raise AttachmentError(
            "dimensional_original_evidence_unverified: " + ", ".join(invalid)
        )
    if report["station_policy_sha256"] != rule["dimensional_policy_sha256"]:
        raise AttachmentError("dimensional_policy_mismatch")
    if any(report[k] != rule[k] for k in ("part_id", "side")):
        raise AttachmentError("dimensional_part_or_side_mismatch")
    if any(
        report[k] != capture[k]
        for k in (
            "source",
            "profile",
            "unit_id",
            "run_id",
            "hardware_revision",
            "fixture_id",
            "fixture_revision",
        )
    ) or datetime.fromisoformat(report["recorded_at"]) != datetime.fromisoformat(
        capture["recorded_at"]
    ):
        raise AttachmentError("dimensional_capture_identity_mismatch")
    data = {
        k: report[k]
        for k in (
            "status",
            "part_id",
            "side",
            "piece_id",
            "lot_id",
            "instrument_id",
            "unit_id",
            "run_id",
            "recorded_at",
            "cad_sha256",
            "station_policy_sha256",
            "registration_sha256",
            "acquisition_sha256",
            "placement_sha256s",
            "placement_pixel_sha256s",
            "uncertainty_nm",
            "cad_unit",
            "axis_scale",
            "axes",
        )
    }
    original = report["evidence"]["acquisition"]
    data["acquisition_method"] = original.get("method")
    data["instrument_export_sha256"] = original.get("instrument_export", {}).get(
        "sha256"
    )
    return data


def _servo(root, ref, digest, capture, rule):
    from .servo_evidence import replay_servo

    report = replay_servo(ref, expected_index_sha256=digest, evidence_root=root)
    if report.get("evidence_integrity") != "VERIFIED":
        invalid = [
            name
            for name, item in report.get("evidence", {}).items()
            if item.get("status") == "UNVERIFIED"
        ]
        raise AttachmentError(
            "servo_original_evidence_unverified: " + ", ".join(invalid)
        )
    if report["station_policy_sha256"] != rule["servo_policy_sha256"]:
        raise AttachmentError("servo_policy_mismatch")
    if any(report[k] != rule[k] for k in ("part_id", "side")):
        raise AttachmentError("servo_part_or_side_mismatch")
    if not report.get("acquisition_id") or not report.get("recorded_at"):
        raise AttachmentError("no_servo_acquisition")
    if any(
        report[k] != capture[k]
        for k in (
            "source",
            "profile",
            "unit_id",
            "run_id",
            "hardware_revision",
            "fixture_id",
            "fixture_revision",
        )
    ) or datetime.fromisoformat(report["recorded_at"]) != datetime.fromisoformat(
        capture["recorded_at"]
    ):
        raise AttachmentError("servo_capture_identity_mismatch")
    result = {
        k: report[k]
        for k in (
            "part_id",
            "side",
            "piece_id",
            "lot_id",
            "unit_id",
            "run_id",
            "recorded_at",
            "bus_id",
            "probe_bus_id",
            "expected_model_number",
            "observed_model_number",
            "observed_id",
            "observed_firmware_version",
            "reason",
            "physical_status",
            "station_policy_sha256",
            "registration_sha256",
            "acquisition_sha256",
            "acquisition_id",
            "tag_evidence_sha256",
            "tag_pixel_sha256",
            "target_id",
            "baudrate",
            "scope",
            "protocol",
        )
    }
    result["status"] = (
        report["physical_status"]
        if capture["source"] == "hardware"
        else report["status"]
    )
    result["wire_status"] = report["status"]
    result["operations"] = [
        {k: op[k] for k in ("operation", "status", "reason", "status_error") if k in op}
        for op in report["operations"]
    ]
    if (
        capture["source"] == "hardware"
        and report["evidence"]["tag"]["status"] == "MISSING"
    ):
        result["reason"] = "missing_specimen_label_evidence"
    return result


def _is_linked_observation(observation, evidence, capture):
    return (
        set(observation) == {"source", "run_id", "evidence"}
        and set(evidence) == {"ref", "sha256"}
        and observation["source"] == capture.get("source")
        and observation["run_id"] == capture.get("run_id")
    )


def _mesh_count(root, ref, pinned_sha, observation, capture, pointer, cache):
    from .quality_mesh import audit_stream

    if (
        capture.get("source") != "digital-design"
        or not isinstance(observation, dict)
        or set(observation) != {"evidence", "source", "run_id", "unit", "values"}
        or set(observation["evidence"]) != {"ref", "sha256"}
        or observation["source"] != "digital-design"
        or observation["run_id"] != capture.get("run_id")
        or observation["unit"] != "count"
    ):
        return None, "invalid_mesh_observation"
    if ref not in cache:
        try:
            with _pinned_attachment(root, ref) as (stream, size):
                if size > 50_000_084:
                    raise AttachmentError("mesh_too_large")
                header = stream.read(84)
                if (
                    len(header) != 84
                    or size != 84 + int.from_bytes(header[80:84], "little") * 50
                ):
                    raise AttachmentError("invalid_binary_stl")
                stream.seek(0)
                report = audit_stream(stream)
            cache[ref] = (report, None)
        except AttachmentError as exc:
            cache[ref] = (None, str(exc))
        except (FileNotFoundError, NotADirectoryError):
            cache[ref] = (None, "missing_attachment")
        except (ValueError, OverflowError, OSError, RuntimeError):
            cache[ref] = (None, "invalid_binary_stl")
    report, error = cache[ref]
    if error:
        return None, error
    if report["sha256"] != pinned_sha:
        return None, "mesh_sha256_mismatch"
    count = _leaf(report, pointer)
    values = observation["values"]
    if not (
        isinstance(values, list)
        and len(values) == 1
        and type(values[0]) is int
        and values[0] == count
    ):
        return count, "mesh_count_mismatch"
    return count, "matched"


def _duration_coverage(coverage):
    return {
        "complete": coverage["complete"],
        "covered_ns": coverage["covered_ns"],
        "longest_gap_ns": coverage["longest_gap_ns"],
        "gap_count": coverage["gap_count"],
        "gap_examples": coverage["gaps"][:8],
        "interval_count": coverage["interval_count"],
    }


def _endurance(root, ref, digest, capture, policy):
    from .endurance_evidence import replay_endurance

    report = replay_endurance(ref, expected_index_sha256=digest, evidence_root=root)
    if report.get("evidence_integrity") != "VERIFIED":
        failed = [
            key
            for key, entry in report.get("evidence", {}).items()
            if entry.get("status") == "UNVERIFIED"
        ]
        raise AttachmentError(
            "endurance_original_evidence_unverified: " + ", ".join(failed)
        )
    if report["station_policy_sha256"] != policy:
        raise AttachmentError("endurance_policy_mismatch")
    if (
        not report.get("recorded_at")
        or not report.get("acquisition_id")
        or not report.get("raw_sha256")
    ):
        raise AttachmentError("missing_endurance_acquisition")
    identity = (
        "source",
        "profile",
        "unit_id",
        "run_id",
        "hardware_revision",
        "firmware",
        "fixture_id",
        "fixture_revision",
    )
    if any(report[k] != capture[k] for k in identity) or (
        datetime.fromisoformat(report["recorded_at"])
        != datetime.fromisoformat(capture["recorded_at"])
    ):
        raise AttachmentError("endurance_capture_identity_mismatch")
    data = {
        k: report[k]
        for k in (
            *identity,
            "model",
            "configuration",
            "workload_id",
            "power_id",
            "environment_id",
            "station_policy_sha256",
            "registration_sha256",
            "acquisition_id",
            "raw_sha256",
            "clock_id",
            "boot_id",
            "started_at",
            "ended_at",
            "start_ns",
            "planned_end_ns",
            "sample_count",
            "end_ns",
            "first_sample_ns",
            "last_sample_ns",
            "duration_ns",
            "max_gap_ns",
            "physical_status",
            "issues",
        )
    }
    data["status"] = (
        report["physical_status"]
        if capture["source"] == "hardware"
        else report["status"]
    )
    data["coverage"] = _duration_coverage(report["coverage"])
    data["channels"] = []
    for row in report["channels"]:
        channel = {
            k: row[k]
            for k in (
                "id",
                "kind",
                "quantity",
                "unit",
                "method",
                "use",
                "definition",
                "status",
                "reason",
                "issues",
                "first_value",
                "last_value",
                "observed_min",
                "observed_max",
                "lower",
                "upper",
                "max_delta",
                "delta_lower",
                "delta_upper",
                "event_count",
            )
            if k in row
        }
        channel.update(
            coverage=_duration_coverage(row["coverage"]),
            event_examples=row["events"][:8],
        )
        data["channels"].append(channel)
    return data


def _tool_contract(root, ref, digest, capture, policy):
    from .tool_contract_evidence import replay_tool_contract

    report = replay_tool_contract(ref, expected_index_sha256=digest, evidence_root=root)
    if report.get("evidence_integrity") != "VERIFIED":
        raise AttachmentError("tool_contract_original_evidence_unverified")
    if report["station_policy_sha256"] != policy:
        raise AttachmentError("tool_contract_policy_mismatch")
    identity = {
        "profile": report["model"],
        "unit_id": report["release_identity_sha256"],
        "firmware": report["software_version"],
        "run_id": report["run_id"],
        "source": report["source"],
        "hardware_revision": "not-applicable:software-release",
        "fixture_id": "tool-contract",
        "fixture_revision": report["rule_version"],
    }
    if (
        any(capture.get(k) != v for k, v in identity.items())
        or not report.get("recorded_at")
        or (
            datetime.fromisoformat(capture["recorded_at"])
            != datetime.fromisoformat(report["recorded_at"])
        )
    ):
        raise AttachmentError("tool_contract_release_identity_mismatch")
    data = {
        k: report[k]
        for k in (
            "release_identity_sha256",
            "station_policy_sha256",
            "registration_sha256",
            "acquisition_sha256",
            "model",
            "model_revision",
            "software_version",
            "configuration_revision",
            "configuration_sha256",
            "catalogue_sha256",
            "release_artifact_sha256",
            "suite_id",
            "run_id",
            "rule_version",
            "recorded_at",
            "expected_cases",
            "valid_cases",
            "invalid_cases",
            "inconclusive_cases",
            "minimum_valid",
            "maximum_valid",
            "threshold",
            "release_status",
        )
    }
    data["status"] = (
        report["release_status"]
        if capture["source"] == "software-release"
        else report["status"]
    )
    return data


def _weighing(root, ref, digest, capture, policy):
    from .weighing_evidence import replay_weighing

    report = replay_weighing(ref, expected_index_sha256=digest, evidence_root=root)
    if report.get("evidence", {}).get("raw", {}).get("status") != "VERIFIED":
        raise AttachmentError("weighing_raw_unverified")
    if report["station_policy_sha256"] != policy:
        raise AttachmentError("weighing_policy_mismatch")
    fields = (
        "profile",
        "source",
        "unit_id",
        "hardware_revision",
        "firmware",
        "fixture_id",
        "fixture_revision",
        "run_id",
    )
    if any(report[k] != capture[k] for k in fields):
        raise AttachmentError("weighing_capture_identity_mismatch")
    if (
        not report.get("raw_sha256")
        or not report.get("acquisition_id")
        or not report.get("recorded_at")
        or datetime.fromisoformat(report["recorded_at"])
        != datetime.fromisoformat(capture["recorded_at"])
    ):
        raise AttachmentError("weighing_acquisition_unverified")
    return report


def _weighing_quantity(report, criterion):
    assessed = report["criteria"].get(criterion)
    if assessed is None:
        return None, "unregistered_weighing_criterion"
    data = {
        k: report[k]
        for k in (
            "source",
            "unit_id",
            "run_id",
            "model",
            "hardware_revision",
            "configuration",
            "firmware",
            "fixture_id",
            "fixture_revision",
            "frame_id",
            "pose_id",
            "payload_id",
            "battery_id",
            "acquisition_id",
            "acquisition_sha256",
            "raw_sha256",
            "recorded_at",
            "registration_sha256",
            "station_policy_sha256",
            "placement_sha256s",
            "placement_pixel_sha256s",
            "recording_method",
        )
    }
    if "instrument_source_sha256" in report:
        data.update(instrument_source_sha256=report["instrument_source_sha256"],
                    instrument_mapping_sha256=report["instrument_mapping_sha256"],
                    reading_provenance=report["reading_provenance"])
    views = []
    for setup in report["setups"]:
        measured = setup.get("report")
        per_setup = (
            measured.get("criteria", {}).get(criterion)
            if isinstance(measured, dict)
            else None
        )
        if not isinstance(per_setup, dict):
            views.append(
                {
                    "setup_id": setup["setup_id"],
                    "value": None,
                    "interval": None,
                    "status": "INCONCLUSIVE",
                    "reason": "weighing_setup_unverified",
                }
            )
            continue
        if criterion == "mass_mg":
            value = measured["mass"]["value_mg"]
        elif criterion == "margin_um":
            value = (measured.get("footprint") or {}).get("margin_um")
        else:
            value = measured["projection"][
                "x_um" if criterion == "cop_x_um" else "y_um"
            ]
        views.append(
            {
                "setup_id": setup["setup_id"],
                "value": value,
                "interval": per_setup.get("interval"),
                "calculation_status": per_setup["status"],
                "reason": per_setup["reason"],
                "setup_issues": setup.get("issues", []),
            }
        )
    data.update(
        height_observable=False,
        motion_evaluated=False,
        registered_outcomes={
            k: {"status": v["status"], "physical_status": v["physical_status"]}
            for k, v in report["criteria"].items()
            if v["use"] == "required"
        },
        criterion=criterion,
        criterion_result=assessed,
        setups=views,
        status=assessed["physical_status"]
        if report["source"] == "hardware"
        else assessed["status"],
    )
    if assessed.get("use") != "required":
        data["status"] = "INCONCLUSIVE"
        data["criterion_result"] = {
            **assessed,
            "reason": "reference_only_weighing_quantity",
        }
    if assessed.get("evidence_integrity", report["evidence_integrity"]) != "VERIFIED":
        return data, "weighing_original_evidence_unverified"
    return data, "matched"


def _linked_result(
    replay, kind, root, ref, digest, observation, evidence, capture, policy
):
    if not _is_linked_observation(observation, evidence, capture):
        return None, f"invalid_{kind}_observation"
    try:
        return replay(root, ref, digest, capture, policy), "matched"
    except AttachmentError as exc:
        return None, str(exc)
    except (ValueError, OSError, TypeError, KeyError, OverflowError, RecursionError):
        return None, f"{kind}_replay_failed"


def verify_evidence(
    capture,
    evidence_root=None,
    *,
    pointers=None,
    schemas=None,
    mesh_digests=None,
    deadlines=None,
    batch_policies=None,
    endurance_policies=None,
    weighing_rules=None,
    tool_contract_policies=None,
    dimensional_rules=None,
    servo_rules=None,
    registry=None,
):
    """Return a per-observation result. File references never select their own root."""
    observations = capture.get("observations") if isinstance(capture, dict) else None
    if not isinstance(observations, dict):
        return {}
    pointers = pointers or {}
    schemas = schemas or {}
    mesh_digests = mesh_digests or {}
    deadlines = deadlines or {}
    batch_policies = batch_policies or {}
    endurance_policies = endurance_policies or {}
    weighing_rules = weighing_rules or {}
    tool_contract_policies = tool_contract_policies or {}
    dimensional_rules = dimensional_rules or {}
    servo_rules = servo_rules or {}
    json_refs = {
        obs["evidence"]["ref"]
        for key, obs in observations.items()
        if key in pointers
        and schemas.get(key) != MESH_SCHEMA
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
    # All selected quantities share one measurement; prevent mixing favorable
    # rows from independently acquired weight and support observations.
    weighing_refs = set()
    for key in weighing_rules:
        obs = observations.get(key)
        link = obs.get("evidence") if isinstance(obs, dict) else None
        if (
            isinstance(link, dict)
            and isinstance(link.get("ref"), str)
            and isinstance(link.get("sha256"), str)
        ):
            weighing_refs.add((link["ref"], link["sha256"]))
    weighing_cache = {}
    results = {}
    cache = {}
    replayed = {}
    meshes = {}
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
        batch = None
        endurance = None
        weighing = None
        contract = None
        dimensions = None
        servo = None
        mesh_count = None
        if not safe_ref:
            reason = "invalid_relative_ref"
        elif not digest:
            reason = "invalid_sha256"
        elif check_id in pointers and not valid_pointer(pointers[check_id]):
            reason = "invalid_json_pointer"
        elif check_id in schemas and (
            schemas[check_id] not in (TIMING_SCHEMA, MESH_SCHEMA)
            or check_id not in pointers
        ):
            reason = "invalid_evidence_schema"
        elif schemas.get(check_id) == MESH_SCHEMA and (
            pointers.get(check_id) not in MESH_COUNT_POINTERS
            or mesh_digests.get(check_id) != digest
        ):
            reason = "invalid_mesh_pointer_or_revision"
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
        elif schemas.get(check_id) == MESH_SCHEMA:
            mesh_count, reason = _mesh_count(
                root, ref, digest, observation, capture, pointers[check_id], meshes
            )
        elif check_id in tool_contract_policies:
            contract, reason = _linked_result(
                _tool_contract,
                "tool_contract",
                root,
                ref,
                digest,
                observation,
                evidence,
                capture,
                tool_contract_policies[check_id],
            )
        elif check_id in weighing_rules:
            rule = weighing_rules[check_id]
            if not _is_linked_observation(observation, evidence, capture):
                reason = "invalid_weighing_observation"
            elif len(weighing_refs) > 1:
                reason = "mixed_weighing_acquisitions"
            else:
                key = ref, digest, rule["weighing_policy_sha256"]
                if key not in weighing_cache:
                    weighing_cache[key] = _linked_result(
                        _weighing,
                        "weighing",
                        root,
                        ref,
                        digest,
                        observation,
                        evidence,
                        capture,
                        rule["weighing_policy_sha256"],
                    )
                replay, reason = weighing_cache[key]
                if replay is not None:
                    try:
                        weighing, reason = _weighing_quantity(replay, rule["criterion"])
                    except (TypeError, ValueError, KeyError, OverflowError):
                        reason = "invalid_weighing_result"
        elif check_id in endurance_policies:
            endurance, reason = _linked_result(
                _endurance,
                "endurance",
                root,
                ref,
                digest,
                observation,
                evidence,
                capture,
                endurance_policies[check_id],
            )
        elif check_id in servo_rules:
            servo, reason = _linked_result(
                _servo,
                "servo",
                root,
                ref,
                digest,
                observation,
                evidence,
                capture,
                servo_rules[check_id],
            )
        elif check_id in dimensional_rules:
            dimensions, reason = _linked_result(
                _dimensional,
                "dimensional",
                root,
                ref,
                digest,
                observation,
                evidence,
                capture,
                dimensional_rules[check_id],
            )
        elif check_id in batch_policies:
            try:
                if not _is_linked_observation(observation, evidence, capture):
                    raise AttachmentError("invalid_reader_batch_observation")
                batch = _reader_batch(
                    root, ref, digest, capture, registry, batch_policies[check_id]
                )
                if any(
                    t["reason"] not in ("missing_trial", "incomplete_readings")
                    for t in batch["pending_trials"]
                ):
                    reason = "reader_batch_source_or_binding_invalid"
                elif (
                    capture["source"] == "hardware"
                    and batch["calibration"]["status"] != "VERIFIED"
                ):
                    reason = "unverified_reader_batch_calibration"
                else:
                    reason = "matched"
            except AttachmentError as exc:
                reason = str(exc)
            except (
                ValueError,
                OSError,
                TypeError,
                KeyError,
                OverflowError,
                RecursionError,
                sqlite3.Error,
            ):
                reason = "reader_batch_replay_failed"
        else:
            if ref not in cache:
                try:
                    cache[ref] = (
                        *_read_attachment(
                            root,
                            ref,
                            ref in json_refs or ref.casefold().endswith(".json"),
                        ),
                        None,
                    )
                except AttachmentError as exc:
                    cache[ref] = (None, None, None, str(exc))
                except (FileNotFoundError, NotADirectoryError):
                    cache[ref] = (None, None, None, "missing_attachment")
                except (RuntimeError, OSError, ValueError):
                    cache[ref] = (None, None, None, "unreadable_attachment")
            actual, document, json_error, error = cache[ref]
            reason = error or ("matched" if digest == actual else "sha256_mismatch")
            schema = document.get("schema") if isinstance(document, dict) else None
            if reason == "matched" and schema in (
                "simtrail.tool-contract-registration/1",
                "simtrail.tool-contract-capture/1",
                "simtrail.tool-contract-report/1",
                "simtrail.tool-contract-evidence/1",
            ):
                reason = "tool_contract_rule_required"
            if reason == "matched" and schema in (
                "simtrail.weighing-registration/1",
                "simtrail.weighing-acquisition/1",
                "simtrail.weighing-capture/1",
                "simtrail.weighing-evidence/1",
                "simtrail.weighing-report/1",
            ):
                reason = "weighing_rule_required"
            if reason == "matched" and check_id in pointers:
                if json_error:
                    reason = json_error
                elif check_id in schemas and schemas[check_id] != schema:
                    reason = "evidence_schema_mismatch"
                elif schema in (
                    "simtrail.reader-batch-report/1",
                    "simtrail.reader-batch-evidence/1",
                ):
                    reason = "reader_batch_rule_required"
                elif schema in (
                    "simtrail.dimensional-report/1",
                    "simtrail.dimensional-evidence/1",
                ):
                    reason = "dimensional_rule_required"
                elif schema in ("simtrail.servo-report/1", "simtrail.servo-evidence/1"):
                    reason = "servo_identity_rule_required"
                elif schema in (
                    "simtrail.endurance-report/1",
                    "simtrail.endurance-evidence/1",
                ):
                    reason = "endurance_rule_required"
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
        if schemas.get(check_id) == MESH_SCHEMA:
            results[check_id]["binding"] = "binary_stl"
            if mesh_count is not None:
                results[check_id]["audited_count"] = mesh_count
            if reason == "matched":
                results[check_id]["provenance"] = "reaudited_original_stl"
        if check_id in tool_contract_policies:
            results[check_id]["binding"] = "software_tool_contract"
            if contract is not None:
                results[check_id]["software_release"] = contract
                results[check_id]["provenance"] = "replayed_tool_contract"
        if check_id in weighing_rules:
            results[check_id]["binding"] = "static_weighing_acquisition"
            if weighing is not None:
                results[check_id]["weighing"] = weighing
                if reason == "matched":
                    results[check_id]["provenance"] = "replayed_static_weighing"
        if check_id in endurance_policies:
            results[check_id]["binding"] = "endurance_acquisition"
            if endurance is not None:
                results[check_id]["endurance"] = endurance
                results[check_id]["provenance"] = "replayed_endurance_trace"
        if check_id in servo_rules:
            results[check_id]["binding"] = "isolated_servo_acquisition"
            if servo is not None:
                results[check_id]["servo"] = servo
                results[check_id]["provenance"] = "replayed_isolated_servo"
        if check_id in dimensional_rules:
            results[check_id]["binding"] = "dimensional_acquisition"
            if dimensions is not None:
                results[check_id]["dimensions"] = dimensions
                results[check_id]["provenance"] = "replayed_dimensional_acquisition"
        if check_id in batch_policies:
            results[check_id]["binding"] = "registered_reader_batch"
            if batch is not None:
                results[check_id]["batch"] = batch
                if reason == "matched":
                    results[check_id]["provenance"] = "replayed_registered_reader_batch"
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
    p.add_argument(
        "--registry",
        type=Path,
        help="Independent local reader-batch registration database.",
    )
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
        expected = {rule["id"] for rule in rules if rule["kind"] != "unresolved"}
        original = capture.get("observations")
        declared = (
            {k: v for k, v in original.items() if k in expected}
            if isinstance(original, dict)
            else {}
        )
        results = verify_evidence(
            {**capture, "observations": declared},
            args.evidence_root,
            registry=args.registry,
            **evidence_options(rules),
        )
        for check in stored["report"]["checks"]:
            if check.get("category") != "reader_batch":
                continue
            archived = (
                check.get("evidence", {})
                .get("batch", {})
                .get("registration_receipt_sha256")
            )
            current = results.get(check["id"], {})
            if (
                archived
                and current.get("status") == "VERIFIED"
                and archived != current["batch"]["registration_receipt_sha256"]
            ):
                current.update(
                    status="UNVERIFIED",
                    reason="independent_registration_receipt_changed",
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
