"""Review a frozen unit acceptance checklist against the current station archives."""

import re
from copy import deepcopy

from .inspection import _digest
from .quality import SOURCES, STATUSES
from .quality_readers import _keys, _sha, _text

PLAN = "simtrail.dossier-plan/1"
REPORT = "simtrail.dossier-report/1"
ITEM = {
    "id",
    "label",
    "source",
    "stage",
    "scope",
    "piece_id",
    "owner",
    "action",
    "binding",
    "pending_reason",
}
BINDING = {
    "station",
    "profile",
    "plan_sha256",
    "check_id",
    "firmware",
    "evidence_unit_id",
}


def _name(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", value) is not None
    )


def _requirement(item):
    if (
        not (_keys(item, ITEM) or _keys(item, ITEM | {"use"}))
        or not _name(item["id"])
        or item["source"] not in SOURCES
        or item["scope"] not in ("unit", "piece", "release")
        or (item["scope"] == "release") != (item["source"] == "software-release")
        or item.get("use", "required") not in ("required", "reference")
        or item["source"] == "hardware"
        and item.get("use") == "reference"
    ):
        raise ValueError(
            "Invalid required dossier item, evidence source or inspection scope."
        )
    if (
        not all(_text(item[k], 256) for k in ("stage", "owner", "label"))
        or not _text(item["action"], 2048)
        or item["piece_id"] is not None
        and (item["scope"] != "piece" or not _text(item["piece_id"], 256))
    ):
        raise ValueError(
            "Name the stage, operator role and next action for each required item."
        )
    binding = item["binding"]
    if binding is None:
        if not _text(item["pending_reason"], 2048):
            raise ValueError(
                "Retain the explicit reason a required check has no approved method."
            )
        return
    if (
        item["pending_reason"] is not None
        or not _keys(binding, BINDING)
        or not all(_text(binding[k], 256) for k in ("station", "profile", "firmware"))
        or not _sha(binding["plan_sha256"])
        or not _name(binding["check_id"])
        or binding["check_id"].casefold() == "capture.validation"
    ):
        raise ValueError(
            "Pin the station, complete quality plan, check ID and firmware for executable checks."
        )
    if item["scope"] == "release" and (
        not _sha(binding["evidence_unit_id"]) or binding["firmware"] == "@unit"
    ):
        raise ValueError(
            "Pin the release identity digest and exact tested software version for a software-release requirement."
        )
    ref = binding["evidence_unit_id"]
    if ref is not None and (not _text(ref, 256) or item["source"] == "hardware"):
        raise ValueError("Hardware checks use only the actual dossier unit.")


def validate_plan(plan):
    fields = {
        "schema",
        "model",
        "hardware_revision",
        "configuration",
        "firmware",
        "unit_id",
        "requirements",
    }
    if (
        not isinstance(plan, dict)
        or not fields
        <= plan.keys()
        <= fields | {"configuration_requirement_id", "configuration_sha256"}
        or plan["schema"] != PLAN
    ):
        raise ValueError("Invalid dossier plan schema or fields.")
    if (
        not all(
            _text(plan[k], 256) for k in ("model", "hardware_revision", "configuration")
        )
        or plan["unit_id"] is not None
        and not _text(plan["unit_id"], 256)
    ):
        raise ValueError(
            "Declare the model, revision, assembly configuration and actual unit or null."
        )
    firmware = plan["firmware"]
    if (
        not _keys(firmware, {"mode", "value"})
        or firmware["mode"] not in ("exact", "pending", "not-applicable")
        or (
            not _text(firmware["value"], 256) or firmware["value"] == "@unit"
            if firmware["mode"] == "exact"
            else firmware["value"] is not None
        )
    ):
        raise ValueError(
            "Choose exact firmware with its identifier, or pending/not-applicable with null."
        )
    items = plan["requirements"]
    if not isinstance(items, list) or not 1 <= len(items) <= 512:
        raise ValueError("Freeze a nonempty checklist of at most 512 required items.")
    ids, bindings = set(), set()
    for item in items:
        _requirement(item)
        ident = item["id"].casefold()
        if ident in ids:
            raise ValueError("Duplicate required dossier ID.")
        ids.add(ident)
        b = item["binding"]
        if b is not None:
            sign = (
                item["source"],
                item["piece_id"],
                b["evidence_unit_id"],
                b["plan_sha256"],
                b["check_id"].casefold(),
            )
            if sign in bindings:
                raise ValueError(
                    "The same station check cannot be counted twice for the same subject."
                )
            bindings.add(sign)
    if not any(r.get("use", "required") == "required" for r in items):
        raise ValueError("At least one checklist item must be required.")
    witness = plan.get("configuration_requirement_id")
    if witness is not None and not any(
        r["id"] == witness and r["source"] == "hardware" and r["scope"] == "unit"
        for r in items
    ):
        raise ValueError(
            "The selected assembly check must name an existing unit-level hardware requirement."
        )
    if plan.get("configuration_sha256") is not None and not _sha(
        plan["configuration_sha256"]
    ):
        raise ValueError("Pin the approved configuration file by its SHA-256.")
    return deepcopy(plan)


