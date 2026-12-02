"""Replay source-backed, isolated static-weighing placements without opening hardware."""

import csv
import hashlib
import io
import re
from datetime import datetime
from fractions import Fraction
from uuid import UUID

from . import weighing
from .dimensional_evidence import _artifact, _checked
from .inspection import _aware_time, _digest
from .intake import parse_input
from .reader_batch_evidence import _digest as _sha
from .reader_batch_evidence import _file_ref, _read, _reference, _root

INDEX_SCHEMA = "simtrail.weighing-evidence/1"
ACQUISITION_SCHEMA = "simtrail.weighing-acquisition/1"
STATE = ("pose_id", "payload_id", "battery_id")
CONDITIONS = ("rigid_platform", "level", "static", "no_external_load")
PHASES = ("tare", "loaded", "zero_after")
CSV_FIELDS = (
    "acquisition_id",
    "run_id",
    "unit_id",
    "setup_id",
    "phase",
    "support_id",
    "instrument_id",
    "t_ns",
    "value",
    "unit",
)
EXTRAS = {*STATE, "min_setups", "instruments", "qualification", "max_phase_span_ns"}


def _text(s):
    return (
        isinstance(s, str) and 0 < len(s) <= 256 and s == s.strip() and s.isprintable()
    )


def csv_header():
    return list(CSV_FIELDS)


def core_registration(reg):
    if not isinstance(reg, dict) or reg.get("schema") != weighing.REGISTRATION:
        raise ValueError("Expected a static weighing registration.")
    return weighing.validate_registration(
        {k: v for k, v in reg.items() if k not in EXTRAS}
    )


def validate_registration(reg):
    core = core_registration(reg)
    if (
        not {*STATE, "min_setups", "instruments", "qualification"} <= reg.keys()
        or any(reg[k] is not None and not _text(reg[k]) for k in STATE)
        or type(reg["min_setups"]) is not int
        or not 1 <= reg["min_setups"] <= 32
        or not isinstance(reg["instruments"], dict)
        or set(reg["instruments"]) != {p["id"] for p in core["supports"]}
    ):
        raise ValueError(
            "Freeze each scale input, placement count and operating state."
        )
    instruments = [v for v in reg["instruments"].values() if v is not None]
    if not all(_text(i) for i in instruments) or len(set(instruments)) != len(
        instruments
    ):
        raise ValueError(
            "Scale serial and input channel together must identify each independent support."
        )
    span = reg.get("max_phase_span_ns")
    if span is not None and (type(span) is not int or not 0 <= span < 2**63):
        raise ValueError(
            "Phase span must be an approved nonnegative integer in ns, or null."
        )
    if reg["qualification"] is not None:
        _reference(reg["qualification"])
    return {**core, **{k: reg.get(k) for k in EXTRAS}}


def method_policy_digest(reg):
    checked = validate_registration(reg)
    return _digest(
        {
            k: v
            for k, v in checked.items()
            if k not in ("unit_id", "run_id", "qualification")
        }
    )


def station_policy_digest(reg):
    return _digest(
        {k: v for k, v in validate_registration(reg).items() if k != "run_id"}
    )


def _doc(root, link):
    _reference(link)
    return parse_input(_read(root, link["ref"], link["sha256"])[1])


def _row(link=None, status="MISSING", reason="not_provided"):
    return {**(link or {}), "status": status, "reason": reason}


