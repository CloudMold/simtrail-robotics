"""Reconstruct local dimensional evidence for one registered physical part."""

import hashlib
import struct
from datetime import datetime

from PIL import Image

from . import dimensional, quality_mesh
from .inspection import _aware_time, _digest
from .intake import parse_input
from .quality_evidence import _pinned_attachment
from .reader_batch_evidence import _digest as _sha
from .reader_batch_evidence import _file_ref, _read, _reference, _root

INDEX_SCHEMA = "simtrail.dimensional-evidence/1"
REGISTRATION_SCHEMA = "simtrail.dimensional-registration/1"
ACQUISITION_SCHEMA = "simtrail.dimensional-acquisition/1"
MAX_PLACEMENT_PIXELS = 32_000_000
MATERIALS = ("dispatch", "tolerance_approval", "calibration")


def _text(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 96
        and value == value.strip()
        and value.isprintable()
    )


def validate_registration(obj):
    fields = {"schema", "run_id", "unit_id", "piece_id", "lot_id", "plan", *MATERIALS}
    if (
        not isinstance(obj, dict)
        or set(obj) != fields
        or obj["schema"] != REGISTRATION_SCHEMA
    ):
        raise ValueError("Invalid dimensional registration fields or schema.")
    if not all(_text(obj[k]) for k in ("run_id", "unit_id", "piece_id", "lot_id")):
        raise ValueError(
            "Register the actual run, assembly, lot and individual physical part."
        )
    plan = dimensional.validate_plan(obj["plan"])
    for name in MATERIALS:
        if obj[name] is not None:
            _reference(obj[name])
    return {**obj, "plan": plan}


def station_policy_digest(registration):
    plan = validate_registration(registration)
    return _digest({k: v for k, v in plan.items() if k != "run_id"})


def _checked(link, verify):
    if link is None:
        return {"status": "MISSING", "reason": "not_provided"}
    checked = {}
    try:
        checked = dict(_reference(link))
        details = verify(link)
    except (OSError, RuntimeError, ValueError) as exc:
        reason = (
            str(exc) if isinstance(exc, ValueError) else "Local attachment unavailable."
        )
        return {**checked, "status": "UNVERIFIED", "reason": reason}
    return {**link, "status": "VERIFIED", "reason": "verified", **(details or {})}


def _mesh(root, cad):
    mesh_report = None

    def check(link):
        nonlocal mesh_report
        with _pinned_attachment(root, link["ref"]) as (stream, size):
            if size > 50_000_084:
                raise ValueError(
                    "Mesh exceeds one million binary STL triangle records."
                )
            report = quality_mesh.audit_stream(stream)
        if report["sha256"] != link["sha256"]:
            raise ValueError("STL bytes differ from the chosen CAD revision.")
        mesh_report = report
        return {"bounds": report["bounds"], "triangle_count": report["triangle_count"]}

    row = _checked({k: cad[k] for k in ("ref", "sha256")}, check)
    return row, mesh_report


def reference(plan, *, evidence_root):
    plan = dimensional.validate_plan(plan)
    row, mesh_report = _mesh(_root(evidence_root), plan["cad"])
    report = dimensional.evaluate(plan, None, mesh_report=mesh_report)
    return {
        **report,
        "evidence": {"mesh": row},
        "evidence_integrity": "VERIFIED"
        if row["status"] == "VERIFIED"
        else "UNVERIFIED",
    }


