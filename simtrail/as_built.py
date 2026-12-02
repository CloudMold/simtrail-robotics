"""Compare a unit's documented installed pieces to a separately frozen slot list."""

import hashlib
import io
import struct
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations

from PIL import Image

from .dimensional_evidence import _artifact
from .inspection import _aware_time
from .intake import parse_input
from .quality_evidence import _pinned_attachment
from .quality_readers import _keys
from .quality_readers import _sha as valid_sha256
from .reader_batch_evidence import _digest as _sha
from .reader_batch_evidence import _read, _reference, _root
from .servo_evidence import _text

CONFIG = "simtrail.as-built-config/1"
INSTALLATION = "simtrail.as-built-installation/1"
REPORT = "simtrail.as-built-report/1"
ASSEMBLY = ("model", "hardware_revision", "configuration")
SUBJECT = ("slot_id", "part_id", "side", "piece_id", "lot_id")
MAX_SLOTS = 512


def validate_config(config):
    if (
        not (
            _keys(config, {"schema", *ASSEMBLY, "slots"})
            or _keys(
                config,
                {"schema", *ASSEMBLY, "slots", "software_release_identity_sha256"},
            )
        )
        or "software_release_identity_sha256" in config
        and config["software_release_identity_sha256"] is not None
        and not valid_sha256(config["software_release_identity_sha256"])
        or config["schema"] != CONFIG
        or not all(_text(config[k]) for k in ASSEMBLY)
        or not isinstance(config["slots"], list)
        or not 1 <= len(config["slots"]) <= MAX_SLOTS
    ):
        raise ValueError(
            "Freeze the complete list of expected slots for this assembly revision."
        )
    names, pieces = set(), set()
    for slot in config["slots"]:
        if (
            not _keys(slot, SUBJECT)
            or not all(_text(slot[k]) for k in ("slot_id", "part_id", "side"))
            or any(
                slot[k] is not None and not _text(slot[k])
                for k in ("piece_id", "lot_id")
            )
        ):
            raise ValueError(
                "Each configured slot needs its part and side; unassigned lot or piece may be null."
            )
        name = slot["slot_id"].casefold()
        if name in names:
            raise ValueError("Duplicate configured slot.")
        names.add(name)
        if slot["piece_id"] is not None:
            piece = slot["piece_id"].casefold()
            if piece in pieces:
                raise ValueError(
                    "One preassigned individual piece cannot occupy two slots."
                )
            pieces.add(piece)
    return config


def _validate_record(doc):
    fields = {
        "schema",
        *ASSEMBLY,
        "configuration_document",
        "unit_id",
        "firmware",
        "run_id",
        "recorded_at",
        "operator_id",
        "source",
        "inspection_complete",
        "assembly_label",
        "placements",
    }
    if (
        not (_keys(doc, fields) or _keys(doc, fields | {"installed_software"}))
        or doc["schema"] != INSTALLATION
        or doc["source"] not in ("hardware", "synthetic")
        or type(doc["inspection_complete"]) is not bool
        or not isinstance(doc["placements"], list)
        or len(doc["placements"]) > MAX_SLOTS
    ):
        raise ValueError("Invalid installation record.")
    _reference(doc["configuration_document"])
    for row in doc["placements"]:
        if not _keys(row, {*SUBJECT, "installed_photo"}) or not _text(row["slot_id"]):
            raise ValueError("Every installation observation must identify a slot.")
    return doc


def _rectangle(region, width, height):
    if (
        not isinstance(region, list)
        or len(region) != 4
        or any(type(v) is not int for v in region)
    ):
        raise ValueError("Use original image pixel [x,y,width,height] coordinates.")
    x, y, w, h = region
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise ValueError(
            "Label region lies outside the original image or has zero area."
        )
    return x, y, x + w, y + h