def plan_digest(plan):
    return _digest(validate_plan(plan))


def _pending(plan, item):
    if item["binding"] is None:
        return "method_pending"
    if plan["unit_id"] is None and item["binding"]["evidence_unit_id"] is None:
        return "awaiting_unit"
    if item["scope"] == "piece" and item["piece_id"] is None:
        return "awaiting_piece"
    if item["binding"]["firmware"] == "@unit" and plan["firmware"]["mode"] != "exact":
        return "firmware_pending"
    return None


def _row(plan, item, evidence):
    row = {
        **item,
        "use": item.get("use", "required"),
        "status": "INCONCLUSIVE",
        "reason": _pending(plan, item),
        "selected_status": None,
        "station_status": None,
        "record_id": None,
        "chain": [],
        "evidence": {},
    }
    if row["reason"]:
        return row
    if not isinstance(evidence, dict):
        row["reason"] = "station_evidence_missing"
        return row
    row["evidence"] = deepcopy(evidence)
    selected, station = evidence.get("selected_status"), evidence.get("station_status")
    record, chain = evidence.get("record_id"), evidence.get("chain")
    row.update(
        selected_status=selected if selected in STATUSES else None,
        station_status=station if station in STATUSES else None,
        record_id=record if _sha(record) else None,
        chain=deepcopy(chain) if isinstance(chain, list) else [],
    )
    status = evidence.get("status")
    reason = evidence.get("reason")
    row["reason"] = reason if _text(reason, 2048) else "station_evidence_unverified"
    if status == "INCONCLUSIVE":
        return row
    if (
        not _sha(record)
        or not isinstance(chain, list)
        or not chain
        or not isinstance(chain[-1], dict)
        or chain[-1].get("record_id") != record
    ):
        row["reason"] = "station_evidence_unverified"
        return row
    if status == "PASS" and selected == "PASS" and station == "PASS":
        row["status"] = "PASS"
    elif status == "FAIL" and selected == "FAIL" and station == "FAIL":
        row["status"] = "FAIL"
    else:
        row["reason"] = (
            "whole_station_not_passed"
            if selected == "PASS" and station in ("FAIL", "INCONCLUSIVE")
            else "station_evidence_unverified"
        )
    return row


