"""Replay blinded frame evidence against an independently pinned trial registration."""

import hashlib
from copy import deepcopy
from pathlib import Path

from . import quality_readers as readers
from .inspection import _digest
from .quality_evidence import _portable_ref, _read_attachment
from .quality_readers import IDENTITY, _integer, _keys, _sha, _text, _validate_protocol

REGISTRATION = "simtrail.reader-batch-registration/1"
CALIBRATION = "simtrail.reader-calibration/1"
REPORT = "simtrail.reader-batch-report/1"
PROTOCOL = (
    *IDENTITY,
    "stimulus_definition",
    "response_definition",
    "deadline_ns",
    "readers",
    "rounds",
)
MAX_NS = 2**63 - 1


def _file(value, extra=()):
    return (
        _keys(value, {"ref", "sha256", *extra})
        and _portable_ref(value["ref"])
        and _sha(value["sha256"])
    )


def validate_registration(registration):
    fields = {
        "schema",
        "run_id",
        *PROTOCOL,
        "trial_ids",
        "statistic",
        "error_bound_ns",
        "calibration",
    }
    if not _keys(registration, fields) or registration["schema"] != REGISTRATION:
        raise ValueError("Invalid batch registration schema or fields.")
    _validate_protocol(registration, "run_id")
    trials = registration["trial_ids"]
    if (
        not isinstance(trials, list)
        or not 1 <= len(trials) <= 64
        or not all(_text(t) for t in trials)
        or len({t.casefold() for t in trials}) != len(trials)
    ):
        raise ValueError("Register 1–64 distinct trial IDs before recording.")
    if registration["statistic"] not in ("p90", "p95"):
        raise ValueError("Choose nearest-rank p90 or p95.")
    bound = registration["error_bound_ns"]
    if bound is not None and not _integer(bound, 0, MAX_NS):
        raise ValueError(
            "Specify a nonnegative total latency error bound in ns or null."
        )
    calibration = registration["calibration"]
    if registration["source"] == "hardware" and bound is not None:
        if not _file(calibration, {"calibration_id"}) or not _text(
            calibration["calibration_id"]
        ):
            raise ValueError(
                "A known hardware bound requires a frozen calibration descriptor."
            )
    elif calibration is not None:
        raise ValueError(
            "Only a known hardware error bound uses a calibration descriptor."
        )
    return deepcopy(registration)


def policy_digest(registration):
    policy = validate_registration(registration)
    del policy["run_id"]
    return _digest(policy)


def _check_calibration(reg, evidence_root, sources):
    bound, attached = reg["error_bound_ns"], reg["calibration"]
    if bound is None or reg["source"] == "synthetic":
        return {
            "calibration_id": None,
            "status": "NOT_APPLICABLE",
            "reason": "unknown_error_bound"
            if bound is None
            else "synthetic_assumption",
        }
    result = {
        "calibration_id": attached["calibration_id"],
        "status": "UNVERIFIED",
        "ref": attached["ref"],
        "sha256": attached["sha256"],
    }
    try:
        if evidence_root is None:
            raise ValueError("Missing calibration evidence directory.")
        root = Path(evidence_root).resolve(strict=True)
        sha, doc, error = _read_attachment(root, attached["ref"], True)
        fields = {
            "schema",
            "calibration_id",
            *IDENTITY,
            "error_bound_ns",
            "basis",
            "clock_id",
            "certificate",
        }
        if (
            error
            or sha != attached["sha256"]
            or not _keys(doc, fields)
            or doc["schema"] != CALIBRATION
        ):
            raise ValueError("Changed or invalid calibration descriptor.")
        if (
            doc["calibration_id"] != attached["calibration_id"]
            or any(reg[k] != doc[k] for k in IDENTITY)
            or not _integer(doc["error_bound_ns"], 0, MAX_NS)
            or doc["error_bound_ns"] != bound
            or not _text(doc["clock_id"])
            or not _text(doc["basis"], 2048)
            or not _file(doc["certificate"])
        ):
            raise ValueError(
                "Calibration identity or error bound does not match the registration."
            )
        result["clock_id"] = doc["clock_id"]
        if any(
            s.get("clock_id") != doc["clock_id"]
            for s in sources.values()
            if s["status"] == "VERIFIED"
        ):
            raise ValueError("Calibration clock differs from the acquisition clock.")
        cert = doc["certificate"]
        if cert["ref"] == attached["ref"] or cert["sha256"] in (
            sha,
            hashlib.sha256(b"").hexdigest(),
        ):
            raise ValueError("A separate nonempty calibration record is required.")
        cert_sha, _, _ = _read_attachment(root, cert["ref"], False)
        if cert_sha != cert["sha256"]:
            raise ValueError("Calibration certificate bytes changed.")
        result.update(
            status="VERIFIED",
            reason="descriptor_and_certificate_hash_matched",
            certificate=cert,
            basis=doc["basis"],
        )
    except (OSError, ValueError, RuntimeError) as exc:
        result["reason"] = (
            str(exc) if isinstance(exc, ValueError) else "Calibration file unavailable."
        )
    return result


