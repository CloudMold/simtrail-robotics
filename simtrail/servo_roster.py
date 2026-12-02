"""Check independently read servos against a frozen, single-rate wiring plan."""

from collections import defaultdict

from .intake import parse_input
from .quality_readers import _integer, _keys, _sha
from .reader_batch_evidence import _read, _reference, _root
from .servo_evidence import _text, replay_servo

SCHEMA = "simtrail.servo-roster/1"
OBSERVATIONS = "simtrail.servo-roster-observations/1"
REPORT = "simtrail.servo-roster-report/1"
MAX_SLOTS = 256
SLOT_FIELDS = {
    "slot_id",
    "part_id",
    "side",
    "piece_id",
    "lot_id",
    "bus_id",
    "group_id",
    "expected_model_number",
    "expected_primary_id",
    "expected_baudrate",
}
EXPECTED = {
    "expected_model_number": ("observed_model_number", 0, 65535),
    "expected_primary_id": ("observed_id", 0, 252),
    "expected_baudrate": ("baudrate", 1, 100_000_000),
}


def validate_roster(plan):
    if (
        not _keys(plan, {"schema", "source", "unit_id", "assembly_revision", "slots"})
        or plan["schema"] != SCHEMA
        or plan["source"] not in ("hardware", "synthetic")
        or not _text(plan["assembly_revision"])
        or plan["unit_id"] is not None
        and not _text(plan["unit_id"])
        or not isinstance(plan["slots"], list)
        or not 1 <= len(plan["slots"]) <= MAX_SLOTS
    ):
        raise ValueError(
            "Declare the assembly, revision, source and expected servo slots."
        )
    seen = set()
    bus_names = {}
    for slot in plan["slots"]:
        if not _keys(slot, SLOT_FIELDS) or not all(
            _text(slot[k]) for k in ("slot_id", "part_id", "side")
        ):
            raise ValueError(
                "Each expected slot needs a distinct slot identifier and component identity."
            )
        for k in ("bus_id", "group_id", "piece_id", "lot_id"):
            if slot[k] is not None and not _text(slot[k]):
                raise ValueError(
                    "Use a declared bus, group, piece or lot identifier or null."
                )
        for k, (_, lo, hi) in EXPECTED.items():
            if slot[k] is not None and not _integer(slot[k], lo, hi):
                raise ValueError(f"Invalid {k} for this slot.")
        sid = slot["slot_id"].casefold()
        if sid in seen:
            raise ValueError("Repeated or case-ambiguous slot identifier.")
        seen.add(sid)
        bus = slot["bus_id"]
        if bus is not None and bus_names.setdefault(bus.casefold(), bus) != bus:
            raise ValueError(
                "Use consistent bus identifier spelling across the wiring plan."
            )
    return plan


def _observations(doc, pin):
    if (
        not _keys(doc, {"schema", "roster_sha256", "slots"})
        or doc["schema"] != OBSERVATIONS
        or doc["roster_sha256"] != pin
        or not isinstance(doc["slots"], list)
        or len(doc["slots"]) > MAX_SLOTS
    ):
        raise ValueError(
            "Returned observations must reference this exact frozen roster."
        )
    entries = defaultdict(list)
    for entry in doc["slots"]:
        if not _keys(entry, {"slot_id", "evidence"}) or not _text(entry["slot_id"]):
            raise ValueError(
                "Each observation needs a slot identifier and evidence link or null."
            )
        link = entry["evidence"]
        entries[entry["slot_id"]].append(_reference(link) if link is not None else None)
    return entries


def _replay(link, root):
    return replay_servo(
        link["ref"], expected_index_sha256=link["sha256"], evidence_root=root
    )