def _qualifications(root, reg, forbidden):
    metadata = {}
    coordinates = _row()
    method = _row()
    calibrations = {k: _row() for k in reg["instruments"]}
    approvals = {k: _row() for k in reg["criteria"]}

    def check(link):
        nonlocal coordinates, method
        doc = _doc(root, link)
        fields = {
            "schema",
            "method_policy_sha256",
            "approved_by",
            "coordinates",
            "calibrations",
            "criteria",
            "footprint_method",
        }
        if (
            not isinstance(doc, dict)
            or set(doc) != fields
            or doc["schema"] != "simtrail.weighing-qualification/1"
            or doc["method_policy_sha256"] != method_policy_digest(reg)
            or not _text(doc["approved_by"])
            or not isinstance(doc["calibrations"], dict)
            or not doc["calibrations"].keys() <= calibrations.keys()
            or not isinstance(doc["criteria"], dict)
            or not doc["criteria"].keys() <= approvals.keys()
        ):
            raise ValueError(
                "Qualification differs from the registered weighing method."
            )

        def original(ref):
            return _checked(
                ref, lambda f: _artifact(root, f, forbidden | {link["sha256"]})
            )

        coordinates = original(doc["coordinates"])
        method = original(doc["footprint_method"])
        for k, raw in doc["calibrations"].items():
            if raw is None:
                continue
            if (
                not isinstance(raw, dict)
                or set(raw)
                != {"instrument_id", "valid_from", "valid_until", "certificate"}
                or raw["instrument_id"] != reg["instruments"][k]
                or not _text(raw["instrument_id"])
                or not _aware_time(raw["valid_from"])
                or not _aware_time(raw["valid_until"])
            ):
                calibrations[k] = _row(
                    None, "UNVERIFIED", "invalid_instrument_calibration"
                )
                continue
            entry = original(raw["certificate"])
            lo, hi = (
                datetime.fromisoformat(raw[x]) for x in ("valid_from", "valid_until")
            )
            if lo > hi:
                entry.update(status="UNVERIFIED", reason="calibration_outside_validity")
            entry.update(
                instrument_id=raw["instrument_id"],
                valid_from=raw["valid_from"],
                valid_until=raw["valid_until"],
            )
            calibrations[k] = entry
        for name in doc["criteria"]:
            approvals[name] = original(doc["criteria"][name])
        metadata["approved_by"] = doc["approved_by"]

    qualification = _checked(reg.get("qualification"), check)
    return {
        **qualification,
        **metadata,
        "coordinates": coordinates,
        "footprint_method": method,
        "calibrations": calibrations,
        "criteria": approvals,
    }


def _integer_text(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"-?(?:0|[1-9][0-9]{0,18})", value):
        return int(value)
    raise ValueError("Expected an integer coordinate or time.")


def _milligrams(value, unit):
    if value is None or value == "":
        return None
    if type(value) is int:
        value = str(value)
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,9})?", value)
        or unit not in ("mg", "g", "kg")
    ):
        raise ValueError("Unrecognized reading or unit.")
    exact = Fraction(value) * {"mg": 1, "g": 1000, "kg": 1_000_000}[unit]
    if exact.denominator != 1 or abs(exact) >= 2**63:
        raise ValueError("Reading is outside the exact milligram range.")
    return int(exact)


def _entry_readings(root, raw_link, reg, capture):
    from .weighing_entry_data import entry_rows, verify_issued_worksheet

    entry = _doc(root, raw_link)
    rows = entry_rows(entry, reg, pin=capture["registration_sha256"], capture=capture)
    if "issued_worksheet" not in capture:
        return rows, None

    def verify(link):
        verify_issued_worksheet(
            _doc(root, link), entry["worksheet"], expected_setups=reg["min_setups"]
        )

    return rows, _checked(capture["issued_worksheet"], verify)


def _raw(root, link, fmt):
    _, raw = _read(root, link["ref"], link["sha256"])
    if fmt == "json":
        rows = parse_input(raw)
        if not isinstance(rows, list):
            raise ValueError("Expected an array of original readings.")
    else:
        lines = io.BytesIO(raw)
        fields = next(csv.reader([lines.readline().decode("utf-8-sig")], strict=True))
        if len(fields) != len(CSV_FIELDS) or set(fields) != set(CSV_FIELDS):
            raise ValueError("Unexpected CSV fields.")
        rows = []
        for line in lines:
            if len(rows) >= 10000:
                raise ValueError("Too many weighing observations.")
            try:
                parts = next(csv.reader([line.decode("utf-8")], strict=True))
                rows.append(
                    dict(zip(fields, parts)) if len(fields) == len(parts) else None
                )
            except (ValueError, csv.Error, StopIteration):
                rows.append(
                    None
                )  # Keep independently readable lines; prevent a clean verdict.
    if len(rows) > 10000:
        raise ValueError("Too many weighing observations.")
    return rows