def _artifact(root, link, forbidden, *, image=False):
    _reference(link)
    if link["sha256"] in forbidden:
        raise ValueError("A distinct original is required for this evidence role.")
    with _pinned_attachment(root, link["ref"]) as (stream, size):
        if not size:
            raise ValueError("Empty evidence artifact.")
        details = {}
        if image:
            if size > 32 * 1024 * 1024:
                raise ValueError("Placement image exceeds 32 MiB.")
            try:
                with Image.open(stream, formats=("PNG", "JPEG")) as check:
                    width, height = check.size
                    if (
                        width * height > MAX_PLACEMENT_PIXELS
                        or getattr(check, "n_frames", 1) != 1
                    ):
                        raise ValueError(
                            "Use a single placement image of at most 32 megapixels."
                        )
                    check.verify()
                stream.seek(0)
                with Image.open(stream, formats=("PNG", "JPEG")) as decoded:
                    decoded.load()
                    pixels = hashlib.sha256(struct.pack(">II", width, height))
                    for y in range(0, height, 128):
                        tile = decoded.crop((0, y, width, min(height, y + 128)))
                        pixels.update(tile.convert("RGBA").tobytes())
                details = {
                    "width": width,
                    "height": height,
                    "pixel_sha256": pixels.hexdigest(),
                }
            except (
                Image.DecompressionBombError,
                OSError,
                SyntaxError,
                EOFError,
                struct.error,
                OverflowError,
            ) as exc:
                raise ValueError(
                    "Placement evidence must decode as a complete PNG or JPEG."
                ) from exc
            stream.seek(0)
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != link["sha256"]:
        raise ValueError("Evidence artifact bytes changed.")
    return {**link, **details}


def _document(root, link):
    _, data = _read(root, link["ref"], link["sha256"])
    return parse_input(data)


def _material(root, name, link, reg, when, forbidden):
    plan = reg["plan"]

    def check(frozen):
        doc = _document(root, frozen)
        expected = {
            "schema": f"simtrail.dimensional-{name.replace('tolerance_approval', 'tolerance')}/1"
        }
        extras = {"artifact"}
        if name == "dispatch":
            expected.update({k: reg[k] for k in ("unit_id", "piece_id", "lot_id")})
            expected.update(
                {k: plan[k] for k in ("part_id", "side", "hardware_revision")}
            )
            expected.update(
                cad_sha256=plan["cad"]["sha256"],
                unit=plan["cad"]["unit"],
                axis_scale=plan["cad"]["axis_scale"],
            )
            if expected["unit"] is None or expected["axis_scale"] is None:
                raise ValueError("Print units and per-axis scale require confirmation.")
        elif name == "tolerance_approval":
            expected.update(plan_sha256=dimensional.plan_digest(plan))
            extras.add("approved_by")
        else:
            expected.update(
                {
                    k: plan[k]
                    for k in (
                        "instrument_id",
                        "fixture_id",
                        "fixture_revision",
                        "uncertainty_nm",
                    )
                }
            )
            extras.update(("valid_from", "valid_until"))
            if any(v is None for v in expected.values()):
                raise ValueError(
                    "Missing instrument, fixture or stated calibration uncertainty."
                )
        if (
            not isinstance(doc, dict)
            or set(doc) != set(expected) | extras
            or any(_digest(doc[k]) != _digest(v) for k, v in expected.items())
        ):
            raise ValueError(
                f"{name} descriptor does not match the selected part, revision or plan."
            )
        if name == "tolerance_approval" and not _text(doc["approved_by"]):
            raise ValueError("The tolerance approval must identify its approver.")
        if name == "calibration":
            if not all(_aware_time(doc[k]) for k in ("valid_from", "valid_until")):
                raise ValueError(
                    "Calibration validity requires timezone-aware timestamps."
                )
            start, end = (
                datetime.fromisoformat(doc[k]) for k in ("valid_from", "valid_until")
            )
            if (
                start > end
                or when is not None
                and not start <= datetime.fromisoformat(when) <= end
            ):
                raise ValueError("Calibration does not cover the measurement time.")
        original = _checked(
            doc["artifact"],
            lambda item: _artifact(root, item, forbidden | {frozen["sha256"]}),
        )
        if original["status"] != "VERIFIED":
            return {
                "artifact": original,
                "status": "UNVERIFIED",
                "reason": "Cannot verify the original. " + original["reason"],
            }
        return {"artifact": original}

    return _checked(link, check)


