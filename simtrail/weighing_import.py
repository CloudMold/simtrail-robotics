"""Map an explicitly selected instrument CSV to weighing rows. No device I/O."""

import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from fractions import Fraction
from uuid import UUID

from .intake import parse_input
from .reader_batch_evidence import _read, _reference, _root

MAP_SCHEMA = "simtrail.weighing-csv-map/1"
IMPORT_SCHEMA = "simtrail.weighing-csv-import/1"
IDS = ("acquisition_id", "run_id", "unit_id")
PHASES = ("tare", "loaded", "zero_after")
NS = {"ns": 1, "us": 1000, "ms": 1_000_000, "s": 1_000_000_000}
MAX_ROWS = 10000
DIAGNOSTIC_LIMIT = 512


def canonical_bytes(rows):
    raw = (
        json.dumps(
            rows,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode()
    if len(raw) > 2_000_000:
        raise ValueError("The derived table exceeds the station's 2 MB limit.")
    return raw


def _input(root, ref):
    if isinstance(ref, dict):
        _reference(ref)
        return _read(root, ref["ref"], ref["sha256"])
    return _read(root, ref)


def _label(s):
    return (
        isinstance(s, str) and 0 < len(s) <= 256 and s == s.strip() and s.isprintable()
    )


def _spec(field, spec):
    if spec is None and field not in ("value", *IDS):
        return
    if not isinstance(spec, dict) or not spec:
        raise ValueError(f"Give an explicit mapping for {field}.")
    if (
        set(spec) == {"constant"}
        and field not in ("value", "t_ns", *IDS)
        and _label(spec["constant"])
    ):
        return
    if set(spec) not in ({"column"}, {"column", "values"}) or not _label(
        spec.get("column")
    ):
        raise ValueError(f"Invalid source column for {field}.")
    if "values" in spec:
        table = spec["values"]
        if (
            field in ("value", "t_ns", *IDS)
            or not isinstance(table, dict)
            or not table
            or not all(_label(v) and _label(k) for k, v in table.items())
        ):
            raise ValueError(f"{field} must use original values without substitutions.")
        if field in ("support_id", "instrument_id", "setup_id", "phase") and len(
            set(table.values())
        ) != len(table):
            raise ValueError(
                f"Different source identifiers cannot be collapsed into one {field}."
            )


def validate_mapping(m):
    fields = {
        "schema",
        "delimiter",
        "decimal_mark",
        "time_unit",
        "time_origin",
        "fields",
        "channels",
    }
    if (
        not isinstance(m, dict)
        or not fields <= m.keys() <= fields | {"encoding", "shared_time_evidence"}
        or m["schema"] != MAP_SCHEMA
        or m["delimiter"] not in (",", ";", "\t")
        or m["decimal_mark"] not in (".", ",")
        or m.get("encoding", "utf-8-sig")
        not in ("utf-8", "utf-8-sig", "gb18030", "utf-16")
        or m["time_unit"] not in (None, *NS)
        or m["time_origin"] is not None
        and (
            not isinstance(m["time_origin"], str)
            or not re.fullmatch(r"-?\d{1,22}(?:\.\d{1,12})?", m["time_origin"])
        )
    ):
        raise ValueError(
            "Invalid CSV mapping, separator, encoding or declared time basis."
        )
    if m.get("shared_time_evidence") is not None:
        _reference(m["shared_time_evidence"])
    shared = m["fields"]
    if not isinstance(shared, dict) or not {
        "setup_id",
        "phase",
        "t_ns",
    } <= shared.keys() <= {"setup_id", "phase", "t_ns", *IDS}:
        raise ValueError(
            "Explicitly map the placement, phase and original time, or use null for unknowns."
        )
    if not isinstance(m["channels"], list) or not 1 <= len(m["channels"]) <= 32:
        raise ValueError(
            "Select one long-table reading column or up to 32 independent wide-table reading columns."
        )
    for field, spec in shared.items():
        _spec(field, spec)
    used = set()
    for channel in m["channels"]:
        required = {"support_id", "instrument_id", "value", "unit"}
        if not isinstance(
            channel, dict
        ) or not required <= channel.keys() <= required | {"t_ns"}:
            raise ValueError("Declare the source of all four scale fields.")
        for field, spec in channel.items():
            _spec(field, spec)
        col = channel["value"]["column"]
        if col in used:
            raise ValueError(
                "A single reading column cannot masquerade as two independent scale inputs."
            )
        used.add(col)
    return m


def _number(cell, mark):
    if not isinstance(cell, str) or not cell.strip():
        raise ValueError("missing_number")
    value = cell.strip()
    if not re.fullmatch(r"[+-]?\d{1,22}(?:" + re.escape(mark) + r"\d{1,12})?", value):
        raise ValueError("invalid_decimal")
    sign = "-" if value.startswith("-") else ""
    whole, dot, fraction = value.lstrip("+-").replace(mark, ".").partition(".")
    return sign + (whole.lstrip("0") or "0") + dot + fraction


def _elapsed(value, m):
    if m["time_unit"] is None or m["time_origin"] is None:
        raise ValueError("missing_time_basis")
    ticks = (
        Fraction(_number(value, m["decimal_mark"])) - Fraction(m["time_origin"])
    ) * NS[m["time_unit"]]
    if ticks.denominator != 1 or not 0 <= ticks < 2**63:
        raise ValueError("invalid_elapsed_time")
    return int(ticks)


def import_csv(
    source_ref, mapping_ref, *, evidence_root, registration, acquisition_id, setup_ids
):
    """Map every input record; the unit, run and UUID are explicit session context unless mapped."""
    from .weighing_evidence import _milligrams, validate_registration

    reg = validate_registration(registration)
    if (
        not _label(acquisition_id)
        or UUID(acquisition_id).version != 4
        or str(UUID(acquisition_id)) != acquisition_id
        or not isinstance(setup_ids, (tuple, list))
        or len(setup_ids) > 32
        or not all(_label(k) for k in setup_ids)
        or len({k.casefold() for k in setup_ids}) != len(setup_ids)
    ):
        raise ValueError(
            "Provide the selected acquisition UUID and distinct registered placement IDs."
        )
    ctx = {
        "acquisition_id": acquisition_id,
        "unit_id": reg["unit_id"],
        "run_id": reg["run_id"],
    }
    root = _root(evidence_root)
    source, raw = _input(root, source_ref)
    mapping, map_raw = _input(root, mapping_ref)
    if (
        source["ref"].casefold() == mapping["ref"].casefold()
        or source["sha256"] == mapping["sha256"]
    ):
        raise ValueError("Select distinct source and mapping files.")
    m = validate_mapping(parse_input(map_raw))
    try:
        table = csv.reader(
            io.StringIO(raw.decode(m.get("encoding", "utf-8-sig")), newline=""),
            delimiter=m["delimiter"],
            strict=True,
        )
        header = next(table)
    except (UnicodeError, StopIteration, csv.Error) as exc:
        raise ValueError(
            "The original CSV header cannot be read using the declared encoding and delimiter."
        ) from exc
    if not header or len(header) > 2048:
        raise ValueError("Invalid source header.")
    positions = defaultdict(list)
    for i, name in enumerate(header):
        positions[name].append(i)
    rows = []
    diagnostics = []
    issues = Counter()
    sightings = defaultdict(list)
    source_count = 0
    expected = {
        (sid, phase, p["id"])
        for sid in setup_ids
        for phase in PHASES
        for p in reg["supports"]
    }

    def note(code, row=None, field=None, channel=None):
        issues[code] += 1
        if len(diagnostics) < DIAGNOSTIC_LIMIT:
            diagnostics.append(
                {"code": code, "source_row": row, "field": field, "channel": channel}
            )

    def value_for(field, spec, cells, record, channel=None):
        if spec is None:
            note("unmapped_field", record, field, channel)
            return None
        if "constant" in spec:
            return spec["constant"]
        indices = positions.get(spec["column"], ())
        if len(indices) != 1:
            note(
                "missing_source_column" if not indices else "ambiguous_source_column",
                record,
                field,
                channel,
            )
            return None
        index = indices[0]
        cell = cells[index].strip() if index < len(cells) else ""
        if not cell:
            note("missing_source_value", record, field, channel)
            return None
        if "values" in spec:
            if cell not in spec["values"]:
                note("unmapped_source_value", record, field, channel)
                return None
            return spec["values"][cell]
        return cell

    time_specs = [c.get("t_ns", m["fields"]["t_ns"]) for c in m["channels"]]
    uses = Counter(t["column"] for t in time_specs if t)
    shared_timing = None
    timing_ref = m.get("shared_time_evidence")
    if timing_ref:
        from .dimensional_evidence import _artifact

        try:
            _artifact(root, timing_ref, {source["sha256"], mapping["sha256"]})
            shared_timing = {**timing_ref, "status": "VERIFIED"}
        except (ValueError, OSError, RuntimeError):
            shared_timing = {**timing_ref, "status": "UNVERIFIED"}
            note("shared_time_evidence_unverified")
    specs = [
        *(spec for k, spec in m["fields"].items() if k != "t_ns"),
        *(
            spec
            for channel in m["channels"]
            for k, spec in channel.items()
            if k != "t_ns"
        ),
        *time_specs,
    ]
    mapped_columns = {spec["column"] for spec in specs if spec and "column" in spec}
    for col in sorted(mapped_columns):
        if len(positions.get(col, ())) != 1:
            note(
                "missing_source_column"
                if col not in positions
                else "ambiguous_source_column",
                field=col,
            )
    while True:
        line = table.line_num + 1
        try:
            cells = next(table)
        except StopIteration:
            break
        except csv.Error:
            cells = []
        source_count += 1
        if len(rows) + len(m["channels"]) > MAX_ROWS:
            raise ValueError("Mapped readings exceed the station row limit.")
        base = dict(ctx)
        bad_width = len(cells) != len(header)
        if bad_width:
            note("malformed_source_record", line)
            cells = []  # Missing delimiters can shift all subsequent columns.
        for field, spec in m["fields"].items():
            if field == "t_ns":
                continue
            value = value_for(field, spec, cells, line)
            if field in IDS and value != ctx[field]:
                note("foreign_acquisition_identity", line, field)
            base[field] = value
        for j, channel in enumerate(m["channels"]):
            row = {
                **base,
                **{
                    k: value_for(k, v, cells, line, j)
                    for k, v in channel.items()
                    if k != "t_ns"
                },
            }
            spec = time_specs[j]
            stamp = value_for("t_ns", spec, cells, line, j)
            if stamp is not None:
                if (
                    uses[spec["column"]] > 1
                    and (shared_timing or {}).get("status") != "VERIFIED"
                ):
                    note("shared_time_not_corroborated", line, "t_ns", j)
                    stamp = None
                else:
                    try:
                        stamp = _elapsed(stamp, m)
                    except ValueError as exc:
                        note(str(exc), line, "t_ns", j)
                        stamp = None
            row["t_ns"] = stamp
            if row["value"] is not None:
                try:
                    row["value"] = _number(row["value"], m["decimal_mark"])
                except ValueError as exc:
                    note(str(exc), line, "value", j)
                    row["value"] = None
            valid = not bad_width and all(
                row[k] == ctx[k] and ctx[k] is not None for k in IDS
            )
            if row["setup_id"] not in setup_ids:
                note("unknown_placement", line, "setup_id", j)
                valid = False
            if row["phase"] not in PHASES:
                note("unknown_phase", line, "phase", j)
                valid = False
            support = row["support_id"]
            if support not in reg["instruments"]:
                note("unknown_support", line, "support_id", j)
                valid = False
            elif (
                not reg["instruments"][support]
                or row["instrument_id"] != reg["instruments"][support]
            ):
                note("instrument_identity_mismatch", line, "instrument_id", j)
                valid = False
            try:
                if _milligrams(row["value"], row["unit"]) is None:
                    valid = False
            except ValueError:
                note("invalid_reading_or_unit", line, "unit", j)
                valid = False
            if not isinstance(row["t_ns"], int):
                valid = False
            key = (row["setup_id"], row["phase"], support)
            if key in expected:
                sightings[key].append((line, valid))
            rows.append(row)
    missing = []
    duplicates = []
    incomplete = []
    matched = 0
    for sid, phase, support in sorted(expected):
        positions_for_cell = sightings.get((sid, phase, support), [])
        cell = {"setup_id": sid, "phase": phase, "support_id": support}
        if not positions_for_cell:
            missing.append(cell)
        elif len(positions_for_cell) > 1:
            duplicates.append(
                {**cell, "source_rows": [i for i, _ in positions_for_cell]}
            )
        elif not positions_for_cell[0][1]:
            incomplete.append({**cell, "source_row": positions_for_cell[0][0]})
        else:
            matched += 1
    if not expected:
        note("no_expected_scale_observations")
    if missing:
        note("missing_expected_slots")
    if duplicates:
        note("duplicate_expected_slots")
    if incomplete:
        note("incomplete_expected_slots")
    proven = {"schema": IMPORT_SCHEMA, "source": source, "mapping": mapping}
    return {
        "schema": "simtrail.weighing-csv-import-result/1",
        "status": "INCONCLUSIVE" if issues else "MAPPED",
        "source": source,
        "mapping": mapping,
        "provenance": proven,
        "canonical_sha256": hashlib.sha256(canonical_bytes(rows)).hexdigest(),
        "context_fields": [k for k in IDS if k not in m["fields"]],
        "shared_time_evidence": shared_timing,
        "unused_columns": sorted(set(header) - mapped_columns),
        "rows": rows,
        "issues": sorted(issues),
        "diagnostic_count": sum(issues.values()),
        "diagnostics": diagnostics,
        "diagnostics_truncated": sum(issues.values()) > len(diagnostics),
        "coverage": {
            "expected": len(expected),
            "matched": matched,
            "missing": missing,
            "duplicates": duplicates,
            "incomplete": incomplete,
            "source_records": source_count,
            "derived_rows": len(rows),
        },
    }