def _interval(lower, upper, deadline, reason=None):
    if lower is None:
        return {
            "status": "INCONCLUSIVE",
            "lower_ns": None,
            "upper_ns": None,
            "reason": reason,
        }
    status = (
        "PASS" if upper <= deadline else "FAIL" if lower > deadline else "INCONCLUSIVE"
    )
    return {
        "status": status,
        "lower_ns": lower,
        "upper_ns": upper,
        "reason": "threshold_overlap"
        if status == "INCONCLUSIVE"
        else "interval_decisive",
    }


def evaluate(
    registration_bytes,
    reader_plan,
    sheets,
    *,
    expected_registration_sha256,
    evidence_root,
):
    """Hash the registration bytes, then re-evaluate the original frames and annotations."""
    from .intake import parse_input

    if (
        not isinstance(registration_bytes, bytes)
        or len(registration_bytes) > 2_000_000
        or not _sha(expected_registration_sha256)
        or hashlib.sha256(registration_bytes).hexdigest()
        != expected_registration_sha256
    ):
        raise ValueError(
            "Registration bytes differ from the independently trusted digest."
        )
    reg = validate_registration(parse_input(registration_bytes))
    plan = readers.validate_plan(reader_plan)
    if plan["study_id"] != reg["run_id"] or any(plan[k] != reg[k] for k in PROTOCOL):
        raise ValueError(
            "Reader plan differs from the registered run, identity or reading protocol."
        )
    if {c["case_id"] for c in plan["cases"]} - set(reg["trial_ids"]):
        raise ValueError("Unregistered trial in reader plan.")
    reconstruction = readers.evaluate(plan, sheets, evidence_root=evidence_root)
    cases = {c["case_id"]: c for c in reconstruction["cases"]}
    calibration = _check_calibration(reg, evidence_root, reconstruction["sources"])
    binding = {
        "run_id": reg["run_id"],
        "registration_sha256": expected_registration_sha256,
    }
    deadline, count = reg["deadline_ns"], len(reg["trial_ids"])
    rank = (int(reg["statistic"][1:]) * count + 99) // 100
    trials = []
    for cid in reg["trial_ids"]:
        case = cases.get(cid)
        source = reconstruction["sources"].get(cid, {})
        rows = case["reads"] if case else []
        scored = [r for r in rows if r["point_ns"] is not None]
        expected = len(reg["readers"]) * reg["rounds"]
        reason = "measured"
        if case is None:
            reason = "missing_trial"
        elif source.get("status") != "VERIFIED":
            reason = "unverified_source"
        elif source.get("batch_binding") != binding:
            reason = "batch_binding_mismatch"
        elif len(scored) != expected:
            reason = "incomplete_readings"
        lower, upper = None, None
        if reason == "measured":
            lower = min(r["lower_ns"] for r in scored)
            upper = max(r["upper_ns"] for r in scored)
        absent = {
            (r["reader_id"], r["round_number"]): r["reason"]
            for r in rows
            if r["point_ns"] is None
        }
        missing = []
        for reader in reg["readers"]:
            for number in range(1, reg["rounds"] + 1):
                gap = (
                    absent.get((reader, number))
                    if reason in ("measured", "incomplete_readings")
                    else reason
                )
                if gap:
                    missing.append(
                        {"reader_id": reader, "round_number": number, "reason": gap}
                    )
        trial = {
            "case_id": cid,
            "status": _interval(lower, upper, deadline, reason)["status"],
            "reason": reason,
            "lower_ns": lower,
            "upper_ns": upper,
            "scored_reads": expected - len(missing),
            "expected_reads": expected,
            "missing_reads": missing,
            "source_reason": source.get("reason"),
        }
        if case:
            trial.update(source_ref=case["source_ref"], source_sha256=case["sha256"])
        for key in ("clock_id", "pixel_sha256", "video_clip"):
            if key in source:
                trial[key] = source[key]
        trials.append(trial)
    eligible = [t for t in trials if t["lower_ns"] is not None]
    frame = _interval(None, None, deadline, "incomplete_registered_trials")
    if len(eligible) == count:
        # The order statistic is monotone in every coordinate. Sort endpoints independently.
        frame = _interval(
            sorted(t["lower_ns"] for t in trials)[rank - 1],
            sorted(t["upper_ns"] for t in trials)[rank - 1],
            deadline,
        )
    bound = reg["error_bound_ns"]
    adjusted = _interval(None, None, deadline, frame["reason"])
    if bound is None:
        adjusted = _interval(None, None, deadline, "unknown_error_bound")
    elif calibration["status"] == "UNVERIFIED":
        adjusted = _interval(None, None, deadline, "unverified_calibration")
    elif frame["lower_ns"] is not None:
        adjusted = _interval(
            max(0, frame["lower_ns"] - bound), frame["upper_ns"] + bound, deadline
        )
    physical = (
        dict(adjusted)
        if reg["source"] == "hardware"
        else _interval(None, None, deadline, "synthetic_source")
    )
    return {
        "schema": REPORT,
        **{k: reg[k] for k in ("run_id", *PROTOCOL, "statistic", "error_bound_ns")},
        "registration_sha256": expected_registration_sha256,
        "policy_sha256": policy_digest(reg),
        "plan_sha256": reconstruction["plan_sha256"],
        "calibration": calibration,
        "rank": rank,
        "eligible_trials": len(eligible),
        "expected_trials": count,
        "trials": trials,
        "frame": frame,
        "adjusted": adjusted,
        "physical": physical,
        "status": adjusted["status"],
        "disposition": "criterion_only",
    }