def _installed(plan, rows):
    selected = next(
        (r for r in rows if r["id"] == plan.get("configuration_requirement_id")), None
    )
    if selected is None:
        return False
    audit = selected["evidence"].get("as_built")
    if selected["status"] != "PASS":
        return False
    expected = {k: plan[k] for k in ("model", "hardware_revision", "configuration")}
    valid = (
        isinstance(audit, dict)
        and audit.get("schema") == "simtrail.as-built-report/1"
        and audit.get("source") == "hardware"
        and plan.get("configuration_sha256") is not None
        and all(audit.get(k) == plan[k] for k in ("unit_id", "configuration_sha256"))
        and audit.get("expected_configuration") == expected
        and audit.get("run_id") == selected["chain"][-1].get("run_id")
        and _text(audit.get("run_id"), 256)
        and (
            plan["firmware"]["mode"] != "exact"
            or audit.get("firmware") == plan["firmware"]["value"]
        )
    )
    if (
        valid
        and plan["firmware"]["mode"] == "not-applicable"
        and audit.get("firmware") is not None
    ):
        valid = False
    if valid and audit.get("status") == "FAIL":
        selected.update(status="FAIL", reason="as_built_mismatch")
        return False
    parts = audit.get("installed_piece_ids") if valid else None
    if (
        not valid
        or any(audit.get(k) != v for k, v in expected.items())
        or audit.get("status") != "PASS"
        or not isinstance(parts, list)
        or not parts
        or not all(_text(p, 256) for p in parts)
        or len(set(parts)) != len(parts)
    ):
        selected.update(status="INCONCLUSIVE", reason="configuration_unverified")
        return False
    slots = audit.get("slots")
    installed = {}
    for slot in slots if isinstance(slots, list) else []:
        if (
            isinstance(slot, dict)
            and slot.get("status") == "PASS"
            and isinstance(slot.get("observed"), dict)
        ):
            part = slot["observed"]
            if _text(part.get("piece_id"), 256):
                installed[part["piece_id"]] = part
    if set(installed) != set(parts):
        selected.update(status="INCONCLUSIVE", reason="configuration_unverified")
        return False
    for row in rows:
        if (
            row["source"] != "hardware"
            or row["scope"] != "piece"
            or row["status"] != "PASS"
        ):
            continue
        piece = installed.get(row["piece_id"])
        ident = row["evidence"].get("identity") or {}
        if not piece or not all(
            _text(ident.get(k), 256) and ident[k] == piece.get(k)
            for k in ("piece_id", "lot_id", "part_id", "side")
        ):
            row.update(status="INCONCLUSIVE", reason="piece_not_in_verified_assembly")
    return True


def _apply_release_binding(plan, rows, configured):
    """Attribute a separately scored release to an actual unit only after installation replay."""
    if plan["unit_id"] is None:
        return
    assembly = next(
        (r for r in rows if r["id"] == plan.get("configuration_requirement_id")), None
    )
    audit = assembly["evidence"].get("as_built", {}) if assembly else {}
    installed = audit.get("installed_software") or {}
    for row in rows:
        if row["source"] != "software-release" or row["status"] not in ("PASS", "FAIL"):
            continue
        if installed.get("status") == "FAIL":
            row.update(status="INCONCLUSIVE", reason="installed_release_mismatch")
            continue
        if (
            not configured
            or plan["firmware"]["mode"] != "exact"
            or installed.get("status") != "PASS"
        ):
            row.update(status="INCONCLUSIVE", reason="installed_release_unverified")
        elif row["binding"]["evidence_unit_id"] != installed.get(
            "release_identity_sha256"
        ):
            row.update(status="INCONCLUSIVE", reason="installed_release_mismatch")


def _unreviewed_weighing(rows):
    """Keep each selected quantity's verdict and count its acquisition just once."""
    groups = {}
    for row in rows:
        weighing = (
            row["evidence"].get("static_weighing")
            if row["source"] == "hardware"
            else None
        )
        if weighing and "registered_outcomes" in weighing:
            key = (
                weighing["station_policy_sha256"],
                weighing["acquisition_id"],
                weighing["raw_sha256"],
            )
            groups.setdefault(key, []).append(weighing)
    unreviewed = set()
    for members in groups.values():
        registered = members[0]["registered_outcomes"]
        selected = {member["criterion"] for member in members}
        missing = {
            name: status for name, status in registered.items() if name not in selected
        }
        if missing:
            for member in members:
                member["unreviewed_registered_criteria"] = dict(missing)
            unreviewed.update(missing.values())
    return unreviewed


def _counts(rows):
    return {status: sum(r["status"] == status for r in rows) for status in STATUSES}


