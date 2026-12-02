"""Freeze and replay independently selected endurance registrations and append-only logs."""

import csv
import hashlib
import itertools
import re
from datetime import datetime
from uuid import UUID

from . import endurance
from .inspection import _aware_time, _digest
from .intake import parse_input
from .quality_evidence import _pinned_attachment
from .reader_batch_evidence import _digest as _sha
from .reader_batch_evidence import _file_ref, _read, _reference, _root

INDEX_SCHEMA = "simtrail.endurance-evidence/1"
START_SCHEMA = "simtrail.endurance-start/1"
ACQUISITION_SCHEMA = "simtrail.endurance-acquisition/1"
MAX_RAW_BYTES = 128 * 1024 * 1024
MAX_LINE_BYTES = 65536
MAX_ROWS = 250000
MAX_VALUES = 1_000_000
ROW_FIELDS = {
    "acquisition_id",
    "run_id",
    "seq",
    "t_ns",
    "boot_id",
    "dropped_total",
    "conditions",
    "channels",
}


def core_registration(registration):
    if (
        not isinstance(registration, dict)
        or registration.get("schema") != endurance.REGISTRATION
    ):
        raise ValueError("Expected a local endurance registration.")
    for role in ("qualification", "collector_config"):
        if registration.get(role) is not None:
            _reference(registration[role])
    return endurance.validate_registration(
        {
            k: v
            for k, v in registration.items()
            if k not in ("qualification", "collector_config")
        }
    )


def station_policy_digest(registration):
    reg = core_registration(registration)
    return _digest(
        {
            "registration": {k: v for k, v in reg.items() if k != "run_id"},
            "qualification": registration.get("qualification"),
            "collector_config": registration.get("collector_config"),
        }
    )


def _link_doc(root, link):
    _reference(link)
    _, raw = _read(root, link["ref"], link["sha256"])
    return parse_input(raw)


def _integer(v):
    return type(v) is int and 0 <= v <= 2**63 - 1


def _status(link=None, status="MISSING", reason="not_provided"):
    return {**(link or {}), "status": status, "reason": reason}


def csv_header(reg):
    return [
        "acquisition_id",
        "run_id",
        "seq",
        "t_ns",
        "boot_id",
        "dropped_total",
        *endurance.CONDITIONS,
        *(
            f"{item['id']}.{field}"
            for item in reg["channels"]
            for field in ("valid", "value", "epoch")
        ),
    ]


def _number(text):
    if text == "":
        return None
    if not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,19})", text):
        raise ValueError("Malformed integer.")
    return int(text)


def _csv_row(line, columns, reg):
    fields = next(csv.reader([line.decode("utf-8")], strict=True))
    if len(fields) != len(columns):
        raise ValueError("CSV field count changed.")
    src = dict(zip(columns, fields))
    row = {k: src[k] for k in ("acquisition_id", "run_id")}
    row.update({k: _number(src[k]) for k in ("seq", "t_ns", "dropped_total")})
    row["boot_id"] = src["boot_id"] or None
    row["conditions"] = {k: src[k] or None for k in endurance.CONDITIONS}
    row["channels"] = {}
    for spec in reg["channels"]:
        k = spec["id"]
        valid = src[f"{k}.valid"]
        if valid == "" and not src[f"{k}.value"] and not src[f"{k}.epoch"]:
            valid = "false"
        if valid not in ("true", "false"):
            raise ValueError("Use true or false for channel validity.")
        row["channels"][k] = {
            "valid": valid == "true",
            "value": _number(src[f"{k}.value"]),
            "epoch": src[f"{k}.epoch"] or None,
        }
    return row


def _origin(value):
    if (
        not isinstance(value, dict)
        or set(value) != {"feed_t_ns", "feed_sha256", "read_begin_ns", "read_end_ns"}
        or not _integer(value["read_begin_ns"])
        or not _integer(value["read_end_ns"])
        or value["read_begin_ns"] > value["read_end_ns"]
    ):
        raise ValueError("Invalid sample origin.")
    tick, digest = value["feed_t_ns"], value["feed_sha256"]
    if tick is None and digest is None:
        return None
    if not _integer(tick):
        raise ValueError("Invalid producer clock.")
    return (tick, _sha(digest))