def _acquisition(root, link, reg, pin):
    capture = None
    setups = {}

    def check(frozen):
        nonlocal capture, setups
        doc = _document(root, frozen)
        fields = {
            "schema",
            "registration_sha256",
            "lot_id",
            "operator_id",
            "recorded_at",
            "method",
            "capture",
            "setups",
        }
        if (
            not isinstance(doc, dict)
            or set(doc)
            != fields
            | (
                {"instrument_export"}
                if doc.get("method") == "instrument_export"
                else set()
            )
            or doc["schema"] != ACQUISITION_SCHEMA
            or doc["registration_sha256"] != pin
        ):
            raise ValueError("Acquisition is not bound to this frozen registration.")
        c = doc["capture"]
        if (
            not isinstance(c, dict)
            or any(
                c.get(k) != reg[k] for k in ("piece_id", "unit_id", "lot_id", "run_id")
            )
            or any(
                c.get(k) != reg["plan"][k]
                for k in (
                    "profile",
                    "part_id",
                    "side",
                    "source",
                    "hardware_revision",
                    "fixture_id",
                    "fixture_revision",
                    "instrument_id",
                )
            )
            or c.get("plan_sha256") != dimensional.plan_digest(reg["plan"])
            or doc["lot_id"] != reg["lot_id"]
            or c.get("recorded_at") != doc["recorded_at"]
            or not _aware_time(doc["recorded_at"])
        ):
            raise ValueError(
                "Acquisition identity, side, timestamp or plan digest differs from the registration."
            )
        if not _text(doc["operator_id"]) or doc["method"] not in (
            "operator_worksheet",
            "instrument_export",
        ):
            raise ValueError("Identify the operator and original reading method.")
        capture = c
        export = None
        if doc["method"] == "instrument_export":
            export = _reference(doc.get("instrument_export"))
            actual = _document(root, export)
            selected = (
                "unit_id",
                "piece_id",
                "lot_id",
                "run_id",
                "instrument_id",
                "recorded_at",
                "part_id",
                "side",
                "source",
                "readings",
            )
            expected = {
                "schema": "simtrail.dimensional-instrument-export/1",
                **{k: c.get(k) for k in selected},
            }
            if _digest(actual) != _digest(expected):
                raise ValueError(
                    "Instrument export differs from the claimed acquisition or readings."
                )
        if not isinstance(doc["setups"], list) or len(doc["setups"]) > 2048:
            raise ValueError("Invalid setup evidence list.")
        for setting in doc["setups"]:
            if (
                not isinstance(setting, dict)
                or set(setting) != {"setup_id", "placement"}
                or not _text(setting["setup_id"])
                or setting["setup_id"] in setups
            ):
                raise ValueError(
                    "Each setup requires one distinct ID and a placement entry."
                )
            setups[setting["setup_id"]] = setting["placement"]
        return {
            **({"instrument_export": export} if export is not None else {}),
            "operator_id": doc["operator_id"],
            "method": doc["method"],
            "recorded_at": doc["recorded_at"],
        }

    row = _checked(link, check)
    return row, capture, setups if row["status"] == "VERIFIED" else {}