def _photos(root, links, forbidden):
    """Verify each unique source once; compare label regions across files and slots."""
    sources = defaultdict(list)
    originals = {}
    results = []
    rects = {}
    same_frame = defaultdict(list)
    conflicts = set()
    for idx, link in enumerate(links):
        if link is None:
            results.append({"status": "MISSING"})
            continue
        submitted = {}
        try:
            if not isinstance(link, dict) or set(link) not in (
                {"ref", "sha256"},
                {"ref", "sha256", "region"},
            ):
                raise ValueError(
                    "Expected an original image reference with an optional label region."
                )
            descriptor = _reference({k: link[k] for k in ("ref", "sha256")})
            submitted = dict(descriptor)
            if "region" in link:
                submitted["region"] = link["region"]
            key = (descriptor["ref"], descriptor["sha256"])
            if key not in originals:
                originals[key] = _artifact(root, descriptor, forbidden, image=True)
            info = originals[key]
            full = [0, 0, info["width"], info["height"]]
            rects[idx] = _rectangle(
                link.get("region", full), info["width"], info["height"]
            )
            row = {**info, "status": "VERIFIED"}
            if "region" in link:
                row["region"] = list(link["region"])
            else:
                row["region_pixel_sha256"] = info["pixel_sha256"]
            results.append(row)
            sources[key].append(idx)
            same_frame[info["pixel_sha256"]].append(idx)
        except (OSError, ValueError, RuntimeError) as error:
            results.append({**submitted, "status": "UNVERIFIED", "reason": str(error)})

    # A re-encoded image shares its pixel coordinate space and all its ambiguities.
    for ids in same_frame.values():
        for i, j in combinations(ids, 2):
            a, b = rects[i], rects[j]
            if max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3]):
                conflicts.update((i, j))
    for (ref, pin), ids in sources.items():
        crops = [i for i in ids if i not in conflicts and "region" in results[i]]
        if not crops:
            continue
        try:
            with _pinned_attachment(root, ref) as (stream, size):
                if size > 32 * 1024 * 1024:
                    raise ValueError("Image changed during region verification.")
                raw = stream.read(size + 1)
            if hashlib.sha256(raw).hexdigest() != pin:
                raise ValueError("Image changed during region verification.")
            with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as source:
                source.load()
                for i in crops:
                    x, y, x2, y2 = rects[i]
                    digest = hashlib.sha256(struct.pack(">II", x2 - x, y2 - y))
                    for top in range(y, y2, 128):
                        tile = source.crop((x, top, x2, min(top + 128, y2))).convert(
                            "RGBA"
                        )
                        digest.update(tile.tobytes())
                    results[i]["region_pixel_sha256"] = digest.hexdigest()
        except (OSError, ValueError, RuntimeError) as error:
            for i in crops:
                results[i].update(status="UNVERIFIED", reason=str(error))
    by_crop = defaultdict(list)
    for i, row in enumerate(results):
        if row.get("region_pixel_sha256"):
            by_crop[row["region_pixel_sha256"]].append(i)
    for ids in by_crop.values():
        if len(ids) > 1:
            conflicts.update(ids)
    return results, conflicts


def _outcome(items):
    states = {i["status"] for i in items}
    return (
        "FAIL"
        if "FAIL" in states
        else "INCONCLUSIVE"
        if "INCONCLUSIVE" in states
        else "PASS"
    )


def _installed_software(root, expected, doc):
    """Match a device-exported software manifest to the independently pinned release."""
    from .tool_contract_evidence import release_descriptor_digest

    if expected is None:
        return {"status": "INCONCLUSIVE", "reason": "installed_release_not_pinned"}
    link = doc.get("installed_software") if doc else None
    if link is None:
        return {"status": "INCONCLUSIVE", "reason": "installed_release_unverified"}
    try:
        link = _reference(link)
        _, raw = _read(root, link["ref"], link["sha256"])
        observed = parse_input(raw)
        identity = {"source", "unit_id", "firmware", "run_id", *ASSEMBLY}
        if (
            not _keys(observed, {"schema", *identity, "recorded_at", "release"})
            or observed["schema"] != "simtrail.installed-software/1"
            or any(observed[k] != doc[k] for k in identity)
            or not _text(observed["firmware"])
            or not _aware_time(observed["recorded_at"])
            or not _aware_time(doc["recorded_at"])
            or datetime.fromisoformat(observed["recorded_at"])
            > datetime.fromisoformat(doc["recorded_at"])
        ):
            raise ValueError(
                "Installed software readback belongs to a different unit or installation run."
            )
        release = observed["release"]
        if (
            not isinstance(release, dict)
            or release.get("source") != "software-release"
            or release.get("model") != doc["model"]
            or not valid_sha256(release.get("release_artifact_sha256"))
        ):
            raise ValueError(
                "Installed software manifest lacks the target model or build artifact digest."
            )
        digest = release_descriptor_digest(release)
    except (
        ValueError,
        OSError,
        RuntimeError,
        KeyError,
        TypeError,
        OverflowError,
        RecursionError,
    ):
        return {"status": "INCONCLUSIVE", "reason": "installed_release_unverified"}
    return {
        "status": "PASS" if digest == expected else "FAIL",
        "reason": "installed_release_confirmed"
        if digest == expected
        else "installed_release_mismatch",
        "release_identity_sha256": digest,
        "expected_release_identity_sha256": expected,
        "readback": link,
        "recorded_at": observed["recorded_at"],
        **{
            k: release[k]
            for k in (
                "software_version",
                "model_revision",
                "configuration_revision",
                "configuration_sha256",
                "catalogue_sha256",
                "release_artifact_sha256",
            )
        },
    }


