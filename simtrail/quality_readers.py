"""Blinded repeat readings of frozen, locally verified grayscale acquisitions."""

import base64
import binascii
import hashlib
import re
from copy import deepcopy
from itertools import combinations
from pathlib import Path

from .inspection import _digest
from .quality_evidence import _portable_ref, _read_attachment

PLAN = "simtrail.reader-plan/1"
SEQUENCE = "simtrail.frame-sequence/1"
SHEET = "simtrail.reader-sheet/1"
IDENTITY = (
    "source",
    "unit_id",
    "firmware",
    "hardware_revision",
    "fixture_id",
    "fixture_revision",
)
MAX_PIXELS = 2 * 1024 * 1024
STUDY_BYTES = 64 * 1024 * 1024


def _text(value, limit=96):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value == value.strip()
        and value.isprintable()
    )


def _integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def _keys(value, required):
    return isinstance(value, dict) and set(value) == set(required)


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _validate_protocol(plan, id_field):
    if (
        not all(_text(plan[k]) for k in (*IDENTITY, id_field))
        or plan["source"] not in ("synthetic", "hardware")
        or not all(
            _text(plan[k], 2048) for k in ("stimulus_definition", "response_definition")
        )
        or not _integer(plan["deadline_ns"], 1, 2**63 - 1)
    ):
        raise ValueError(
            "Specify device identity, readable event definitions and a positive integer deadline."
        )
    readers = plan["readers"]
    if (
        not isinstance(readers, list)
        or not 2 <= len(readers) <= 16
        or not all(_text(r) for r in readers)
        or len({r.casefold() for r in readers}) != len(readers)
        or not _integer(plan["rounds"], 2, 16)
    ):
        raise ValueError("Declare 2–16 distinct readers and 2–16 rounds per reader.")