def evaluate(
    roster_ref,
    observations_ref=None,
    *,
    expected_roster_sha256,
    evidence_root,
    expected_observations_sha256=None,
):
    """Report configuration compatibility on declared segments. No hardware I/O."""
    root = _root(evidence_root)
    if not _sha(expected_roster_sha256):
        raise ValueError("Supply the independently frozen roster SHA-256.")
    roster_link, raw = _read(root, roster_ref, expected_roster_sha256)
    plan = validate_roster(parse_input(raw))
    entries = {}
    observations_link = None
    if observations_ref is not None:
        observations_link, raw = _read(
            root, observations_ref, expected_observations_sha256
        )
        entries = _observations(parse_input(raw), expected_roster_sha256)
    elif expected_observations_sha256 is not None:
        raise ValueError("Observations digest supplied without its file.")
    rows = {
        s["slot_id"]: {**s, "evidence": None, "observed": None, "issues": []}
        for s in plan["slots"]
    }
    issues = []
    blocked = set()
    seen = defaultdict(list)
    reports = {}

    def issue(code, ids, action, *, failed=False, detail=None):
        status = "FAIL" if failed else "INCONCLUSIVE"
        item = {
            "code": code,
            "slots": list(ids),
            "status": status,
            "details": detail or {},
            "next_action": action,
        }
        issues.append(item)
        for sid in ids:
            if sid in rows:
                rows[sid]["issues"].append(code)

    for sid, row in rows.items():
        if row["piece_id"] is not None:
            seen[("piece", row["piece_id"].casefold())].append(sid)
        if plan["unit_id"] is None or row["piece_id"] is None or row["lot_id"] is None:
            issue(
                "missing_identity",
                [sid],
                "Register the actual assembly, lot and individual piece labels.",
            )
            blocked.add(sid)
        if row["bus_id"] is None:
            issue(
                "missing_bus_topology",
                [sid],
                "Identify the installed wire segment from the assembly wiring plan.",
            )
        choices = entries.get(sid, [])
        if len(choices) > 1:
            issue(
                "duplicate_slot_observations",
                [sid],
                "Select exactly one independent capture for this slot.",
            )
            blocked.add(sid)
            continue
        if not choices or choices[0] is None:
            issue(
                "missing_evidence",
                [sid],
                "Take and register an isolated read for the identified piece.",
            )
            continue
        link = row["evidence"] = dict(choices[0])
        for k in ("ref", "sha256"):
            seen[(k, link[k].casefold())].append(sid)
        try:
            report = _replay(link, root)
        except (OSError, ValueError, RuntimeError) as exc:
            issue(
                "unverified_evidence",
                [sid],
                "Restore the exact frozen index and original acquisition.",
                detail={"error": str(exc)},
            )
            continue
        reports[sid] = report
        for key in (
            "acquisition_sha256",
            "acquisition_id",
            "registration_sha256",
            "tag_evidence_sha256",
            "tag_pixel_sha256",
        ):
            if _text(report.get(key)):
                seen[(key, report[key].casefold())].append(sid)
    for sid in sorted(set(entries) - set(rows)):
        issue(
            "unexpected_slot",
            [sid],
            "Reconcile the returned slot with the frozen assembly list.",
        )
    # Mark both sides of reused evidence before constructing any collision diagnosis.
    duplicates = defaultdict(set)
    for (kind, _), members in seen.items():
        if len(members) > 1:
            code = "reused_piece" if kind == "piece" else "reused_evidence"
            duplicates[(code, tuple(members))].add(kind)
            blocked.update(members)
    for (code, ids), kinds in duplicates.items():
        issue(
            code,
            ids,
            "Identify each physical piece separately and retain its own independently captured read.",
            detail={"reused_fields": sorted(kinds)},
        )

    buses = defaultdict(list)
    for sid, report in reports.items():
        row = rows[sid]
        expected = {
            "source": plan["source"],
            "unit_id": plan["unit_id"],
            "hardware_revision": plan["assembly_revision"],
            **{k: row[k] for k in ("piece_id", "lot_id", "part_id", "side")},
        }
        mismatch = [k for k, v in expected.items() if report.get(k) != v]
        if mismatch:
            issue(
                "identity_mismatch",
                [sid],
                "Match the original label, revision, source and registration to this slot.",
                detail={"fields": mismatch},
            )
            continue
        registered_bus = report.get("bus_id")
        if row["bus_id"] is not None and registered_bus is None:
            issue(
                "missing_bus_topology",
                [sid],
                "Bind the planned harness segment in the component registration.",
            )
        if (
            registered_bus is not None
            and row["bus_id"] is not None
            and registered_bus != row["bus_id"]
        ):
            issue(
                "bus_binding_mismatch",
                [sid],
                "Resolve the difference between the wiring plan and the component registration.",
            )
        if sid in blocked:
            continue
        reason = report.get("reason")
        inventory_only = (
            report.get("expected_model_number") is None
            and report.get("status") == "INCONCLUSIVE"
            and reason == "model_requirement_pending"
            and report.get("identity_crosscheck") == "ping_and_control_table"
        )
        if (
            report.get("evidence_integrity") != "VERIFIED"
            or (
                not inventory_only
                and (report.get("status"), reason)
                not in {("PASS", "identity_matches"), ("FAIL", "wrong_model")}
            )
            or not all(
                _sha(report.get(k))
                for k in ("acquisition_sha256", "registration_sha256")
            )
            or not _text(report.get("acquisition_id"))
        ):
            issue(
                "unverified_readback",
                [sid],
                "Inspect the isolated PING and READ transaction, then repeat the capture if needed.",
                detail={"reason": reason},
            )
            continue
        if plan["source"] == "hardware" and (
            report.get("physical_status") != report["status"]
            or report.get("evidence", {}).get("tag", {}).get("status") != "VERIFIED"
            or not all(
                _sha(report.get(key))
                for key in ("tag_evidence_sha256", "tag_pixel_sha256")
            )
        ):
            issue(
                "missing_piece_tag",
                [sid],
                "Capture independent label evidence for this piece on the isolated branch.",
            )
            continue
        if inventory_only and row["expected_model_number"] is None:
            issue(
                "model_requirement_pending",
                [sid],
                "Retain the observed model and confirm the required variant against the approved parts list.",
            )
        if reason == "wrong_model":
            issue(
                "wrong_model",
                [sid],
                "Check the marked model against the selected component registration.",
                failed=True,
            )
        observed = {
            k: report.get(k)
            for k in ("observed_model_number", "observed_id", "baudrate")
        }
        row["observed"] = {
            **observed,
            "registration_sha256": report["registration_sha256"],
            "acquisition_sha256": report["acquisition_sha256"],
            "acquisition_id": report["acquisition_id"],
            "tag_pixel_sha256": report.get("tag_pixel_sha256"),
        }
        complete = True
        for target, (field, lo, hi) in EXPECTED.items():
            value = observed[field]
            if not _integer(value, lo, hi):
                complete = False
                issue(
                    "missing_verified_value",
                    [sid],
                    "Use an isolated read that verifies both the reply identity and register values.",
                    detail={"field": field},
                )
                continue
            if row[target] is not None and value != row[target]:
                issue(
                    "target_mismatch",
                    [sid],
                    "Compare the verified value with the assigned value before installing this piece.",
                    failed=True,
                    detail={"field": field, "expected": row[target], "observed": value},
                )
        if complete and row["bus_id"] is not None and registered_bus == row["bus_id"]:
            buses[registered_bus].append(row)

    for bus, members in buses.items():
        addresses = defaultdict(list)
        groups = defaultdict(list)
        for row in members:
            addresses[row["observed"]["observed_id"]].append(row["slot_id"])
            if row["group_id"] is not None:
                groups[row["group_id"]].append(row)
        for addr, ids in addresses.items():
            if len(ids) > 1:
                issue(
                    "duplicate_primary_id",
                    ids,
                    "Review and assign distinct addresses on this planned segment; re-read each piece in isolation.",
                    failed=True,
                    detail={"bus_id": bus, "primary_id": addr},
                )
        rates = sorted({r["observed"]["baudrate"] for r in members})
        if len(rates) > 1:
            ids = [r["slot_id"] for r in members]
            inconsistent_groups = [
                group
                for group, items in groups.items()
                if len({r["observed"]["baudrate"] for r in items}) > 1
            ]
            issue(
                "mixed_baudrates",
                ids,
                "Confirm a single link rate for this segment or register physically independent segments, then repeat isolated reads.",
                failed=True,
                detail={
                    "bus_id": bus,
                    "baudrates": rates,
                    "affected_groups": inconsistent_groups,
                },
            )

    def outcome(statuses):
        return (
            "FAIL"
            if "FAIL" in statuses
            else "INCONCLUSIVE"
            if "INCONCLUSIVE" in statuses
            else "PASS"
        )

    slot_statuses = defaultdict(set)
    for item in issues:
        for sid in item["slots"]:
            slot_statuses[sid].add(item["status"])
    for sid, row in rows.items():
        row["status"] = outcome(slot_statuses[sid])
    return {
        "schema": REPORT,
        "scope": "planned_bus_configuration",
        "source": plan["source"],
        "unit_id": plan["unit_id"],
        "assembly_revision": plan["assembly_revision"],
        "status": outcome({i["status"] for i in issues}),
        "physical_status": "INCONCLUSIVE",
        "roster": roster_link,
        "observations": observations_link,
        "slots": list(rows.values()),
        "issues": issues,
    }