def _assess(config, cfg_link, doc, rec_link, root, expected_source, unit, run):
    global_issues = []
    expected = {s["slot_id"]: s for s in config["slots"]}
    by_slot = defaultdict(list)
    used_pieces = Counter()
    conflicting_photos = set()
    photos = []
    label = {"status": "MISSING"}
    installed = []

    def issue(code, *, failed=False):
        return {"reason": code, "status": "FAIL" if failed else "INCONCLUSIVE"}

    if doc is None:
        global_issues.append(issue("missing_installation"))
    else:
        forbidden = {cfg_link["sha256"], rec_link["sha256"]}
        checked, conflicting_photos = _photos(
            root,
            [doc["assembly_label"], *(p["installed_photo"] for p in doc["placements"])],
            forbidden,
        )
        label, *photos = checked
        if label["status"] != "VERIFIED":
            global_issues.append(issue("assembly_label_unverified"))
        if not unit or not run:
            global_issues.append(issue("unit_or_run_not_selected"))
        if (
            doc["unit_id"] != unit
            or doc["run_id"] != run
            or doc["source"] != expected_source
        ):
            global_issues.append(issue("wrong_record_subject"))
        if (
            not _aware_time(doc["recorded_at"])
            or not _text(doc["operator_id"])
            or not all(_text(doc[k]) for k in (*ASSEMBLY, "unit_id", "run_id"))
            or doc["firmware"] is not None
            and not _text(doc["firmware"])
        ):
            global_issues.append(issue("missing_record_identity"))
        if not doc["inspection_complete"]:
            global_issues.append(issue("installation_record_incomplete"))
        for idx, row in enumerate(doc["placements"]):
            by_slot[row["slot_id"]].append(idx)
            if _text(row["piece_id"]):
                used_pieces[row["piece_id"].casefold()] += 1
        if 0 in conflicting_photos:
            global_issues.append(issue("assembly_label_reused_as_installation_photo"))
    parties_bound = doc is not None and not global_issues
    if parties_bound and any(doc[k] != config[k] for k in ASSEMBLY):
        global_issues.append(issue("recorded_configuration_mismatch", failed=True))
    rows = []
    for name in [*expected, *sorted(by_slot.keys() - expected.keys())]:
        rule = expected.get(name)
        indices = by_slot[name]
        problems = []
        source = None
        evidence = None
        if not indices:
            problems.append(issue("missing_installation_slot"))
        elif len(indices) > 1:
            problems.append(issue("duplicate_slot_record"))
        else:
            i = indices[0]
            observed = doc["placements"][i]
            source = {k: observed[k] for k in SUBJECT}
            evidence = photos[i]
            if not all(_text(source[k]) for k in SUBJECT):
                problems.append(issue("missing_installed_identity"))
            elif used_pieces[source["piece_id"].casefold()] > 1:
                problems.append(issue("reused_piece"))
            if evidence["status"] != "VERIFIED":
                problems.append(issue("missing_or_changed_installation_photo"))
            elif i + 1 in conflicting_photos:
                problems.append(issue("reused_installation_photo"))
            if parties_bound and not problems:
                if rule is None:
                    problems.append(issue("unexpected_installed_slot", failed=True))
                else:
                    fields = [
                        k
                        for k in SUBJECT
                        if rule[k] is not None and source[k] != rule[k]
                    ]
                    if fields:
                        problems.append(
                            {
                                **issue("installed_piece_mismatch", failed=True),
                                "fields": fields,
                            }
                        )
                    else:
                        installed.append(source["piece_id"])
        if not parties_bound:
            problems.append(issue("installation_record_unverified"))
        rows.append(
            {
                "slot_id": name,
                "expected": rule,
                "observed": source,
                "installed_photo": evidence,
                "status": _outcome(problems),
                "issues": problems,
            }
        )
    software = None
    if (
        "software_release_identity_sha256" in config
        or doc
        and doc.get("installed_software") is not None
    ):
        software = _installed_software(
            root, config.get("software_release_identity_sha256"), doc
        )
        if software["status"] != "PASS":
            global_issues.append(
                issue(
                    software["reason"],
                    failed=software["status"] == "FAIL" and parties_bound,
                )
            )
    all_issues = global_issues + [i for row in rows for i in row["issues"]]
    status = _outcome(all_issues)
    reason = next(
        (it["reason"] for it in all_issues if it["status"] == status),
        "documented_slots_match",
    )
    return {
        "schema": REPORT,
        "scope": "documented_assembly_installation",
        "status": status,
        "reason": reason,
        "source": doc.get("source") if doc else expected_source,
        **{k: doc.get(k) if doc else config[k] for k in ASSEMBLY},
        **{
            k: doc.get(k) if doc else None
            for k in ("unit_id", "run_id", "firmware", "recorded_at", "operator_id")
        },
        "configuration_sha256": cfg_link["sha256"],
        "expected_configuration": {k: config[k] for k in ASSEMBLY},
        "configuration_document": cfg_link,
        "installation": rec_link,
        "installation_sha256": rec_link["sha256"] if rec_link else None,
        "assembly_label": label,
        **({"installed_software": software} if software is not None else {}),
        "installed_piece_ids": installed,
        "slots": rows,
        "issues": global_issues,
        "release_status": "INCONCLUSIVE",
        "disposition": "human_review_only",
    }