def _measurement_rows(reg, cap, rows):
    setups = {
        r["setup_id"]: {"phases": {}, "raw_readings": [], "issues": set()}
        for r in cap["setups"]
    }
    global_issues = set()
    known = set(reg["instruments"])
    for row in rows:
        if (
            not isinstance(row, dict)
            or set(row) != set(CSV_FIELDS)
            or any(row[k] != cap[k] for k in ("unit_id", "run_id", "acquisition_id"))
        ):
            global_issues.add("foreign_or_malformed_reading")
            continue
        sid = row["setup_id"]
        if not _text(sid) or sid not in setups:
            global_issues.add("unregistered_setup")
            continue
        s = setups[sid]
        s["raw_readings"].append(row)
        support = row["support_id"]
        phase = row["phase"]
        if not _text(support) or support not in known or phase not in PHASES:
            s["issues"].add("unknown_support_or_phase")
            continue
        key = (support, phase)
        if key in s["phases"]:
            s["issues"].add("duplicate_support_phase")
            s["phases"][key] = (None, None, None)
            continue
        s["phases"][key] = (None, None, None)
        if (
            reg["instruments"][support] is None
            or row["instrument_id"] != reg["instruments"][support]
        ):
            s["issues"].add("instrument_mismatch")
            continue
        try:
            value = _milligrams(row["value"], row["unit"])
        except (ValueError, TypeError):
            s["issues"].add("invalid_reading_or_unit")
            value = None
        try:
            tick = _integer_text(row["t_ns"])
            if not 0 <= tick < 2**63:
                raise ValueError
        except ValueError:
            s["issues"].add("missing_or_invalid_timestamp")
            tick = None
        s["phases"][key] = (value, tick, row["unit"])
    for s in setups.values():
        phases = s["phases"]
        readings = []
        spans = {}
        windows = []
        for support in reg["instruments"]:
            row = {"support_id": support}
            units = set()
            for phase in PHASES:
                val, _, unit = phases.get((support, phase), (None, None, None))
                row[phase + "_mg"] = val
                if val is None:
                    s["issues"].add("missing_phase_reading")
                else:
                    units.add(unit)
            if len(units) > 1:
                s["issues"].add("display_unit_changed")
            readings.append(row)
        for phase in PHASES:
            ticks = [
                tick
                for (support, p), (v, tick, _) in phases.items()
                if p == phase and tick is not None and v is not None
            ]
            complete = bool(known) and len(ticks) == len(known)
            spans[phase] = max(ticks) - min(ticks) if complete else None
            if complete:
                windows.append((min(ticks), max(ticks)))
                if (
                    reg.get("max_phase_span_ns") is None
                    or spans[phase] > reg["max_phase_span_ns"]
                ):
                    s["issues"].add("phase_span_unapproved_or_exceeded")
        if len(windows) != 3 or any(
            windows[i][1] >= windows[i + 1][0] for i in range(len(windows) - 1)
        ):
            s["issues"].add("unverified_phase_order")
        s.update(
            readings=readings,
            spans=spans,
            window=(min(a for a, _ in windows), max(b for _, b in windows))
            if windows
            else None,
        )
    timed = sorted((s["window"], sid) for sid, s in setups.items() if s["window"])
    for i, ((a, b), sid) in enumerate(timed):
        for (c, _), other in timed[i + 1 :]:
            if c > b:
                break
            setups[sid]["issues"].add("overlapping_placements")
            setups[other]["issues"].add("overlapping_placements")
    return setups, global_issues


def setup_binding(reg, pin, cap, sid):
    """The acquisition and fixture identity to retain with each placement attachment."""
    return {
        "registration_sha256": pin,
        "acquisition_id": cap["acquisition_id"],
        "setup_id": sid,
        **{k: reg[k] for k in ("unit_id", "run_id", "frame_id", *STATE)},
    }


def _conditions(root, link, binding, forbidden):
    verified = set()
    items = {key: _row() for key in CONDITIONS}

    def check(frozen):
        doc = _doc(root, frozen)
        if (
            not isinstance(doc, dict)
            or set(doc) != {"schema", *binding, "checks"}
            or doc["schema"] != "simtrail.weighing-conditions/1"
            or any(doc[k] != v for k, v in binding.items())
            or not isinstance(doc["checks"], dict)
            or not doc["checks"].keys() <= set(CONDITIONS)
        ):
            raise ValueError(
                "Operating condition record belongs to another setup or configuration."
            )
        for key, c in doc["checks"].items():
            if c is None:
                continue
            if (
                not isinstance(c, dict)
                or set(c) != {"observed", "artifact"}
                or type(c["observed"]) is not bool
            ):
                items[key] = _row(None, "UNVERIFIED", "invalid_condition_attestation")
                continue
            evidence = _checked(
                c["artifact"],
                lambda f: _artifact(root, f, forbidden | {frozen["sha256"]}),
            )
            items[key] = {**evidence, "observed": c["observed"]}
            if c["observed"] and evidence["status"] == "VERIFIED":
                verified.add(key)

    row = _checked(link, check)
    return {**row, "checks": items}, verified