def _check_native_origin(row, origin, feed, latest, map_):
    """Recheck native freshness without opening the producer paths in the archived map."""
    age = map_["max_feed_age_ns"]
    finish = origin["read_end_ns"] if origin else None
    bounded = (
        finish == row["t_ns"]
        and origin is not None
        and finish - origin["read_begin_ns"] <= age
    )
    fresh = (
        bounded
        and feed is not None
        and 0 <= finish - feed[0] <= age
        and (latest is None or feed[0] > latest)
    )
    disputed = False
    if not fresh:
        disputed = row["dropped_total"] is not None or any(
            v is not None for v in row["conditions"].values()
        )
        row["dropped_total"] = None
        row["conditions"] = dict.fromkeys(endurance.CONDITIONS)
    for key, role in map_["channels"].items():
        if not bounded or (not fresh and role["reader"] == "live_feed"):
            value = row["channels"].get(key)
            disputed |= isinstance(value, dict) and value.get("valid") is True
            row["channels"][key] = {"valid": False, "value": None, "epoch": None}
    return feed[0] if fresh else latest, disputed


def _raw_rows(root, link, fmt, reg, start, native_map=None):
    _reference(link)
    samples, breaks, issues, details = [], [], set(), []
    columns = csv_header(reg)
    count = 0
    damaged = False
    foreign = False
    origin_count = duplicates = 0
    prior_feed = None
    latest_feed_time = None
    with _pinned_attachment(root, link["ref"]) as (stream, size):
        if size > MAX_RAW_BYTES:
            raise ValueError("raw_size_limit")
        digest = hashlib.sha256()
        line_no = 0
        while line := stream.readline(MAX_LINE_BYTES + 1):
            line_no += 1
            digest.update(line)
            oversized = len(line) > MAX_LINE_BYTES
            if oversized:
                # Keep hashing the entire original, and preserve valid observations on
                # both sides without inventing a sample for the damaged record.
                tail = line
                while tail and not tail.endswith(b"\n"):
                    tail = stream.readline(MAX_LINE_BYTES + 1)
                    digest.update(tail)
                if fmt == "csv" and line_no == 1:
                    raise ValueError("invalid_csv_header")
            if fmt == "csv" and line_no == 1:
                found = next(csv.reader([line.decode("utf-8-sig")], strict=True))
                if len(found) != len(columns) or set(found) != set(columns):
                    raise ValueError("invalid_csv_header")
                columns = found
                continue
            count += 1
            if count > MAX_ROWS or count * len(reg["channels"]) > MAX_VALUES:
                raise ValueError("raw_sample_limit")
            issue = None
            try:
                if oversized:
                    issue = "raw_line_size_limit"
                    raise ValueError
                if not line.endswith(b"\n"):
                    issue = "unterminated_raw_row"
                    raise ValueError
                row = (
                    parse_input(line)
                    if fmt == "jsonl"
                    else _csv_row(line, columns, reg)
                )
                if not isinstance(row, dict) or set(row) not in (
                    ROW_FIELDS,
                    ROW_FIELDS | {"origin"},
                ):
                    raise ValueError
                if (
                    row.pop("acquisition_id") != start["acquisition_id"]
                    or row.pop("run_id") != reg["run_id"]
                ):
                    foreign = True
                    issue = "foreign_sample_identity"
                    raise ValueError
                origin = row.pop("origin", None)
                feed = None
                if origin is not None:
                    feed = _origin(origin)
                    origin_count += 1
                    if feed is not None and feed == prior_feed:
                        duplicates += 1
                    if feed is not None:
                        prior_feed = feed
                if native_map is not None:
                    if not isinstance(row["conditions"], dict) or not isinstance(
                        row["channels"], dict
                    ):
                        raise ValueError("invalid_native_sample")
                    latest_feed_time, disputed = _check_native_origin(
                        row, origin, feed, latest_feed_time, native_map
                    )
                    if disputed:
                        issues.add("unconfirmed_native_input_claim")
                if damaged and samples:
                    breaks.append(len(samples))
                samples.append(row)
                damaged = False
            except (ValueError, KeyError, TypeError, csv.Error, RecursionError):
                damaged = True
                issue = issue or "malformed_raw_row"
                issues.add(issue)
                if len(details) < 64:
                    details.append({"line": line_no, "reason": issue})
        if digest.hexdigest() != link["sha256"]:
            raise ValueError("raw_sha256_mismatch")
        if fmt == "csv" and line_no == 0:
            raise ValueError("invalid_csv_header")
    return (
        samples,
        breaks,
        issues,
        foreign,
        {
            "line_count": count,
            "line_issues": details,
            "origin_rows": origin_count,
            "repeated_feed_observations": duplicates,
        },
    )