def validate_plan(plan):
    fields = {
        "schema",
        "study_id",
        "stimulus_definition",
        "response_definition",
        "deadline_ns",
        "readers",
        "rounds",
        "cases",
        *IDENTITY,
    }
    if not _keys(plan, fields) or plan["schema"] != PLAN:
        raise ValueError("Invalid reader plan schema or fields.")
    _validate_protocol(plan, "study_id")
    cases = plan["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= 64:
        raise ValueError("Declare 1–64 frozen acquisitions.")
    for c in cases:
        if (
            not _keys(c, {"case_id", "source_ref", "sha256"})
            or not _text(c["case_id"])
            or not _portable_ref(c["source_ref"])
            or not _sha(c["sha256"])
        ):
            raise ValueError(
                "Each case requires an ID, local relative reference and SHA-256."
            )
    for key in ("case_id", "source_ref", "sha256"):
        if len({c[key].casefold() for c in cases}) != len(cases):
            raise ValueError(f"Reused acquisition {key}.")
    return deepcopy(plan)


def _token(digest, reader, number, case_id):
    return _digest([digest, reader, number, case_id])


def _session(plan, reader, number):
    if reader not in plan["readers"] or not _integer(number, 1, plan["rounds"]):
        raise ValueError("Unknown reader or round.")


def case_token(plan, reader_id, round_number, case_id):
    plan = validate_plan(plan)
    _session(plan, reader_id, round_number)
    if case_id not in {c["case_id"] for c in plan["cases"]}:
        raise ValueError("Unknown case.")
    return _token(_digest(plan), reader_id, round_number, case_id)


def _verify_video(root, case, provenance):
    if (
        not _keys(provenance, {"index_ref", "sha256"})
        or provenance["index_ref"] != "index.json"
        or not _sha(provenance["sha256"])
    ):
        raise ValueError("Invalid video provenance.")
    path = Path(case["source_ref"])
    if path.name != "sequence.json":
        raise ValueError("Video evidence requires the bundle's sequence.json.")
    index_ref = (path.parent / "index.json").as_posix()
    digest, index, error = _read_attachment(root, index_ref, True)
    if error or digest != provenance["sha256"]:
        raise ValueError("Video index digest mismatch.")
    from .quality_video import verify_bundle

    directory = (root / path.parent).resolve(strict=True)
    if not directory.is_relative_to(root):
        raise ValueError("Video evidence is outside the evidence root.")
    result = verify_bundle(directory)
    if result["sequence_sha256"] != case["sha256"] or result["index_sha256"] != digest:
        raise ValueError("Video replay differs from frozen evidence.")
    return (
        result["source_sha256"],
        index["crop"]["start_frame"],
        index["crop"]["actual_end_exclusive"],
    )


def _sequence(root, plan, case, budget):
    digest, doc, error = _read_attachment(root, case["source_ref"], True)
    if error or digest != case["sha256"]:
        raise ValueError("Missing, oversized or modified acquisition.")
    fields = {"schema", "case_id", "clock_id", "width", "height", "frames", *IDENTITY}
    if (
        not isinstance(doc, dict)
        or not fields <= doc.keys() <= fields | {"video_provenance", "batch_binding"}
        or doc["schema"] != SEQUENCE
    ):
        raise ValueError("Invalid visible frame-sequence schema.")
    if (
        any(doc[k] != plan[k] for k in IDENTITY)
        or doc["case_id"] != case["case_id"]
        or not _text(doc["clock_id"])
    ):
        raise ValueError(
            "Case, device, firmware, fixture, source or acquisition clock mismatch."
        )
    if "batch_binding" in doc:
        binding = doc["batch_binding"]
        if (
            not _keys(binding, {"run_id", "registration_sha256"})
            or not _text(binding["run_id"])
            or not _sha(binding["registration_sha256"])
        ):
            raise ValueError("Invalid batch registration binding.")
    w, h, frames = doc["width"], doc["height"], doc["frames"]
    if (
        not _integer(w, 1, 8192)
        or not _integer(h, 1, 8192)
        or w * h > MAX_PIXELS
        or not isinstance(frames, list)
        or not 3 <= len(frames) <= 2048
    ):
        raise ValueError("Invalid dimensions or frame count.")
    size = w * h * len(frames)
    if size > budget:
        raise ValueError("Study exceeds its total decoded pixel budget.")
    pixels = hashlib.sha256(f"{w}x{h}:".encode())
    timestamps = []
    changed = []
    previous = None
    for frame in frames:
        if not _keys(frame, {"timestamp_ns", "gray8_b64"}):
            raise ValueError("Each timestamp must accompany its visible pixels.")
        timestamp, encoded = frame["timestamp_ns"], frame["gray8_b64"]
        if (
            not _integer(timestamp, 0, 2**63 - 1)
            or timestamps
            and timestamp <= timestamps[-1]
            or not isinstance(encoded, str)
            or len(encoded) != 4 * ((w * h + 2) // 3)
        ):
            raise ValueError("Invalid timestamp, order or grayscale buffer size.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Malformed grayscale pixels.") from exc
        if len(raw) != w * h:
            raise ValueError("Grayscale dimensions do not match the visible pixels.")
        pixels.update(raw)
        changed.append(previous is not None and raw != previous)
        previous = raw
        timestamps.append(timestamp)
    clip = (
        _verify_video(root, case, doc["video_provenance"])
        if "video_provenance" in doc
        else None
    )
    return doc, timestamps, changed, pixels.hexdigest(), size, clip


def _sources(plan, evidence_root, include_frames=False):
    try:
        root = (
            Path(evidence_root).resolve(strict=True)
            if evidence_root is not None
            else None
        )
    except (OSError, RuntimeError):
        root = None
    entries, seen, clips = {}, {}, {}
    remaining = STUDY_BYTES
    for case in plan["cases"]:
        cid = case["case_id"]
        try:
            if root is None or not root.is_dir():
                raise ValueError("Missing evidence directory.")
            doc, timestamps, changed, fingerprint, size, clip = _sequence(
                root, plan, case, remaining
            )
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            reason = (
                str(exc)
                if isinstance(exc, ValueError)
                else "Cannot read or replay local acquisition."
            )
            entries[cid] = {"status": "UNVERIFIED", "reason": reason}
            continue
        remaining -= size
        entry = {
            "status": "VERIFIED",
            "reason": "verified",
            "timestamps": timestamps,
            "changed": changed,
        }
        if "batch_binding" in doc:
            entry.update(
                batch_binding=doc["batch_binding"],
                pixel_sha256=fingerprint,
                clock_id=doc["clock_id"],
            )
        if clip and "batch_binding" in doc:
            entry["video_clip"] = {
                "source_sha256": clip[0],
                "start_frame": clip[1],
                "end_frame_exclusive": clip[2],
            }
        if include_frames:
            entry.update(width=doc["width"], height=doc["height"], frames=doc["frames"])
        entries[cid] = entry
        if fingerprint in seen:
            for duplicate in (cid, seen[fingerprint]):
                entries[duplicate] = {
                    "status": "UNVERIFIED",
                    "reason": "Identical visible acquisition reused across case IDs.",
                }
        else:
            seen[fingerprint] = cid
        if clip:
            video, start, end = clip
            for earlier_id, earlier_start, earlier_end in clips.get(video, []):
                if start < earlier_end and earlier_start < end:
                    for overlap in (cid, earlier_id):
                        entries[overlap] = {
                            "status": "UNVERIFIED",
                            "reason": "Overlapping frames reused from the same source video.",
                        }
            clips.setdefault(video, []).append((cid, start, end))
    return entries


def _public_sources(entries):
    return {
        key: {
            field: e[field]
            for field in (
                "status",
                "reason",
                "batch_binding",
                "clock_id",
                "pixel_sha256",
                "video_clip",
            )
            if field in e
        }
        for key, e in entries.items()
    }


def verify_sources(plan, *, evidence_root):
    return _public_sources(_sources(validate_plan(plan), evidence_root))


def reader_packet(plan, reader_id, round_number, *, evidence_root):
    plan = validate_plan(plan)
    _session(plan, reader_id, round_number)
    digest = _digest(plan)
    entries = _sources(plan, evidence_root, include_frames=True)
    cases = []
    for cid, entry in entries.items():
        if entry["status"] != "VERIFIED":
            raise ValueError(
                f"Cannot issue packet for incomplete evidence: {cid}: {entry['reason']}"
            )
        ticks = entry["timestamps"]
        frames = [
            {"elapsed_ns": tick - ticks[0], "gray8_b64": f["gray8_b64"]}
            for tick, f in zip(ticks, entry["frames"])
        ]
        cases.append(
            {
                "case_token": _token(digest, reader_id, round_number, cid),
                "width": entry["width"],
                "height": entry["height"],
                "frames": frames,
            }
        )
    return {
        "schema": "simtrail.reader-packet/1",
        "plan_sha256": digest,
        "reader_id": reader_id,
        "round_number": round_number,
        "stimulus_definition": plan["stimulus_definition"],
        "response_definition": plan["response_definition"],
        "cases": sorted(cases, key=lambda c: c["case_token"]),
    }


def _annotations(plan, sheets, digest):
    if (
        not isinstance(sheets, list)
        or len(sheets) > len(plan["readers"]) * plan["rounds"]
    ):
        raise ValueError("Supply one sheet per reader and round.")
    seen_sessions, seen_slots, result = set(), set(), {}
    for sheet in sheets:
        if (
            not _keys(
                sheet,
                {
                    "schema",
                    "plan_sha256",
                    "reader_id",
                    "round_number",
                    "session_id",
                    "annotations",
                },
            )
            or sheet["schema"] != SHEET
            or sheet["plan_sha256"] != digest
            or not _text(sheet["session_id"])
            or not isinstance(sheet["annotations"], list)
        ):
            raise ValueError("Invalid sheet or frozen study digest.")
        reader, number = sheet["reader_id"], sheet["round_number"]
        _session(plan, reader, number)
        slot = (reader, number)
        if slot in seen_slots or sheet["session_id"] in seen_sessions:
            raise ValueError("Duplicate reader round or reused reading session.")
        seen_slots.add(slot)
        seen_sessions.add(sheet["session_id"])
        lookup = {
            _token(digest, reader, number, c["case_id"]): c["case_id"]
            for c in plan["cases"]
        }
        for mark in sheet["annotations"]:
            if not _keys(
                mark, {"case_token", "stimulus_frame", "response_frame"}
            ) or not _sha(mark["case_token"]):
                raise ValueError("Invalid frame annotation.")
            cid = lookup.pop(mark["case_token"], None)
            if cid is None:
                raise ValueError("Duplicate, foreign or changed case token.")
            result[(reader, number, cid)] = mark
    return result


def _score(mark, evidence, threshold):
    def missing(reason):
        return {
            "status": "INCONCLUSIVE",
            "reason": reason,
            "point_ns": None,
            "lower_ns": None,
            "upper_ns": None,
        }

    if evidence["status"] != "VERIFIED":
        return missing("unverified_source")
    if mark is None:
        return missing("missing_annotation")
    s, r = mark["stimulus_frame"], mark["response_frame"]
    if s is None or r is None:
        return missing("unreadable_or_unmarked_event")
    ticks = evidence["timestamps"]
    if not all(_integer(i, 1, len(ticks) - 1) for i in (s, r)) or r < s:
        return missing("invalid_frame_order_or_missing_preceding_frame")
    if not evidence["changed"][s] or not evidence["changed"][r]:
        return missing("no_visible_change_from_preceding_frame")
    # Conservative closed interval, assuming the named response follows its stimulus.
    lower, upper = max(0, ticks[r - 1] - ticks[s]), ticks[r] - ticks[s - 1]
    status = (
        "PASS"
        if upper <= threshold
        else "FAIL"
        if lower > threshold
        else "INCONCLUSIVE"
    )
    return {
        "status": status,
        "reason": "threshold_overlap"
        if status == "INCONCLUSIVE"
        else "interval_decisive",
        "point_ns": ticks[r] - ticks[s],
        "lower_ns": lower,
        "upper_ns": upper,
    }


def _decisions(rows):
    statuses = {r["status"] for r in rows if r["point_ns"] is not None}
    return {
        "decision_conflict": {"PASS", "FAIL"} <= statuses,
        "decision_disagreement": len(statuses) > 1,
    }


def evaluate(plan, sheets, *, evidence_root):
    plan = validate_plan(plan)
    digest = _digest(plan)
    marks = _annotations(plan, sheets, digest)
    sources = _sources(plan, evidence_root)
    readers, rounds = plan["readers"], plan["rounds"]
    cases = []
    scored = 0
    for case in plan["cases"]:
        cid = case["case_id"]
        reads, by_reader, within, between = [], {}, [], []
        for reader in readers:
            rows = []
            for number in range(1, rounds + 1):
                mark = marks.get((reader, number, cid))
                row = {
                    "reader_id": reader,
                    "round_number": number,
                    "stimulus_frame": mark["stimulus_frame"] if mark else None,
                    "response_frame": mark["response_frame"] if mark else None,
                    **_score(mark, sources[cid], plan["deadline_ns"]),
                }
                rows.append(row)
            by_reader[reader] = rows
            reads.extend(rows)
            points = [r["point_ns"] for r in rows if r["point_ns"] is not None]
            scored += len(points)
            within.append(
                {
                    "reader_id": reader,
                    "scored_reads": len(points),
                    "expected_reads": rounds,
                    "point_spread_ns": max(points) - min(points)
                    if len(points) >= 2
                    else None,
                    **_decisions(rows),
                }
            )
        for a, b in combinations(readers, 2):
            pairs = [
                (x, y)
                for x, y in zip(by_reader[a], by_reader[b])
                if x["point_ns"] is not None and y["point_ns"] is not None
            ]
            flags = [_decisions(pair) for pair in pairs]
            between.append(
                {
                    "reader_ids": [a, b],
                    "paired_rounds": len(pairs),
                    "expected_rounds": rounds,
                    "max_point_difference_ns": max(
                        (abs(x["point_ns"] - y["point_ns"]) for x, y in pairs),
                        default=None,
                    ),
                    "decision_conflict": any(f["decision_conflict"] for f in flags),
                    "decision_disagreement": any(
                        f["decision_disagreement"] for f in flags
                    ),
                }
            )
        cases.append(
            {
                **case,
                "reads": reads,
                "within_reader": within,
                "between_readers": between,
                **_decisions(reads),
            }
        )
    expected = len(cases) * len(readers) * rounds
    return {
        "schema": "simtrail.reader-study-report/1",
        "study_id": plan["study_id"],
        "plan_sha256": digest,
        **{
            k: plan[k]
            for k in (*IDENTITY, "stimulus_definition", "response_definition")
        },
        "deadline_ns": plan["deadline_ns"],
        "status": "COMPLETE" if scored == expected else "INCOMPLETE",
        "disposition": "reader_study_only",
        "sources": _public_sources(sources),
        "expected_reads": expected,
        "scored_reads": scored,
        "missing_reads": expected - scored,
        "cases": cases,
    }