def _assess(root, reg, pin, capture_link):
    plan = reg["plan"]
    mesh_row, mesh = _mesh(root, plan["cad"])
    acquisition, capture, setups = _acquisition(root, capture_link, reg, pin)
    evidence = {"mesh": mesh_row, "acquisition": acquisition}
    forbidden = {pin, plan["cad"]["sha256"]}
    if capture_link is not None:
        forbidden.add(capture_link["sha256"])
    forbidden.update(reg[name]["sha256"] for name in MATERIALS if reg[name] is not None)
    when = capture.get("recorded_at") if capture else None
    for name in MATERIALS:
        evidence[name] = _material(root, name, reg[name], reg, when, forbidden)
    forbidden.update(
        row["artifact"]["sha256"]
        for row in evidence.values()
        if row.get("artifact", {}).get("sha256")
    )
    photos = {}
    rows = {}
    for sid, link in setups.items():
        row = _checked(
            link, lambda item: {"image": _artifact(root, item, forbidden, image=True)}
        )
        rows[sid] = row
        if row["status"] == "VERIFIED":
            photos.setdefault(row["image"]["pixel_sha256"], []).append(sid)
    for ids in photos.values():
        if len(ids) > 1:
            for sid in ids:
                rows[sid].update(
                    status="UNVERIFIED",
                    reason="Identical placement image reused across setups.",
                )
    evidence["setups"] = rows
    verified = {sid for sid, row in rows.items() if row["status"] == "VERIFIED"}
    report = dimensional.evaluate(
        plan,
        capture,
        mesh_report=mesh,
        calibration_verified=evidence["calibration"]["status"] == "VERIFIED",
        verified_setups=verified,
        print_verified=evidence["dispatch"]["status"] == "VERIFIED",
        tolerance_verified=evidence["tolerance_approval"]["status"] == "VERIFIED",
    )
    issues = [row for key, row in evidence.items() if key != "setups"] + list(
        rows.values()
    )
    integrity = (
        "UNVERIFIED"
        if any(row["status"] == "UNVERIFIED" for row in issues)
        else "VERIFIED"
    )
    return {
        **report,
        **{k: reg[k] for k in ("unit_id", "piece_id", "lot_id", "run_id")},
        "recorded_at": when,
        "registration_sha256": pin,
        "station_policy_sha256": station_policy_digest(reg),
        "acquisition_sha256": capture_link["sha256"] if capture_link else None,
        "placement_sha256s": sorted(
            {row["sha256"] for row in rows.values() if row["status"] == "VERIFIED"}
        ),
        "placement_pixel_sha256s": sorted(
            {
                row["image"]["pixel_sha256"]
                for row in rows.values()
                if row["status"] == "VERIFIED"
            }
        ),
        "evidence": evidence,
        "evidence_integrity": integrity,
        **(
            {"status": "INCONCLUSIVE", "physical_status": "INCONCLUSIVE"}
            if integrity == "UNVERIFIED"
            else {}
        ),
    }


def build_dimensional(
    registration_ref,
    capture_ref,
    *,
    expected_registration_sha256,
    evidence_root,
    run_id,
):
    root = _root(evidence_root)
    _sha(expected_registration_sha256)
    registration_link, raw = _read(root, registration_ref, expected_registration_sha256)
    reg = validate_registration(parse_input(raw))
    if reg["run_id"] != run_id:
        raise ValueError("Registration differs from requested run.")
    capture_link = None
    if capture_ref is not None:
        capture_link, _ = _read(root, capture_ref)
        if capture_link["ref"] == registration_link["ref"]:
            raise ValueError(
                "Separate acquisition and registration files are required."
            )
    index = {
        "schema": INDEX_SCHEMA,
        "run_id": run_id,
        "registration": registration_link,
        "acquisition": capture_link,
    }
    return index, _assess(root, reg, expected_registration_sha256, capture_link)


def replay_dimensional(
    index_ref,
    *,
    expected_index_sha256,
    evidence_root,
    expected_registration_sha256=None,
):
    root = _root(evidence_root)
    _, raw = _read(root, index_ref, _sha(expected_index_sha256))
    index = parse_input(raw)
    if (
        not isinstance(index, dict)
        or set(index) != {"schema", "run_id", "registration", "acquisition"}
        or index["schema"] != INDEX_SCHEMA
    ):
        raise ValueError("Invalid dimensional evidence index.")
    link = _reference(index["registration"])
    if (
        expected_registration_sha256 is not None
        and _sha(expected_registration_sha256) != link["sha256"]
    ):
        raise ValueError("Batch registration differs from its external digest.")
    acq = index["acquisition"]
    if acq is not None:
        _reference(acq)
    refs = [_file_ref(index_ref), link["ref"]] + ([acq["ref"]] if acq else [])
    if len({r.casefold() for r in refs}) != len(refs):
        raise ValueError("Index, registration and acquisition must be distinct.")
    reg = validate_registration(_document(root, link))
    if reg["run_id"] != index["run_id"]:
        raise ValueError("Index run differs from the registration.")
    return _assess(root, reg, link["sha256"], acq)