def _parse_vertices(raw, link, context):
    """Read an ordered micrometre contour from the pinned contact-coordinate export."""
    if link["ref"].lower().endswith(".csv"):
        reader = csv.DictReader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or set(fields) not in (
            {"x_um", "y_um"},
            {"acquisition_id", "setup_id", "x_um", "y_um"},
        ):
            raise ValueError("Unsupported contact-coordinate columns.")
        rows = list(reader)
        if len(rows) > 1024 or any(
            set(row) != set(fields)
            or any(
                row[k] != context[k]
                for k in ("acquisition_id", "setup_id")
                if k in fields
            )
            for row in rows
        ):
            raise ValueError("Footprint vertices belong to another acquisition.")
        return [[_integer_text(r["x_um"]), _integer_text(r["y_um"])] for r in rows]
    obj = parse_input(raw)
    if (
        not isinstance(obj, dict)
        or set(obj)
        != {"schema", "acquisition_id", "setup_id", "frame_id", "vertices_um"}
        or obj["schema"] != "simtrail.weighing-contact-vertices/1"
        or any(obj[k] != context[k] for k in ("acquisition_id", "setup_id", "frame_id"))
    ):
        raise ValueError("Supply a measured contact-coordinate CSV or JSON export.")
    return obj["vertices_um"]


def decode_vertices(raw, link, context):
    """Decode the original ordered contour; geometry and its uncertainty are evaluated separately."""
    _reference(link)
    if (
        not isinstance(raw, bytes)
        or not 0 < len(raw) <= 2_000_000
        or hashlib.sha256(raw).hexdigest() != link["sha256"]
    ):
        raise ValueError(
            "Contact source differs from its selected digest or size limit."
        )
    try:
        vertices = _parse_vertices(raw, link, context)
    except (csv.Error, TypeError, KeyError, RecursionError) as exc:
        raise ValueError("Invalid original contact-coordinate export.") from exc
    if (
        not isinstance(vertices, list)
        or not 3 <= len(vertices) <= 65
        or len(vertices) == 65
        and vertices[0] != vertices[-1]
        or any(
            not isinstance(p, list) or len(p) != 2 or any(type(n) is not int for n in p)
            for p in vertices
        )
    ):
        raise ValueError(
            "Use 3–64 ordered micrometre vertices with at most one repeated closing point."
        )
    return vertices


def _foot(root, link, binding, qual, forbidden):
    footprint = None

    def check(frozen):
        nonlocal footprint
        doc = _doc(root, frozen)
        fields = {
            "schema",
            *binding,
            "kind",
            "method",
            "vertices_um",
            "vertex_error_um",
            "artifact",
        }
        if (
            not isinstance(doc, dict)
            or set(doc) not in (fields, fields | {"method_sha256"})
            or doc["schema"] != "simtrail.weighing-footprint/1"
            or any(doc[k] != v for k, v in binding.items())
            or doc["kind"] not in ("measured", "cad-reference")
            or not _text(doc["method"])
        ):
            raise ValueError(
                "Contact evidence does not match this frame, part state or placement."
            )
        footprint = {
            k: doc[k] for k in ("kind", "frame_id", "vertices_um", "vertex_error_um")
        }
        if doc["kind"] == "cad-reference":
            src = _checked(
                doc["artifact"],
                lambda f: _artifact(root, f, forbidden | {frozen["sha256"]}),
            )
            return {
                "artifact": src,
                "eligible": False,
                "reason": "cad_reference_only",
                "status": src["status"],
            }
        artifact = doc["artifact"]
        if artifact is None:
            return {
                "status": "MISSING",
                "reason": "missing_contact_export",
                "eligible": False,
            }
        _reference(artifact)
        if artifact["sha256"] in forbidden | {frozen["sha256"]}:
            raise ValueError("Contact footprint needs an independent source.")
        _, raw = _read(root, artifact["ref"], artifact["sha256"])
        vertices = decode_vertices(raw, artifact, binding)
        if _digest(vertices) != _digest(doc["vertices_um"]):
            raise ValueError("Footprint coordinates differ from their original export.")
        ok = (
            qual["footprint_method"]["status"] == "VERIFIED"
            and doc.get("method_sha256") == qual["footprint_method"]["sha256"]
        )
        if (
            qual["footprint_method"]["status"] == "VERIFIED"
            and doc.get("method_sha256") is not None
            and doc["method_sha256"] != qual["footprint_method"]["sha256"]
        ):
            return {
                "status": "UNVERIFIED",
                "eligible": False,
                "reason": "footprint_method_mismatch",
                "artifact": artifact,
            }
        return {
            "artifact": artifact,
            "method": doc["method"],
            "eligible": ok,
            "reason": "source_vertices_matched"
            if ok
            else "footprint_method_unapproved",
        }

    row = _checked(link, check)
    return row, footprint


