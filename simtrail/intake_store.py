"""Immutable first-boot inspections in a local SQLite database."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from . import quality
from .inspection import evaluate, recipe

SCHEMA = "simtrail.inspection-record/1"
APPLICATION_ID = int.from_bytes(b"STQI", "big")


def _dump(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _sha(value):
    return hashlib.sha256(_dump(value).encode()).hexdigest()


def _label(value, field):
    if (
        not isinstance(value, str)
        or not value.strip()
        or value != value.strip()
        or not value.isprintable()
        or len(value) > 256
    ):
        raise ValueError(f"Missing or invalid inspection identity: {field}")
    return value


def _utc(text):
    _label(text, "recorded_at")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None or "T" not in text:
            raise ValueError
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as exc:
        raise ValueError("recorded_at must be an offset-aware ISO timestamp.") from exc


@contextmanager
def _database(path, *, write=False):
    path = Path(path)
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=15, isolation_level=None)
    else:
        if not path.is_file():
            raise ValueError("Inspection database does not exist.")
        db = sqlite3.connect(
            path.resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=15,
            isolation_level=None,
        )
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        app = db.execute("PRAGMA application_id").fetchone()[0]
        if (
            not app
            and write
            and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        ):
            db.execute(f"PRAGMA application_id={APPLICATION_ID}")
            db.execute("""CREATE TABLE inspections (
                record_id TEXT PRIMARY KEY, unit_id TEXT NOT NULL, source TEXT NOT NULL,
                run_id TEXT NOT NULL, captured_at TEXT NOT NULL, parent_id TEXT REFERENCES inspections(record_id),
                envelope TEXT NOT NULL, UNIQUE(unit_id, source, run_id))""")
            db.execute(
                "CREATE INDEX by_device ON inspections(unit_id, source, captured_at)"
            )
            db.execute("PRAGMA user_version=1")
        elif (
            app != APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != 1
        ):
            raise ValueError("Unrecognized inspection database or schema version.")
        yield db
        db.commit()
    finally:
        db.close()


def _unpack(row):
    if row is None:
        raise ValueError("Inspection record not found.")
    expected, encoded = row
    record = json.loads(encoded)
    if expected != _sha(record):
        raise ValueError("Stored inspection record failed its integrity check.")
    return {"record_id": expected, **record}


def _show(db, record_id):
    return _unpack(
        db.execute(
            "SELECT record_id,envelope FROM inspections WHERE record_id=?", (record_id,)
        ).fetchone()
    )


def show(db_path, record_id):
    with _database(db_path) as db:
        return _show(db, record_id)


def history(db_path, unit_id, source=None):
    with _database(db_path) as db:
        rows = db.execute(
            """SELECT record_id,envelope FROM inspections
            WHERE unit_id=? AND (? IS NULL OR source=?) ORDER BY captured_at,rowid""",
            (unit_id, source, source),
        )
        result = []
        for row in rows:
            record = _unpack(row)
            result.append(
                {
                    k: record[k]
                    for k in (
                        "record_id",
                        "parent_id",
                        "kind",
                        "captured_at",
                        "source",
                        "unit_id",
                        "run_id",
                    )
                }
                | {"status": record["report"]["status"]}
                | (
                    {"servo_piece": record["identity"]["servo_piece"]}
                    if "servo_piece" in record["identity"]
                    else {}
                )
                | (
                    {"dimensional_pieces": record["identity"]["dimensional_pieces"]}
                    if "dimensional_pieces" in record["identity"]
                    else {}
                )
                | (
                    {
                        k: record["identity"][k]
                        for k in (
                            "stage",
                            "profile",
                            "hardware_revision",
                            "recipe_sha256",
                        )
                    }
                    if "stage" in record["identity"]
                    else {}
                )
            )
        return result


def _comparison(prior, report):
    before = {c["id"]: c["status"] for c in prior["report"]["checks"]}
    after = {c["id"]: c["status"] for c in report["checks"]}
    changes = [
        {"id": k, "before": before.get(k), "after": after.get(k)}
        for k in sorted(before.keys() | after.keys())
        if before.get(k) != after.get(k)
    ]
    return {
        "before_record_id": prior["record_id"],
        "before_status": prior["report"]["status"],
        "after_status": report["status"],
        "changes": changes,
        "unchanged": sum(before[k] == after[k] for k in before.keys() & after.keys()),
        "resolved": [
            c["id"] for c in changes if c["before"] == "FAIL" and c["after"] == "PASS"
        ],
        "regressed": [
            c["id"] for c in changes if c["before"] == "PASS" and c["after"] == "FAIL"
        ],
    }


def _servo_reading(report):
    for check in report["checks"]:
        if check.get("category") == "servo_identity":
            return check.get("evidence", {}).get("servo")
    return None


def _identified_servo(record):
    # A witnessed, cross-checked model remains identifying evidence before a SKU is approved.
    return record["status"] in ("PASS", "FAIL") or (
        record.get("reason") == "model_requirement_pending"
        and record.get("observed_id") is not None
    )


def _ensure_independent_servo(db, identity, current):
    # One isolated receipt cannot identify two specimens. The bus address and
    # reply payload can legitimately be identical on different acquisitions.
    for row in db.execute(
        """SELECT record_id,envelope FROM inspections WHERE source=? AND
           (unit_id=? OR instr(envelope, ?) > 0 OR instr(envelope, ?) > 0)""",
        (
            identity["source"],
            identity["unit_id"],
            current["acquisition_id"],
            current["acquisition_sha256"],
        ),
    ):
        record = _unpack(row)
        old = _servo_reading(record["report"])
        if old is None:
            continue
        if (
            old["acquisition_id"] == current["acquisition_id"]
            or old["acquisition_sha256"] == current["acquisition_sha256"]
        ):
            raise ValueError(
                "Servo receipt reused an earlier acquisition. Record a new isolated query."
            )
        if (
            record["unit_id"] != identity["unit_id"]
            or record["identity"]["hardware_revision"] != identity["hardware_revision"]
        ):
            continue
        if (
            old["piece_id"] != current["piece_id"]
            and current.get("tag_pixel_sha256")
            and current["tag_pixel_sha256"] == old.get("tag_pixel_sha256")
        ):
            raise ValueError(
                "Different servo labels in this assembly revision reused the same specimen image."
            )
        if old["piece_id"] == current["piece_id"] and any(
            old[k] != current[k] for k in ("part_id", "side", "lot_id")
        ):
            raise ValueError(
                "This labeled servo is already assigned to another part, side or lot in this assembly revision."
            )
        if (
            old["piece_id"] == current["piece_id"]
            and _identified_servo(old)
            and _identified_servo(current)
            and old["observed_model_number"] != current["observed_model_number"]
        ):
            raise ValueError(
                f"Conflicting models for the same labeled servo: {old['observed_model_number']} and "
                f"{current['observed_model_number']}. Check the physical label and isolation. "
                "Give a replacement its own label and initial inspection."
            )


def _batch_inputs(report):
    return [
        input_
        for check in report["checks"]
        if check.get("category") == "reader_batch"
        for input_ in check.get("evidence", {}).get("batch", {}).get("acquisitions", [])
    ]


def _dimensional_inputs(report):
    return {
        c["id"]: c.get("evidence", {}).get("dimensions")
        for c in report["checks"]
        if c.get("category") == "dimensional"
    }


def _dimensional_originals(report):
    return {
        sha
        for record in _dimensional_inputs(report).values()
        if record
        for sha in [
            record["acquisition_sha256"],
            record.get("instrument_export_sha256"),
            *record["placement_sha256s"],
            *record.get("placement_pixel_sha256s", ()),
        ]
        if sha
    }


def _endurance_inputs(report):
    return [
        observation
        for check in report["checks"]
        if check.get("category") == "endurance"
        and (observation := check.get("evidence", {}).get("endurance")) is not None
    ]


def _ensure_distinct_endurance(db, source, runs):
    for run in runs:
        # UUID and original bytes identify a capture across registrations and units.
        for row in db.execute(
            """SELECT record_id,envelope FROM inspections WHERE source=? AND
               (instr(envelope, ?) > 0 OR instr(envelope, ?) > 0)""",
            (source, run["acquisition_id"], run["raw_sha256"]),
        ):
            for previous in _endurance_inputs(_unpack(row)["report"]):
                if (
                    run["acquisition_id"] == previous["acquisition_id"]
                    or run["raw_sha256"] == previous["raw_sha256"]
                ):
                    raise ValueError(
                        "Endurance inspection reused an existing acquisition. Record a fresh run."
                    )


def _check_endurance_windows(current, previous):
    for new in current:
        for old in previous:
            earlier_end = old.get("ended_at")
            if earlier_end and datetime.fromisoformat(
                new["started_at"]
            ) < datetime.fromisoformat(earlier_end):
                raise ValueError(
                    "Endurance retest started before the previous recorded run ended."
                )
            if (
                new.get("boot_id")
                and old.get("boot_id") == new["boot_id"]
                and old.get("clock_id") == new["clock_id"]
                and old.get("last_sample_ns") is not None
                and new.get("first_sample_ns") is not None
                and new["first_sample_ns"] <= old["last_sample_ns"]
            ):
                raise ValueError(
                    "Endurance retest reused an earlier sampling window on the same device clock and boot."
                )


def _weighing_originals(report):
    # A single placement may support separate mass and margin rows in this run.
    # Calibration and approved fixture originals can be reused between runs.
    originals = set()
    for row in report["checks"]:
        weighing = (
            row.get("evidence", {}).get("weighing")
            if row.get("category") == "static_weighing"
            else None
        )
        if weighing and row["evidence"].get("status") == "VERIFIED":
            originals.add(weighing["acquisition_id"])
            originals.add(weighing["acquisition_sha256"])
            if weighing.get("instrument_source_sha256"):
                originals.add(weighing["instrument_source_sha256"])
            originals.add(weighing["raw_sha256"])
            originals.update(weighing["placement_sha256s"])
            originals.update(weighing["placement_pixel_sha256s"])
    return originals


def _ensure_distinct_weighing(db, unit, source, report):
    fresh = _weighing_originals(report)
    if not fresh:
        return
    for row in db.execute(
        "SELECT record_id,envelope FROM inspections WHERE unit_id=? AND source=?",
        (unit, source),
    ):
        if fresh & _weighing_originals(_unpack(row)["report"]):
            raise ValueError(
                "This unit already has an inspection with this weighing acquisition or placement. Record fresh readings and placements."
            )


def _ensure_new_acquisition(db, parent, report):
    current = _batch_inputs(report)
    dimensional_originals = _dimensional_originals(report)
    endurance = _endurance_inputs(report)
    if not current and not dimensional_originals and not endurance:
        return
    pixels = {entry["pixel_sha256"] for entry in current}
    clips = [entry["video_clip"] for entry in current if "video_clip" in entry]
    while parent is not None:
        if endurance:
            _check_endurance_windows(endurance, _endurance_inputs(parent["report"]))
        if dimensional_originals & _dimensional_originals(parent["report"]):
            raise ValueError(
                "Dimensional retest reused a measurement or placement original from an earlier inspection."
            )
        for old in _batch_inputs(parent["report"]):
            previous = old.get("video_clip")
            if (
                old["pixel_sha256"] in pixels
                or previous
                and any(
                    clip["source_sha256"] == previous["source_sha256"]
                    and clip["start_frame"] < previous["end_frame_exclusive"]
                    and previous["start_frame"] < clip["end_frame_exclusive"]
                    for clip in clips
                )
            ):
                raise ValueError(
                    "Reader-batch retest reused acquisition frames from an earlier inspection."
                )
        parent = _show(db, parent["parent_id"]) if parent["parent_id"] else None


def save(
    db_path,
    capture,
    *,
    against=None,
    action_note=None,
    plan=None,
    evidence_root=None,
    registry=None,
):
    """Archive once per (unit, source, run); reject conflicting reuse. Retests require a compatible prior."""
    if not isinstance(capture, dict):
        raise ValueError("Capture must be a JSON object.")
    if plan is None:
        if capture.get("schema") == quality.INPUT_SCHEMA:
            raise ValueError("A quality capture requires an explicit plan (--plan).")
        if registry is not None:
            raise ValueError("A registration database requires an explicit plan.")
        if evidence_root is not None:
            raise ValueError("An evidence root requires an explicit plan.")
        report = evaluate(capture)
        recipe_snapshot = recipe()
        sources = ("synthetic", "hardware")
    else:
        recipe_snapshot = quality.validate_plan(plan)
        if (
            capture.get("schema") != quality.INPUT_SCHEMA
            or capture.get("source") != recipe_snapshot["checks"][0]["source"]
            or capture.get("plan_sha256") != _sha(recipe_snapshot)
            or any(capture.get(k) != recipe_snapshot[k] for k in quality.IDENTITY)
        ):
            raise ValueError(
                "Capture schema, source, plan digest, stage or hardware/fixture revision differs from the selected plan."
            )
        report = quality.evaluate(
            recipe_snapshot, capture, evidence_root=evidence_root, registry=registry
        )
        sources = quality.SOURCES
    if action_note is not None:
        if against is None:
            raise ValueError("An action note belongs to a retest.")
        _label(action_note, "action_note")
    identity = {
        k: _label(capture.get(k), k)
        for k in ("unit_id", "source", "profile", "firmware", "fixture_id")
    }
    if identity["source"] not in sources:
        raise ValueError("Unsupported evidence source.")
    for key in ("hardware_revision", "fixture_revision"):
        identity[key] = _label(capture[key], key) if key in capture else None
    identity["fixture_identity_sha256"] = _sha(
        {k: identity[k] for k in ("fixture_id", "fixture_revision")}
    )
    fixture_digest = capture.get("fixture_manifest_sha256")
    if fixture_digest is not None and (
        not isinstance(fixture_digest, str)
        or len(fixture_digest) != 64
        or any(c not in "0123456789abcdef" for c in fixture_digest)
    ):
        raise ValueError(
            "fixture_manifest_sha256 must be a lowercase SHA-256 if supplied."
        )
    identity["fixture_manifest_sha256"] = fixture_digest
    identity.update(
        {k: _label(report.get(k), k) for k in ("recipe_sha256", "rule_version")}
    )
    if plan is not None:
        identity["stage"] = _label(capture.get("stage"), "stage")
    servo = _servo_reading(report)
    if plan is not None and any(
        r["kind"] == "servo_identity" for r in recipe_snapshot["checks"]
    ):
        identity["servo_piece"] = (
            {k: servo[k] for k in ("piece_id", "lot_id", "part_id", "side")}
            if servo
            else None
        )
        if against is not None and servo is None:
            raise ValueError(
                "A servo retest requires a new identified acquisition for the same labeled specimen."
            )
    dimensions = _dimensional_inputs(report)
    if dimensions:
        identity["dimensional_pieces"] = {
            k: {
                field: data[field]
                for field in ("part_id", "side", "piece_id", "lot_id")
            }
            if data
            else None
            for k, data in dimensions.items()
        }
        if against is not None and not all(identity["dimensional_pieces"].values()):
            raise ValueError(
                "Cannot link a dimensional retest without verified original part and lot identities."
            )
    run_id = _label(capture.get("run_id"), "run_id")
    captured_at = _utc(capture.get("recorded_at"))
    unit, source = identity["unit_id"], identity["source"]
    if (
        against is not None
        and source == "hardware"
        and any(identity[k] is None for k in ("hardware_revision", "fixture_revision"))
    ):
        raise ValueError(
            "Hardware retests require hardware_revision and fixture_revision in both captures."
        )
    if against is not None and not Path(db_path).is_file():
        raise ValueError("No baseline inspection database exists.")
    with _database(db_path, write=True) as db:
        existing = db.execute(
            """SELECT record_id,envelope FROM inspections
            WHERE unit_id=? AND source=? AND run_id=?""",
            (unit, source, run_id),
        ).fetchone()
        if existing:
            old = _unpack(existing)
            # Compare legacy retries using the evidence fields the original archive recorded.
            old_dimensions = _dimensional_inputs(old["report"])
            for key, current in _dimensional_inputs(report).items():
                previous = old_dimensions.get(key)
                if current and previous and "placement_pixel_sha256s" not in previous:
                    current.pop("placement_pixel_sha256s", None)
            same_link = (
                against == old["parent_id"]
                or against == "latest"
                and old["kind"] == "retest"
            )
            if (
                same_link
                and old.get("action_note") == action_note
                and _dump(old["capture"]) == _dump(capture)
                and (
                    plan is None
                    and "stage" not in old["identity"]
                    or plan is not None
                    and old["identity"] == identity
                    and old["report"] == report
                )
            ):
                return old
            raise ValueError(
                "This run_id already has different evidence or a different parent."
            )
        _ensure_distinct_weighing(db, unit, source, report)
        _ensure_distinct_endurance(db, source, _endurance_inputs(report))
        if servo is not None:
            _ensure_independent_servo(db, identity, servo)
        parent = None
        if against is not None:
            # Different stages can be in progress independently. Within one
            # stage, a new device/fixture revision requires a new baseline.
            rows = db.execute(
                """SELECT record_id,envelope FROM inspections WHERE unit_id=? AND source=?
                   ORDER BY captured_at DESC,rowid DESC""",
                (unit, source),
            )
            latest = None
            for row in rows:
                candidate = _unpack(row)
                prior = candidate["identity"]
                if prior.get("servo_piece") != identity.get("servo_piece"):
                    continue
                if prior.get("dimensional_pieces") != identity.get(
                    "dimensional_pieces"
                ):
                    continue
                if prior.get("stage") == identity.get("stage") and (
                    plan is None or prior["profile"] == identity["profile"]
                ):
                    latest = candidate
                    break
            parent = latest if against == "latest" else _show(db, against)
            if parent is None:
                if dimensions or servo:
                    raise ValueError(
                        "No matching inspection for this piece and lot. Start a new baseline."
                    )
                raise ValueError("Inspection record not found.")
            mismatch = [
                field
                for field in identity
                if parent["identity"].get(field) != identity[field]
            ]
            if mismatch:
                raise ValueError(
                    f"Incompatible retest ({', '.join(mismatch)}); capture a new baseline."
                )
            if latest is None or latest["record_id"] != parent["record_id"]:
                raise ValueError(
                    "Retest parent is no longer the latest inspection for this unit and source."
                )
            if captured_at <= parent["captured_at"]:
                raise ValueError(
                    "Retest evidence must have a later measurement timestamp than its parent."
                )
            _ensure_new_acquisition(db, parent, report)
        record = {
            "schema": SCHEMA,
            "kind": "retest" if parent else "initial",
            "unit_id": unit,
            "source": source,
            "run_id": run_id,
            "identity": identity,
            "recipe": recipe_snapshot,
            "action_note": action_note,
            "captured_at": captured_at,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "parent_id": parent["record_id"] if parent else None,
            "capture": capture,
            "report": report,
            "comparison": _comparison(parent, report) if parent else None,
        }
        record_id = _sha(record)
        db.execute(
            "INSERT INTO inspections VALUES (?,?,?,?,?,?,?)",
            (
                record_id,
                unit,
                source,
                run_id,
                captured_at,
                record["parent_id"],
                _dump(record),
            ),
        )
        return {"record_id": record_id, **record}