def _proof(root, link, forbidden, cache):
    if link is None:
        return _status()
    _reference(link)
    key = (link["ref"], link["sha256"])
    if key not in cache:
        try:
            if link["sha256"] in forbidden:
                raise ValueError("qualification_requires_independent_original")
            with _pinned_attachment(root, link["ref"]) as (f, n):
                if (
                    not 0 < n <= 64 * 1024 * 1024
                    or hashlib.file_digest(f, "sha256").hexdigest() != link["sha256"]
                ):
                    raise ValueError("qualification_original_changed")
            cache[key] = _status(link, "VERIFIED", "original_bytes_matched")
        except (OSError, RuntimeError, ValueError):
            cache[key] = _status(
                link, "UNVERIFIED", "qualification_original_unverified"
            )
    return cache[key]


def _qualifications(root, link, reg, forbidden):
    methods, limits, conditions = set(), set(), set()
    if link is None:
        return _status(), methods, limits, conditions
    cache = {}
    try:
        doc = _link_doc(root, link)
        ids = {c["id"] for c in reg["channels"]}
        if (
            not isinstance(doc, dict)
            or set(doc)
            != {"schema", "policy_sha256", "approved_by", "channels", "conditions"}
            or doc["schema"] != "simtrail.endurance-qualification/1"
            or doc["policy_sha256"] != endurance.policy_digest(reg)
            or not isinstance(doc["approved_by"], str)
            or not 1 <= len(doc["approved_by"]) <= 256
            or doc["approved_by"] != doc["approved_by"].strip()
            or not doc["approved_by"].isprintable()
            or not isinstance(doc["channels"], dict)
            or not doc["channels"].keys() <= ids
            or not isinstance(doc["conditions"], dict)
            or not doc["conditions"].keys() <= set(endurance.CONDITIONS)
        ):
            raise ValueError("qualification_context_mismatch")
        blocked = forbidden | {link["sha256"]}
        channels = {}
        for cid, obj in doc["channels"].items():
            if not isinstance(obj, dict) or set(obj) != {
                "method_evidence",
                "threshold_evidence",
            }:
                raise ValueError("invalid_channel_qualification")
            method = _proof(root, obj["method_evidence"], blocked, cache)
            threshold = _proof(root, obj["threshold_evidence"], blocked, cache)
            channels[cid] = {"method_evidence": method, "threshold_evidence": threshold}
            if method["status"] == "VERIFIED":
                methods.add(cid)
            if threshold["status"] == "VERIFIED":
                limits.add(cid)
        checked = {}
        for name in endurance.CONDITIONS:
            checked[name] = _proof(root, doc["conditions"].get(name), blocked, cache)
            if checked[name]["status"] == "VERIFIED":
                conditions.add(name)
        row = _status(link, "VERIFIED", "descriptor_matched")
        row.update(
            approved_by=doc["approved_by"], channels=channels, conditions=checked
        )
        if any(item["status"] == "UNVERIFIED" for item in cache.values()):
            row.update(status="UNVERIFIED", reason="qualification_original_unverified")
        return row, methods, limits, conditions
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, RecursionError):
        return (
            _status(link, "UNVERIFIED", "qualification_descriptor_unverified"),
            set(),
            set(),
            set(),
        )