def evaluate(
    config_ref,
    installation_ref=None,
    *,
    expected_config_sha256,
    evidence_root,
    expected_installation_sha256=None,
    expected_unit_id=None,
    expected_run_id=None,
    expected_source="hardware",
):
    """Retain all expected slots even when no unit or assembly record is available."""
    root = _root(evidence_root)
    config_link, raw = _read(root, config_ref, _sha(expected_config_sha256))
    config = validate_config(parse_input(raw))
    doc = link = None
    if expected_source not in ("hardware", "synthetic"):
        raise ValueError("Select an explicit assembly evidence source.")
    if installation_ref is not None:
        link, raw = _read(root, installation_ref, _sha(expected_installation_sha256))
        doc = _validate_record(parse_input(raw))
        if doc["configuration_document"] != config_link:
            raise ValueError(
                "Installation does not bind this independently frozen configuration."
            )
    elif expected_installation_sha256 is not None:
        raise ValueError("A pinned installation needs its file.")
    return _assess(
        config,
        config_link,
        doc,
        link,
        root,
        expected_source,
        expected_unit_id,
        expected_run_id,
    )


def replay(
    installation_ref,
    *,
    expected_installation_sha256,
    evidence_root,
    expected_config_sha256,
    expected_unit_id,
    expected_run_id,
    expected_source="hardware",
):
    """Reopen the station's pinned installation and independently pinned configuration."""
    root = _root(evidence_root)
    link, raw = _read(root, installation_ref, _sha(expected_installation_sha256))
    doc = _validate_record(parse_input(raw))
    config_link = doc["configuration_document"]
    if config_link["sha256"] != _sha(expected_config_sha256):
        raise ValueError("Wrong frozen assembly configuration.")
    _, raw = _read(root, config_link["ref"], expected_config_sha256)
    if expected_source not in ("hardware", "synthetic"):
        raise ValueError("Select an explicit assembly evidence source.")
    return _assess(
        validate_config(parse_input(raw)),
        config_link,
        doc,
        link,
        root,
        expected_source,
        expected_unit_id,
        expected_run_id,
    )