def _parse_capture(root, link, reg, pin):
    doc = _doc(root, link)
    fields = {
        "schema",
        "registration_sha256",
        "acquisition_id",
        *weighing.IDENTITY,
        *STATE,
        "operator_id",
        "recorded_at",
        "format",
        "raw",
        "setups",
    }
    if (
        not isinstance(doc, dict)
        or not fields
        <= doc.keys()
        <= fields | {"recording_method", "import_provenance", "issued_worksheet"}
        or "recording_method" in doc
        and doc["recording_method"]
        not in ("operator_transcription", "instrument_export")
        or doc["schema"] != ACQUISITION_SCHEMA
        or doc["registration_sha256"] != pin
        or any(doc[k] != reg[k] for k in (*weighing.IDENTITY, *STATE))
        or not _text(doc["operator_id"])
        or not _aware_time(doc["recorded_at"])
        or doc["format"] not in ("csv", "json", "entry-json")
        or doc["format"] == "entry-json"
        and doc.get("recording_method") != "operator_transcription"
        or not isinstance(doc["setups"], list)
        or len(doc["setups"]) > 32
        or not _text(doc["acquisition_id"])
    ):
        raise ValueError(
            "Capture does not match the registered assembly, pose or weighing session."
        )
    if "issued_worksheet" in doc:
        if doc["format"] != "entry-json":
            raise ValueError(
                "Only an entry-json acquisition can reference an issued worksheet."
            )
        _reference(doc["issued_worksheet"])
    if "import_provenance" in doc:
        from .weighing_import import IMPORT_SCHEMA

        p = doc["import_provenance"]
        if (
            doc["format"] != "json"
            or doc.get("recording_method") != "instrument_export"
            or not isinstance(p, dict)
            or set(p) != {"schema", "source", "mapping"}
            or p["schema"] != IMPORT_SCHEMA
        ):
            raise ValueError(
                "CSV replay needs the original source, mapping and canonical JSON acquisition."
            )
        _reference(p["source"])
        _reference(p["mapping"])
    uid = UUID(doc["acquisition_id"])
    if uid.version != 4 or str(uid) != doc["acquisition_id"]:
        raise ValueError("Use the acquisition's original UUID4.")
    _reference(doc["raw"])
    ids = set()
    for s in doc["setups"]:
        if (
            not isinstance(s, dict)
            or set(s) != {"setup_id", "placement", "conditions", "footprint"}
            or not _text(s["setup_id"])
            or s["setup_id"].casefold() in ids
        ):
            raise ValueError("Invalid or duplicate placement ID.")
        ids.add(s["setup_id"].casefold())
        for k in ("placement", "conditions", "footprint"):
            if s[k] is not None:
                _reference(s[k])
    return doc


def _calibration_at_setup(certificates, started, window):
    def relative_ns(stamp):
        dt = datetime.fromisoformat(stamp) - started
        return ((dt.days * 86400 + dt.seconds) * 1_000_000 + dt.microseconds) * 1000

    result = {}
    for key, certificate in certificates.items():
        if certificate["status"] != "VERIFIED":
            result[key] = {
                "status": certificate["status"],
                "reason": certificate["reason"],
            }
        elif started is None or window is None:
            result[key] = _row(None, "MISSING", "measurement_times_unavailable")
        elif relative_ns(certificate["valid_from"]) <= window[0] and window[
            1
        ] <= relative_ns(certificate["valid_until"]):
            result[key] = _row(None, "VERIFIED", "calibration_covers_placement")
        else:
            result[key] = _row(
                None, "UNVERIFIED", "calibration_outside_measurement_period"
            )
    return result


def _integrity(rows):
    return (
        "UNVERIFIED" if any(r["status"] == "UNVERIFIED" for r in rows) else "VERIFIED"
    )


def _replay_csv(root, reg, cap, blocked):
    from .weighing_import import import_csv

    prov = cap["import_provenance"]
    result = {
        "source": prov["source"],
        "mapping": prov["mapping"],
        "status": "UNVERIFIED",
        "reason": "instrument_csv_sources_unavailable",
    }
    try:
        if any(prov[k]["sha256"] in blocked for k in ("source", "mapping")):
            raise ValueError("CSV imports require distinct original input files.")
        mapped = import_csv(
            prov["source"],
            prov["mapping"],
            evidence_root=root,
            registration=reg,
            acquisition_id=cap["acquisition_id"],
            setup_ids=[s["setup_id"] for s in cap["setups"]],
        )
        result.update(
            mapping_status=mapped["status"],
            coverage=mapped["coverage"],
            diagnostics=mapped["diagnostics"],
            diagnostic_count=mapped["diagnostic_count"],
            diagnostics_truncated=mapped["diagnostics_truncated"],
            context_fields=mapped["context_fields"],
            shared_time_evidence=mapped["shared_time_evidence"],
            unused_columns=mapped["unused_columns"],
            canonical_sha256=mapped["canonical_sha256"],
        )
        if mapped["canonical_sha256"] != cap["raw"]["sha256"]:
            result["reason"] = "derived_readings_differ_from_export"
        else:
            result.update(status="VERIFIED", reason="replayed_csv_export")
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        OverflowError,
        RuntimeError,
        csv.Error,
    ):
        pass
    return result