def _start(reg, start, pin):
    fields = {
        "schema",
        "registration_sha256",
        "acquisition_id",
        "recorded_at",
        *endurance.IDENTITY,
        "boot_id",
        "start_ns",
        "first_seq",
    }
    if (
        not isinstance(start, dict)
        or set(start) not in (fields, fields | {"collector_config_sha256"})
        or start["schema"] != START_SCHEMA
        or start["registration_sha256"] != pin
        or any(start[k] != reg[k] for k in endurance.IDENTITY)
        or not _integer(start["start_ns"])
        or not _integer(start["first_seq"])
        or start["start_ns"] + reg["duration_ns"] > endurance.MAX_NS
        or start["recorded_at"] is not None
        and not _aware_time(start["recorded_at"])
        or start["boot_id"] is not None
        and (
            not isinstance(start["boot_id"], str)
            or not 1 <= len(start["boot_id"]) <= 256
            or start["boot_id"] != start["boot_id"].strip()
            or not start["boot_id"].strip()
            or not start["boot_id"].isprintable()
        )
        or not isinstance(start["acquisition_id"], str)
    ):
        raise ValueError("invalid_or_mismatched_start_receipt")
    if (
        "collector_config_sha256" in start
        and start["collector_config_sha256"] is not None
    ):
        _sha(start["collector_config_sha256"])
    uid = UUID(start["acquisition_id"])
    if uid.version != 4 or str(uid) != start["acquisition_id"]:
        raise ValueError("invalid_acquisition_id")


def _close(doc):
    fields = {
        "schema",
        "start",
        "raw",
        "format",
        "complete",
        "end_ns",
        "last_seq",
        "row_count",
        "ended_at",
    }
    if (
        not isinstance(doc, dict)
        or set(doc) not in (fields, fields | {"stop_reason"})
        or "stop_reason" in doc
        and doc["stop_reason"]
        not in (
            "planned_window_elapsed",
            "operator_interrupt",
            "raw_budget_exhausted",
            "boot_changed",
            "interrupted_recovery",
        )
        or doc["schema"] != ACQUISITION_SCHEMA
        or doc["format"] not in ("csv", "jsonl")
        or type(doc["complete"]) is not bool
        or any(
            doc[k] is not None and not _integer(doc[k])
            for k in ("end_ns", "last_seq", "row_count")
        )
        or doc["ended_at"] is not None
        and not _aware_time(doc["ended_at"])
    ):
        raise ValueError("invalid_closing_receipt")
    _reference(doc["start"])
    _reference(doc["raw"])


def _configuration(root, link, expected, forbidden):
    if link is None:
        return _status(), None
    try:
        _, raw = _read(root, link["ref"], link["sha256"])
        if not raw or link["sha256"] in forbidden:
            raise ValueError("Invalid collector configuration original.")
    except (ValueError, OSError, RuntimeError):
        return _status(
            link, "UNVERIFIED", "collector_configuration_original_unverified"
        ), None
    if expected != link["sha256"]:
        return _status(link, "UNVERIFIED", "collector_configuration_mismatch"), None
    verified = _status(link, "VERIFIED", "frozen_configuration_matched_start")
    try:
        doc = parse_input(raw)
    except (ValueError, RecursionError):
        return verified, None
    if isinstance(doc, dict):
        schema = doc.get("schema")
        if schema == "simtrail.endurance-inputs/1":
            return verified, raw
        # A generated verdict or an embedded live snapshot is not the collector's
        # source mapping. Unknown external mapping formats remain opaque originals.
        if schema in (
            endurance.REGISTRATION,
            endurance.REPORT,
            endurance.WINDOW,
            INDEX_SCHEMA,
            START_SCHEMA,
            ACQUISITION_SCHEMA,
            "simtrail.endurance-live/1",
            "simtrail.endurance-qualification/1",
        ):
            return _status(link, "UNVERIFIED", "not_a_collector_configuration"), None
    return verified, None


def _checked_utc_end(started, close, window, ticks, samples, reg):
    # The UTC timestamps were sampled separately from the acquisition timer. Use
    # them for cross-run ordering only when complete observed endpoints correlate.
    end = close["ended_at"]
    if (
        not started
        or not end
        or not close["complete"]
        or len(ticks) < 2
        or close["row_count"] != len(samples)
        or samples[0]["seq"] != window["first_seq"]
        or samples[-1]["seq"] != close["last_seq"]
        or close["end_ns"] is None
        or ticks[0] > window["start_ns"]
        or ticks[-1] != close["end_ns"]
        or ticks[-1] < window["start_ns"] + reg["duration_ns"]
    ):
        return None
    wall = datetime.fromisoformat(end) - datetime.fromisoformat(started)
    wall_ns = (
        (wall.days * 86400 + wall.seconds) * 1_000_000 + wall.microseconds
    ) * 1000
    actual = close["end_ns"] - window["start_ns"]
    spacing = min(b - a for a, b in itertools.pairwise(ticks))
    return (
        end
        if wall_ns > 0 and abs(wall_ns - actual) < min(spacing, reg["max_gap_ns"])
        else None
    )