def evaluate(plan, *, stations, expected_plan_sha256):
    """Reopen station evidence for each frozen requirement under a separately supplied plan pin."""
    plan = validate_plan(plan)
    pin = _digest(plan)
    if not _sha(expected_plan_sha256) or expected_plan_sha256 != pin:
        raise ValueError(
            "Dossier plan differs from its independently selected canonical SHA-256."
        )
    if not isinstance(stations, dict):
        raise TypeError("Choose local station contexts keyed by station name.")
    evidence = {}
    if any(_pending(plan, r) is None for r in plan["requirements"]):
        from .dossier_evidence import review_requirements

        evidence = review_requirements(plan, stations=stations)
    rows = [_row(plan, r, evidence.get(r["id"])) for r in plan["requirements"]]
    used = {}
    for row in rows:
        if row["record_id"] is None or row["binding"] is None:
            continue
        key = (row["record_id"], row["binding"]["check_id"])
        used.setdefault(key, []).append(row)
    for group in used.values():
        if len(group) > 1:
            for row in group:
                row.update(status="INCONCLUSIVE", reason="reused_station_result")
    configured = _installed(plan, rows)
    _apply_release_binding(plan, rows, configured)
    required = [r for r in rows if r["use"] == "required"]
    references = [r for r in rows if r["use"] == "reference"]
    sources = tuple(
        s
        for s in SOURCES
        if s != "software-release" or any(r["source"] == s for r in rows)
    )
    by_source = {s: _counts([r for r in required if r["source"] == s]) for s in sources}
    ref_sources = {
        s: _counts([r for r in references if r["source"] == s]) for s in sources
    }
    counts = _counts(required)
    reasons = []
    if counts["FAIL"]:
        reasons.append("required_failure")
    if any(
        r["station_status"] == "FAIL"
        and (r["source"] != "software-release" or r["status"] == "FAIL")
        for r in required
    ):
        reasons.append("station_failure")
    if counts["INCONCLUSIVE"]:
        reasons.append("required_evidence_missing")
    if plan["unit_id"] is None:
        reasons.append("awaiting_unit")
    if plan["firmware"]["mode"] == "pending":
        reasons.append("firmware_pending")
    hardware = [r for r in required if r["source"] == "hardware"]
    unreviewed = _unreviewed_weighing(hardware)
    if unreviewed:
        reasons.append("unreviewed_registered_weighing")
    if "FAIL" in unreviewed:
        reasons.append("unreviewed_weighing_failure")
    if not hardware:
        reasons.append("no_hardware_requirements")
    elif not any(r["scope"] == "unit" for r in hardware):
        reasons.append("no_unit_hardware_requirement")
    if hardware and not configured:
        reasons.append(
            "configuration_unverified"
            if plan.get("configuration_requirement_id")
            else "configuration_check_missing"
        )
    if (
        "required_failure" in reasons
        or "station_failure" in reasons
        or "FAIL" in unreviewed
    ):
        status = "BLOCKED"
    elif not hardware and not counts["INCONCLUSIVE"]:
        status = "EVIDENCE_ONLY"
    elif reasons:
        status = "HOLD"
    else:
        status = "READY_FOR_HUMAN_REVIEW"
        reasons.append("human_review_required")
    return {
        "schema": REPORT,
        "plan_sha256": pin,
        **{
            k: plan[k]
            for k in (
                "model",
                "hardware_revision",
                "configuration",
                "firmware",
                "unit_id",
            )
        },
        "status": status,
        "configuration_requirement_id": plan.get("configuration_requirement_id"),
        "configuration_sha256": plan.get("configuration_sha256"),
        "physical_status": "READY_FOR_HUMAN_REVIEW"
        if status == "READY_FOR_HUMAN_REVIEW"
        else "BLOCKED"
        if plan["unit_id"]
        and (
            "FAIL" in unreviewed
            or any(
                r["status"] == "FAIL" or r["station_status"] == "FAIL" for r in hardware
            )
        )
        else "HOLD",
        "disposition": "human_review_only",
        "counts": counts,
        "by_source": by_source,
        "reference_counts": _counts(references),
        "reference_by_source": ref_sources,
        "reference_issues": [r["id"] for r in references if r["status"] != "PASS"],
        "readiness_reasons": reasons,
        "blockers": [r["id"] for r in required if r["status"] != "PASS"],
        "requirements": rows,
    }