def _assess(root, reg, reg_link, acq):
    core = core_registration(reg)
    core_pin = weighing.plan_digest(core)
    pin = reg_link["sha256"]
    evidence = {
        "registration": _row(reg_link, "VERIFIED", "registration_pinned"),
        "acquisition": _row(),
        "raw": _row(),
    }
    cap = None
    raw_sha = None
    observations = {}
    problems = set()
    blocked = {pin}
    if acq is not None:
        blocked.add(acq["sha256"])
        evidence["acquisition"] = _row(
            acq, "UNVERIFIED", "capture_mismatch_or_unavailable"
        )
        try:
            cap = _parse_capture(root, acq, reg, pin)
            evidence["acquisition"] = _row(acq, "VERIFIED", "capture_identity_matched")
            raw_link = cap["raw"]
            evidence["raw"] = _row(raw_link, "UNVERIFIED", "raw_source_unverified")
            if raw_link["sha256"] in blocked:
                raise ValueError("Use a separate original measurement export.")
            blocked.add(raw_link["sha256"])
            if cap["format"] == "entry-json":
                if "issued_worksheet" in cap:
                    evidence["issued_worksheet"] = _row(
                        cap["issued_worksheet"],
                        "UNVERIFIED",
                        "issued_worksheet_unverified",
                    )
                    blocked.add(cap["issued_worksheet"]["sha256"])
                rows, issued = _entry_readings(root, raw_link, reg, cap)
                if issued is not None:
                    evidence["issued_worksheet"] = issued
            else:
                rows = _raw(root, raw_link, cap["format"])
            observations, problems = _measurement_rows(reg, cap, rows)
            raw_sha = raw_link["sha256"]
            evidence["raw"] = _row(
                raw_link,
                "UNVERIFIED" if problems else "VERIFIED",
                "foreign_or_undeclared_rows"
                if problems
                else "original_readings_matched",
            )
        except (
            KeyError,
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
            OverflowError,
            csv.Error,
        ):
            problems.add("unverified_acquisition")
    if evidence.get("issued_worksheet", {}).get("status") == "UNVERIFIED":
        problems.add("issued_worksheet_unverified")
    imported = None
    if cap is not None and "import_provenance" in cap:
        imported = _replay_csv(root, reg, cap, blocked)
        evidence["instrument_import"] = imported
        blocked.update(imported[k]["sha256"] for k in ("source", "mapping"))
        if imported["status"] != "VERIFIED":
            problems.add(imported["reason"])
            evidence["raw"].update(status="UNVERIFIED", reason=imported["reason"])
        elif imported["mapping_status"] != "MAPPED":
            problems.add("incomplete_instrument_mapping")
    when = datetime.fromisoformat(cap["recorded_at"]) if cap else None
    q = _qualifications(root, reg, blocked)
    evidence["qualification"] = q
    blocked.update(
        r["sha256"]
        for r in (
            q,
            q["coordinates"],
            q["footprint_method"],
            *q["calibrations"].values(),
            *q["criteria"].values(),
        )
        if r.get("sha256")
    )
    setup_rows = []
    images = {}
    contacts = {}
    if cap:
        for src in cap["setups"]:
            sid = src["setup_id"]
            data = observations.get(
                sid,
                {
                    "readings": [],
                    "raw_readings": [],
                    "issues": {"no_readings"},
                    "spans": {},
                    "window": None,
                },
            )
            ctx = setup_binding(reg, pin, cap, sid)
            placement = _checked(
                src["placement"], lambda f: _artifact(root, f, blocked, image=True)
            )
            extra = blocked | (
                {placement["sha256"]} if "sha256" in placement else set()
            )
            cond, flags = _conditions(root, src["conditions"], ctx, extra)
            if not all(reg[k] for k in STATE):
                flags.clear()
            if (
                not data["issues"]
                and not problems
                and placement["status"] == "VERIFIED"
            ):
                flags.add("phase_sequence")
            original_conditions = {
                c["sha256"] for c in cond["checks"].values() if c.get("sha256")
            }
            foot, polygon = _foot(
                root, src["footprint"], ctx, q, extra | original_conditions
            )
            row = {
                "setup_id": sid,
                "evidence": {
                    "placement": placement,
                    "conditions": cond,
                    "footprint": foot,
                },
                "raw_readings": data["raw_readings"],
                "phase_spans_ns": data["spans"],
                "issues": sorted(data["issues"] | problems),
            }
            if placement["status"] == "VERIFIED":
                images.setdefault(placement["pixel_sha256"], []).append(sid)
            if foot.get("eligible"):
                contacts.setdefault(foot["artifact"]["sha256"], []).append(sid)
            intervals = _calibration_at_setup(q["calibrations"], when, data["window"])
            row["calibration_at_setup"] = intervals
            scales = {key for key, c in intervals.items() if c["status"] == "VERIFIED"}
            cc = {
                **weighing.template(core),
                "readings": data["readings"],
                "footprint": polygon,
            }
            row["report"] = weighing.evaluate(
                core,
                cc,
                expected_registration_sha256=core_pin,
                verified_conditions=flags,
                calibrated_supports=scales,
                coordinates_verified=q["coordinates"]["status"] == "VERIFIED",
                footprint_verified=bool(foot.get("eligible")),
                approved_criteria={
                    k for k, a in q["criteria"].items() if a["status"] == "VERIFIED"
                },
            )
            setup_rows.append(row)
    dup = {sid for ids in images.values() if len(ids) > 1 for sid in ids}
    dup_contact = {sid for ids in contacts.values() if len(ids) > 1 for sid in ids}
    for row in setup_rows:
        photographic = row["setup_id"] in dup
        contour = row["setup_id"] in dup_contact
        if photographic:
            row["issues"].append("reused_placement_pixels")
            row["evidence"]["placement"].update(
                status="UNVERIFIED", reason="reused_placement_pixels"
            )
        if contour:
            row["issues"].append("reused_contact_export")
            row["evidence"]["footprint"].update(
                status="UNVERIFIED", eligible=False, reason="reused_contact_export"
            )
        if photographic or contour:
            individual = row["report"]
            for name, finding in individual["criteria"].items():
                if photographic or (contour and name == "margin_um"):
                    finding.update(
                        status="INCONCLUSIVE",
                        reason="reused_placement_pixels"
                        if photographic
                        else "reused_contact_export",
                    )
            outcomes = {
                f["status"]
                for f in individual["criteria"].values()
                if f["use"] == "required"
            }
            individual["status"] = (
                "FAIL"
                if "FAIL" in outcomes
                else "PASS"
                if outcomes == {"PASS"}
                else "INCONCLUSIVE"
            )
            individual["physical_status"] = (
                individual["status"] if reg["source"] == "hardware" else "INCONCLUSIVE"
            )
    criteria = {}
    for metric, rule in reg["criteria"].items():
        sources = [
            evidence["acquisition"],
            evidence["raw"],
            q,
            *q["calibrations"].values(),
            q["criteria"][metric],
        ]
        if "issued_worksheet" in evidence:
            sources.append(evidence["issued_worksheet"])
        if metric != "mass_mg":
            sources.append(q["coordinates"])
        if metric == "margin_um":
            sources.append(q["footprint_method"])
        states = []
        for row in setup_rows:
            ev = row["evidence"]
            sources.extend(
                [
                    ev["placement"],
                    ev["conditions"],
                    *ev["conditions"]["checks"].values(),
                    *row["calibration_at_setup"].values(),
                ]
            )
            if metric == "margin_um":
                sources.append(ev["footprint"])
            state = row["report"]["criteria"][metric]["status"]
            states.append(state)
        integrity = _integrity(sources)
        if (
            integrity == "VERIFIED"
            and len(states) >= reg["min_setups"]
            and len(set(states)) == 1
            and states[0] in ("PASS", "FAIL")
        ):
            status, reason = states[0], "repeated_placement_agreement"
        else:
            status = "INCONCLUSIVE"
            reason = (
                "source_integrity_failure"
                if integrity == "UNVERIFIED"
                else "insufficient_placements"
                if len(states) < reg["min_setups"]
                else "placement_disagreement_or_missing_evidence"
            )
        criteria[metric] = {
            **rule,
            "status": status,
            "physical_status": status
            if core["source"] == "hardware"
            else "INCONCLUSIVE",
            "evidence_integrity": integrity,
            "reason": reason,
            "setup_statuses": {
                row["setup_id"]: st for row, st in zip(setup_rows, states)
            },
            "eligible_setups": sum(s in ("PASS", "FAIL") for s in states),
            "min_setups": reg["min_setups"],
        }
    required = {r["status"] for r in criteria.values() if r["use"] == "required"}
    status = (
        "FAIL"
        if "FAIL" in required
        else "PASS"
        if required == {"PASS"}
        else "INCONCLUSIVE"
    )
    return {
        "schema": "simtrail.weighing-report/1",
        **{k: reg[k] for k in (*weighing.IDENTITY, *STATE)},
        "scope": "static_weighing",
        "registration_sha256": pin,
        "core_registration_sha256": core_pin,
        "station_policy_sha256": station_policy_digest(reg),
        "recorded_at": cap["recorded_at"] if cap else None,
        "recording_method": cap.get("recording_method", "unreported") if cap else None,
        "reading_provenance": (
            "replayed_csv_export"
            if raw_sha and imported["status"] == "VERIFIED"
            else "unverified_csv_import"
        )
        if imported
        else "pinned_reading_file"
        if raw_sha
        else None,
        **(
            {
                "instrument_source_sha256": imported["source"]["sha256"],
                "instrument_mapping_sha256": imported["mapping"]["sha256"],
            }
            if imported and imported["status"] == "VERIFIED"
            else {}
        ),
        "acquisition_id": cap["acquisition_id"] if cap else None,
        "raw_sha256": raw_sha,
        "acquisition_sha256": acq["sha256"] if acq else None,
        "placement_sha256s": sorted(
            {
                r["evidence"]["placement"]["sha256"]
                for r in setup_rows
                if r["evidence"]["placement"]["status"] == "VERIFIED"
            }
        ),
        "placement_pixel_sha256s": sorted(images),
        "criteria": criteria,
        "setups": setup_rows,
        "min_setups": reg["min_setups"],
        "registered_supports": reg["supports"],
        "instruments": reg["instruments"],
        "max_phase_span_ns": reg.get("max_phase_span_ns"),
        "evidence": evidence,
        "evidence_integrity": "UNVERIFIED"
        if any(r["evidence_integrity"] == "UNVERIFIED" for r in criteria.values())
        else "VERIFIED",
        "issues": sorted(problems),
        "status": status,
        "physical_status": status if reg["source"] == "hardware" else "INCONCLUSIVE",
        "disposition": "static_criterion_only",
    }