def _assess(root, registration, reg_link, acq):
    reg = core_registration(registration)
    policy = endurance.plan_digest(reg)
    pin = reg_link["sha256"]
    ev = {
        "registration": _status(reg_link, "VERIFIED", "independently_pinned"),
        "start": _status(),
        "raw": _status(),
        "acquisition": _status(),
        "collector_config": _status(registration.get("collector_config")),
    }
    source_ok = False
    issues = set()
    window = None
    samples, breaks = [], []
    detail = {}
    raw_digest = started = ended = acq_id = None
    reported_end = stop_reason = None
    first = last = None
    forbidden = {pin}
    if acq is None:
        issues.add("missing_acquisition")
    else:
        try:
            forbidden.add(acq["sha256"])
            ev["acquisition"] = _status(acq, "UNVERIFIED", "invalid_closing_receipt")
            close = _link_doc(root, acq)
            _close(close)
            paths = (reg_link, acq, close["start"], close["raw"])
            if len({p["ref"].casefold() for p in paths}) != 4:
                raise ValueError("duplicate_evidence_ref")
            forbidden.update(p["sha256"] for p in paths)
            ev["acquisition"] = _status(acq, "VERIFIED", "receipt_matched")
            ev["start"] = _status(
                close["start"], "UNVERIFIED", "start_receipt_unverified"
            )
            start = _link_doc(root, close["start"])
            _start(reg, start, pin)
            ev["start"] = _status(close["start"], "VERIFIED", "start_matched")
            ev["collector_config"], native = _configuration(
                root,
                registration.get("collector_config"),
                start.get("collector_config_sha256"),
                forbidden,
            )
            native_map = None
            if native is not None:
                from .endurance_capture import _map

                try:
                    native_map = _map(native, reg)
                except (ValueError, TypeError):
                    ev["collector_config"] = _status(
                        registration["collector_config"],
                        "UNVERIFIED",
                        "invalid_collector_configuration",
                    )
            started = start["recorded_at"]
            reported_end = close["ended_at"]
            stop_reason = close.get("stop_reason")
            acq_id = start["acquisition_id"]
            window = {
                "schema": endurance.WINDOW,
                **{
                    k: start[k]
                    for k in (*endurance.IDENTITY, "boot_id", "start_ns", "first_seq")
                },
                "registration_sha256": policy,
                **{k: close[k] for k in ("end_ns", "last_seq", "complete")},
            }
            ev["raw"] = _status(close["raw"], "UNVERIFIED", "raw_source_unverified")
            samples, breaks, parse_issues, foreign, detail = _raw_rows(
                root, close["raw"], close["format"], reg, start, native_map
            )
            issues.update(parse_issues)
            source_ok = not foreign
            raw_digest = close["raw"]["sha256"]
            ev["raw"] = _status(
                close["raw"],
                "VERIFIED" if source_ok else "UNVERIFIED",
                "raw_bytes_matched" if source_ok else "foreign_sample_identity",
            )
            if (
                close["row_count"] is not None
                and close["row_count"] != detail["line_count"]
            ):
                issues.add("closing_row_count_mismatch")
            if close["complete"] and any(
                close[k] is None
                for k in ("end_ns", "ended_at", "last_seq", "row_count")
            ):
                issues.add("incomplete_closing_receipt")
            if started is None:
                issues.add("unknown_acquisition_utc")
            if (
                reported_end is not None
                and started is not None
                and datetime.fromisoformat(reported_end)
                < datetime.fromisoformat(started)
            ):
                issues.add("inconsistent_wall_clock")
                ended = None
            ticks = [r["t_ns"] for r in samples]
            if (
                source_ok
                and ticks
                and start["boot_id"]
                and all(r["boot_id"] == start["boot_id"] for r in samples)
                and all(_integer(t) for t in ticks)
                and all(a < b for a, b in itertools.pairwise(ticks))
            ):
                first, last = ticks[0], ticks[-1]
                ended = _checked_utc_end(started, close, window, ticks, samples, reg)
        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
            KeyError,
            csv.Error,
            RecursionError,
        ) as exc:
            if str(exc) in {
                "raw_sha256_mismatch",
                "raw_sample_limit",
                "raw_line_size_limit",
                "raw_size_limit",
                "invalid_csv_header",
                "invalid_acquisition_id",
                "duplicate_evidence_ref",
                "invalid_closing_receipt",
                "invalid_or_mismatched_start_receipt",
            }:
                issues.add(str(exc))
            else:
                issues.add("source_document_unavailable")
            source_ok = False
            samples, breaks = [], []
    qual, methods, limits, conditions = _qualifications(
        root, registration.get("qualification"), reg, forbidden
    )
    ev["qualification"] = qual
    if (
        reg["source"] == "hardware" or registration.get("collector_config") is not None
    ) and ev["collector_config"]["status"] != "VERIFIED":
        issues.add("collector_configuration_unverified")
        methods = set()
    if qual["status"] == "UNVERIFIED":
        issues.add("qualification_original_unverified")
    report = endurance.evaluate(
        reg,
        window,
        samples,
        expected_registration_sha256=policy,
        qualified_channels=methods,
        approved_thresholds=limits,
        qualified_conditions=conditions,
        source_integrity=source_ok,
        input_issues=sorted(issues),
        break_before=breaks,
    )
    return {
        **report,
        "registration_sha256": pin,
        "core_registration_sha256": policy,
        "station_policy_sha256": station_policy_digest(registration),
        "evidence": ev,
        "evidence_integrity": "UNVERIFIED"
        if any(r["status"] == "UNVERIFIED" for r in ev.values())
        else "VERIFIED",
        "acquisition_sha256": acq["sha256"] if acq else None,
        "acquisition_id": acq_id,
        "raw_sha256": raw_digest,
        "recorded_at": started,
        "started_at": started,
        "ended_at": ended,
        "reported_ended_at": reported_end,
        "stop_reason": stop_reason,
        "first_sample_ns": first,
        "last_sample_ns": last,
        "raw_input": detail,
    }


def build_endurance(
    registration_ref,
    acquisition_ref,
    *,
    expected_registration_sha256,
    evidence_root,
    run_id,
):
    root = _root(evidence_root)
    reg_link, raw = _read(root, registration_ref, _sha(expected_registration_sha256))
    reg = parse_input(raw)
    checked = core_registration(reg)
    if checked["run_id"] != run_id:
        raise ValueError("Registration differs from requested run.")
    acq = None
    if acquisition_ref is not None:
        acq, _ = _read(root, acquisition_ref)
        if acq["ref"].casefold() == reg_link["ref"].casefold():
            raise ValueError("Use separate registration and acquisition records.")
    index = {
        "schema": INDEX_SCHEMA,
        "run_id": run_id,
        "registration": reg_link,
        "acquisition": acq,
    }
    return index, _assess(root, reg, reg_link, acq)


def replay_endurance(
    index_ref,
    *,
    expected_index_sha256,
    evidence_root,
    expected_registration_sha256=None,
):
    root = _root(evidence_root)
    _, raw = _read(root, index_ref, _sha(expected_index_sha256))
    obj = parse_input(raw)
    if (
        not isinstance(obj, dict)
        or set(obj) != {"schema", "run_id", "registration", "acquisition"}
        or obj["schema"] != INDEX_SCHEMA
    ):
        raise ValueError("Invalid endurance evidence index.")
    reg_link = _reference(obj["registration"])
    if (
        expected_registration_sha256 is not None
        and _sha(expected_registration_sha256) != reg_link["sha256"]
    ):
        raise ValueError("Registration differs from independent digest.")
    acq = obj["acquisition"]
    if acq is not None:
        _reference(acq)
    refs = [reg_link["ref"], _file_ref(index_ref)] + ([acq["ref"]] if acq else [])
    if len({r.casefold() for r in refs}) != len(refs):
        raise ValueError("Use distinct index and input records.")
    reg = _link_doc(root, reg_link)
    if core_registration(reg)["run_id"] != obj["run_id"]:
        raise ValueError("Index does not match the registered run.")
    return _assess(root, reg, reg_link, acq)