def build_weighing(
    registration_ref,
    acquisition_ref,
    *,
    expected_registration_sha256,
    evidence_root,
    run_id,
):
    root = _root(evidence_root)
    link, raw = _read(root, registration_ref, _sha(expected_registration_sha256))
    reg = validate_registration(parse_input(raw))
    if reg["run_id"] != run_id:
        raise ValueError("Requested run differs from the weighing registration.")
    acq = None
    if acquisition_ref is not None:
        acq, _ = _read(root, acquisition_ref)
        if acq["ref"].casefold() == link["ref"].casefold():
            raise ValueError("Separate registration and acquisition files.")
    idx = {
        "schema": INDEX_SCHEMA,
        "run_id": run_id,
        "registration": link,
        "acquisition": acq,
    }
    return idx, _assess(root, reg, link, acq)


def replay_weighing(
    index_ref,
    *,
    expected_index_sha256,
    evidence_root,
    expected_registration_sha256=None,
):
    root = _root(evidence_root)
    _, raw = _read(root, index_ref, _sha(expected_index_sha256))
    idx = parse_input(raw)
    if (
        not isinstance(idx, dict)
        or set(idx) != {"schema", "run_id", "registration", "acquisition"}
        or idx["schema"] != INDEX_SCHEMA
    ):
        raise ValueError("Invalid weighing index.")
    link = _reference(idx["registration"])
    if (
        expected_registration_sha256 is not None
        and _sha(expected_registration_sha256) != link["sha256"]
    ):
        raise ValueError("Registration differs from independent digest.")
    acq = idx["acquisition"]
    if acq is not None:
        _reference(acq)
    refs = [_file_ref(index_ref), link["ref"]] + ([acq["ref"]] if acq else [])
    if len({r.casefold() for r in refs}) != len(refs):
        raise ValueError("Weighing index and originals must be distinct.")
    reg = validate_registration(_doc(root, link))
    if reg["run_id"] != idx["run_id"]:
        raise ValueError("Index run differs from registered session.")
    return _assess(root, reg, link, acq)
