"""Reopen independently selected station ledgers and their original local evidence."""

import json
import re
import sqlite3
from pathlib import Path

from . import intake_store, quality
from .quality_evidence import _portable_ref

FAULTS = (
    OSError,
    sqlite3.Error,
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    RecursionError,
    RuntimeError,
)


def _result(reason, **fields):
    return {
        "status": "INCONCLUSIVE",
        "reason": reason,
        "selected_status": None,
        "station_status": None,
        "record_id": None,
        "chain": [],
        **fields,
    }


def _station_config(config):
    if not isinstance(config, dict) or not {"ledger", "evidence_root"} <= set(
        config
    ) <= {"ledger", "evidence_root", "registry"}:
        raise ValueError("Invalid station configuration.")
    db = Path(config["ledger"]).resolve(strict=True)
    root = Path(config["evidence_root"]).resolve(strict=True)
    registry = config.get("registry")
    if not db.is_file() or not root.is_dir():
        raise ValueError("Selected station unavailable.")
    return db, root, Path(registry).resolve() if registry is not None else None


def _indexed_record(row, obj):
    rid, unit, source, run, captured, parent, _ = row
    if rid != intake_store._sha(obj) or "record_id" in obj:
        raise ValueError("Station record digest mismatch.")
    record = {"record_id": rid, **obj}
    if (
        record["unit_id"],
        record["source"],
        record["run_id"],
        record["captured_at"],
        record["parent_id"],
    ) != (unit, source, run, captured, parent):
        raise ValueError("Station index disagrees with the hashed record.")
    identity, cap, recipe, rep = (
        record[k] for k in ("identity", "capture", "recipe", "report")
    )
    if (
        record["schema"] != intake_store.SCHEMA
        or record["kind"] != ("retest" if parent is not None else "initial")
        or identity["unit_id"] != unit
        or cap["unit_id"] != unit
        or identity["source"] != source
        or cap["source"] != source
        or cap["run_id"] != run
        or intake_store._utc(cap["recorded_at"]) != captured
    ):
        raise ValueError("Station archive identity is inconsistent.")
    if "stage" not in identity:
        if (
            cap.get("schema") == quality.INPUT_SCHEMA
            or recipe.get("schema") == quality.PLAN_SCHEMA
        ):
            raise ValueError("Staged quality record lost its stage binding.")
        return record
    if (
        intake_store._sha(recipe) != identity["recipe_sha256"]
        or rep["recipe_sha256"] != identity["recipe_sha256"]
        or rep["input_sha256"] != intake_store._sha(cap)
        or any(
            identity[k] != cap.get(k) or identity[k] != recipe.get(k)
            for k in quality.IDENTITY
        )
        or identity["firmware"] != cap["firmware"]
        or cap["plan_sha256"] != identity["recipe_sha256"]
    ):
        raise ValueError("Station archive plan/capture identity is inconsistent.")
    return record


def _load_station(db_path, wanted):
    records, groups = {}, {}
    legacy, damaged = set(), set()
    with intake_store._database(db_path) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute(
            "SELECT type FROM sqlite_master WHERE name='inspections'"
        ).fetchone() != ("table",):
            raise ValueError("Unrecognized station table.")
        rows = db.execute(
            "SELECT record_id,unit_id,source,run_id,captured_at,parent_id,envelope FROM inspections"
        )
        for row in rows:
            try:
                obj = json.loads(row[-1])
                owners = [
                    row[1],
                    obj.get("unit_id"),
                    obj.get("identity", {}).get("unit_id"),
                    obj.get("capture", {}).get("unit_id"),
                ]
                affected = wanted.intersection(v for v in owners if isinstance(v, str))
                if not affected:
                    if not all(isinstance(v, str) and v == owners[0] for v in owners):
                        damaged.update(wanted)
                    continue
            except (ValueError, TypeError, AttributeError, RecursionError):
                # An unreadable envelope cannot corroborate its SQL ownership column.
                damaged.update(wanted)
                continue
            try:
                record = _indexed_record(row, obj)
            except FAULTS:
                damaged.update(affected)
                continue
            unit, source = record["unit_id"], record["source"]
            records[record["record_id"]] = record
            identity = record["identity"]
            if "stage" not in identity:
                legacy.add((unit, source))
            else:
                group = (unit, source, identity["stage"], identity["profile"])
                groups.setdefault(group, []).append(record)
    for members in groups.values():
        members.sort(key=lambda r: (r["captured_at"], r["record_id"]))
    return records, groups, legacy, damaged


def _selected(report, check):
    rows = [c for c in report["checks"] if c["id"] == check]
    return rows[0] if len(rows) == 1 else {}


def _rule(record, check):
    return next(
        (r for r in record["recipe"].get("checks", []) if r.get("id") == check), {}
    )


def _slot(rule):
    if rule.get("kind") in ("servo_identity", "dimensional"):
        return rule["kind"], rule["part_id"], rule["side"]
    return None


def _members(group, bind, piece_id):
    anchor = next(
        (r for r in group if r["identity"]["recipe_sha256"] == bind["plan_sha256"]),
        None,
    )
    desired = _slot(_rule(anchor, bind["check_id"])) if anchor else None
    if desired is None:
        return group
    selected = []
    for record in group:
        roles = {_slot(rule) for rule in record["recipe"].get("checks", [])}
        roles.discard(None)
        # Records for an explicitly different side/part can coexist at a station.
        # Unclassified replacements cannot silently expose an older result.
        identities = [
            record["identity"].get("servo_piece"),
            *record["identity"].get("dimensional_pieces", {}).values(),
        ]
        if (
            not roles
            or desired in roles
            or any(piece_id and p and p.get("piece_id") == piece_id for p in identities)
        ):
            selected.append(record)
    return selected


def _piece(record, check):
    rule = _rule(record, check)
    identity = record["identity"]
    if rule.get("kind") == "servo_identity":
        return identity.get("servo_piece")
    if rule.get("kind") == "dimensional":
        return identity.get("dimensional_pieces", {}).get(check)
    return None


def _chain(latest, records):
    chain = []
    seen = set()
    child = latest
    while True:
        rid = child["record_id"]
        if rid in seen:
            raise ValueError("Cyclic station retest.")
        seen.add(rid)
        chain.append(child)
        if child["parent_id"] is None:
            if child["comparison"] is not None:
                raise ValueError("Initial record carries a retest comparison.")
            return chain[::-1]
        parent = records[child["parent_id"]]
        if (
            parent["identity"] != child["identity"]
            or parent["captured_at"] >= child["captured_at"]
            or intake_store._comparison(parent, child["report"]) != child["comparison"]
        ):
            raise ValueError("Retest lineage disagrees with its parent.")
        child = parent


def _projection(old, new):
    # Permit extra fields produced by a newer reader, while checking all archived
    # measurements, including false, zero and the identities of individual pieces.
    if isinstance(old, dict):
        return isinstance(new, dict) and all(
            k in new and _projection(v, new[k]) for k, v in old.items()
        )
    if isinstance(old, list):
        return (
            isinstance(new, list)
            and len(old) == len(new)
            and all(_projection(a, b) for a, b in zip(old, new))
        )
    return type(old) is type(new) and old == new


def _same_station_outcome(archived, current):
    if archived["status"] != current["status"]:
        return False
    previous = {row["id"]: row for row in archived["checks"]}
    fresh = {row["id"]: row for row in current["checks"]}
    if (
        previous.keys() != fresh.keys()
        or len(previous) != len(archived["checks"])
        or len(fresh) != len(current["checks"])
    ):
        return False
    for key, old in previous.items():
        new = fresh[key]
        if (
            old["category"] != new["category"]
            or old["status"] != new["status"]
            or not _projection(old.get("measured"), new.get("measured"))
        ):
            return False
        old_evidence, new_evidence = old.get("evidence", {}), new.get("evidence", {})
        if any(
            old_evidence[field] != new_evidence.get(field)
            for field in ("ref", "sha256", "pointer")
            if field in old_evidence
        ):
            return False
    return True


def _step(record, check):
    selected = _selected(record["report"], check)
    note = record.get("action_note")
    if isinstance(note, str) and re.search(r"(?:^|\s)(?:/|[A-Za-z]:[\\/])", note):
        note = None  # An operator may have pasted an absolute local path in the repair note.
    return {
        k: record[k]
        for k in ("record_id", "parent_id", "run_id", "kind", "captured_at")
    } | {
        "status": selected.get("status"),
        "station_status": record["report"]["status"],
        "action_note": note,
    }


def _check_original(record, root, registry, cache):
    key = record["record_id"], root, registry
    if key not in cache:
        try:
            if (
                record["capture"].get("schema") != quality.INPUT_SCHEMA
                or record["recipe"].get("schema") != quality.PLAN_SCHEMA
            ):
                raise ValueError("Unrecognized archive format.")
            report = quality.evaluate(
                record["recipe"],
                record["capture"],
                evidence_root=root,
                registry=registry,
            )
            cache[key] = (report, _same_station_outcome(record["report"], report))
        except FAULTS:
            cache[key] = None
    return cache[key]


def _identity(record, check):
    ident = record["identity"]
    return {
        k: ident.get(k)
        for k in (
            "unit_id",
            "source",
            "stage",
            "profile",
            "hardware_revision",
            "firmware",
            "fixture_id",
            "fixture_revision",
            "recipe_sha256",
        )
    } | (_piece(record, check) or {})


def _review(plan, req, location, loaded, cache):
    bind = req["binding"]
    check = bind["check_id"]
    unit = bind["evidence_unit_id"] or plan["unit_id"]
    firmware = (
        plan["firmware"]["value"] if bind["firmware"] == "@unit" else bind["firmware"]
    )
    records, groups, legacy, damaged = loaded
    if unit in damaged:
        return _result("station_archive_unverified", station=bind["station"])
    group = groups.get((unit, req["source"], req["stage"], bind["profile"]), [])
    members = _members(group, bind, req["piece_id"])
    result = _result("no_station_record", station=bind["station"], check_id=check)
    if not members:
        if (unit, req["source"]) in legacy and not group:
            result["reason"] = "legacy_archive_unbound"
        return result
    latest = members[-1]
    identity = _identity(latest, check)
    result.update(
        record_id=latest["record_id"],
        identity=identity,
        archived_station_status=latest["report"]["status"],
        archived_selected_status=_selected(latest["report"], check).get("status"),
    )
    if len(members) > 1 and members[-2]["captured_at"] == latest["captured_at"]:
        result.update(
            reason="ambiguous_latest",
            record_id=None,
            conflicting_record_ids=[
                r["record_id"]
                for r in members
                if r["captured_at"] == latest["captured_at"]
            ],
        )
        return result
    try:
        chain = _chain(latest, records)
        result["chain"] = [_step(r, check) for r in chain]
    except (KeyError, TypeError, ValueError):
        result["reason"] = "invalid_retest_chain"
        return result
    result["captured_at"] = latest["captured_at"]
    if (
        identity["recipe_sha256"] == bind["plan_sha256"]
        and _slot(_rule(latest, check)) is not None
        and req["scope"] != "piece"
    ):
        result["reason"] = "piece_scope_required"
        return result
    incompat = []
    if identity["recipe_sha256"] != bind["plan_sha256"]:
        incompat.append("plan_sha256")
    if (
        req["source"] != "software-release"
        and identity["hardware_revision"] != plan["hardware_revision"]
    ):
        incompat.append("hardware_revision")
    if identity["firmware"] != firmware:
        incompat.append("firmware")
    if req["scope"] == "piece" and (
        identity.get("piece_id") != req["piece_id"] or not identity.get("lot_id")
    ):
        incompat.append("piece_or_lot")
    if not _rule(latest, check):
        incompat.append("check_id")
    if incompat:
        result.update(reason="current_record_incompatible", mismatches=incompat)
        return result
    in_chain = {r["record_id"] for r in chain}
    if len(chain) > 1:
        intervening = [
            r["record_id"]
            for r in members
            if r["record_id"] not in in_chain
            and chain[0]["captured_at"] <= r["captured_at"] <= latest["captured_at"]
        ]
        if intervening:
            result.update(
                reason="intervening_inspection", conflicting_record_ids=intervening
            )
            return result
    # A relabelled part cannot silently switch lots. Independent unrelated parts are out
    # of scope; the latest applicable slot must still have the requested registered piece.
    lots = {
        p.get("lot_id")
        for r in members
        if (p := _piece(r, check))
        and p["piece_id"] == req["piece_id"]
        and r["identity"]["hardware_revision"] == plan["hardware_revision"]
    }
    if req["scope"] == "piece" and len(lots) > 1:
        result.update(reason="conflicting_piece_lots", conflicting_lots=sorted(lots))
        return result
    competing = [
        r
        for r in members
        if r["record_id"] not in in_chain and r["identity"] == latest["identity"]
    ]
    if competing:
        parents = {r["parent_id"] for r in competing}
        leaves = [r for r in competing if r["record_id"] not in parents]
        if any(
            r["report"]["status"] != "PASS" or r["parent_id"] in in_chain
            for r in leaves
        ):
            result["conflicting_record_ids"] = [r["record_id"] for r in leaves]
            if latest["report"]["status"] != "FAIL":
                result["reason"] = "competing_inspection_chain"
                return result
    root, registry = location
    earlier_conflict = False
    for record, step in zip(chain, result["chain"]):
        checked = _check_original(record, root, registry, cache)
        if checked is None:
            result["reason"] = "station_replay_failed"
            return result
        fresh, agrees = checked
        current = _selected(fresh, check)
        station = fresh["status"]
        state = current.get("status")
        step.update(replayed_status=state, replayed_station_status=station)
        if record is not latest:
            earlier_conflict |= not agrees
            continue
        result.update(
            selected_status=state,
            station_status=station,
            check_code=current.get("code"),
            value_provenance=current.get("value_provenance"),
        )
        if req["id"] == plan.get("configuration_requirement_id"):
            rule = _rule(record, check)
            result["configuration_binding"] = (
                rule.get("kind") == "boolean"
                and rule.get("expected") is True
                and rule.get("evidence_pointer") == "/inspection_complete"
            )
        obs = record["capture"].get("observations", {}).get(check)
        attachment = obs.get("evidence") if isinstance(obs, dict) else None
        if isinstance(attachment, dict) and _portable_ref(attachment.get("ref")):
            result.update(
                evidence_ref=attachment["ref"], evidence_sha256=attachment.get("sha256")
            )
        ev = current.get("evidence", {})
        if req["source"] == "software-release":
            release = ev.get("software_release")
            if (
                req["scope"] != "release"
                or current.get("category") != "tool_contract"
                or not isinstance(release, dict)
                or ev.get("status") != "VERIFIED"
            ):
                result["reason"] = "software_release_unverified"
                return result
            result["software_release"] = {
                k: release[k]
                for k in (
                    "release_identity_sha256",
                    "model",
                    "model_revision",
                    "software_version",
                    "configuration_revision",
                    "configuration_sha256",
                    "catalogue_sha256",
                    "release_artifact_sha256",
                    "suite_id",
                    "expected_cases",
                    "valid_cases",
                    "invalid_cases",
                    "inconclusive_cases",
                    "threshold",
                    "station_policy_sha256",
                    "rule_version",
                )
            }
            if (
                release["release_identity_sha256"] != bind["evidence_unit_id"]
                or release["model"] != plan["model"]
                or release["software_version"] != bind["firmware"]
            ):
                result["reason"] = "software_release_mismatch"
                return result
        if (
            current.get("category") == "static_weighing"
            and ev.get("status") == "VERIFIED"
            and isinstance(ev.get("weighing"), dict)
        ):
            weighing = ev["weighing"]
            result["static_weighing"] = {
                k: weighing[k]
                for k in (
                    "model",
                    "configuration",
                    "firmware",
                    "frame_id",
                    "pose_id",
                    "payload_id",
                    "battery_id",
                    "acquisition_id",
                    "raw_sha256",
                    "station_policy_sha256",
                    "criterion",
                    "criterion_result",
                    "setups",
                )
            }
            if req["source"] == "hardware":
                incompatible = [
                    k
                    for k in ("unit_id", "model", "configuration", "hardware_revision")
                    if weighing[k] != plan[k]
                ]
                if (
                    plan["firmware"]["mode"] != "exact"
                    or weighing["firmware"] != plan["firmware"]["value"]
                ):
                    incompatible.append("firmware")
                if req["scope"] != "unit":
                    incompatible.append("scope")
                if incompatible:
                    result.update(
                        reason="weighing_assembly_mismatch", mismatches=incompatible
                    )
                    return result
                if agrees and not earlier_conflict:
                    result["static_weighing"]["registered_outcomes"] = {
                        k: v["physical_status"]
                        for k, v in weighing["registered_outcomes"].items()
                    }
        if current.get("category") == "endurance" and isinstance(
            ev.get("endurance"), dict
        ):
            run = ev["endurance"]
            result["endurance"] = {
                **{
                    k: run[k]
                    for k in (
                        "unit_id",
                        "model",
                        "configuration",
                        "firmware",
                        "workload_id",
                        "power_id",
                        "duration_ns",
                    )
                },
                "covered_ns": run["coverage"]["covered_ns"],
                "gap_count": run["coverage"]["gap_count"],
                "longest_gap_ns": run["coverage"]["longest_gap_ns"],
                "failed_channels": [
                    c["id"]
                    for c in run["channels"]
                    if c["status"] == "FAIL" and c["use"] == "required"
                ],
                "inconclusive_channels": [
                    c["id"]
                    for c in run["channels"]
                    if c["status"] == "INCONCLUSIVE" and c["use"] == "required"
                ],
            }
            if req["source"] == "hardware":
                incompatible = [
                    k
                    for k in ("unit_id", "model", "configuration", "hardware_revision")
                    if run[k] != plan[k]
                ]
                if (
                    plan["firmware"]["mode"] != "exact"
                    or run["firmware"] != plan["firmware"]["value"]
                ):
                    incompatible.append("firmware")
                if req["scope"] != "unit":
                    incompatible.append("scope")
                if incompatible:
                    result.update(
                        reason="endurance_assembly_mismatch", mismatches=incompatible
                    )
                    return result
        if (
            req["scope"] == "piece"
            and state in ("PASS", "FAIL")
            and not any(
                isinstance(piece, dict)
                and piece.get("piece_id") == req["piece_id"]
                and piece.get("lot_id") == identity.get("lot_id")
                for piece in (ev.get("dimensions"), ev.get("servo"))
            )
        ):
            result["reason"] = "piece_identity_unverified"
        elif earlier_conflict:
            result["reason"] = "prior_evidence_unavailable"
        elif not agrees:
            result["reason"] = (
                "original_evidence_unavailable"
                if state == "INCONCLUSIVE" or station == "INCONCLUSIVE"
                else "archived_replay_disagreement"
            )
        elif state == "FAIL" and station == "FAIL":
            result.update(status="FAIL", reason="selected_check_failed")
        elif state == "PASS" and station == "PASS":
            result.update(status="PASS", reason="current_replay_verified")
        elif state == "PASS":
            result["reason"] = "station_not_passed"
        else:
            result["reason"] = (
                "original_evidence_unavailable"
                if ev.get("status") != "VERIFIED"
                else "selected_check_inconclusive"
            )
    return result


def _installation(plan, req, result, root):
    from . import as_built

    gate = {"status": "INCONCLUSIVE", "reason": "installation_evidence_unverified"}
    result["as_built"] = gate
    if (
        result["reason"]
        not in (
            "current_replay_verified",
            "selected_check_failed",
            "station_not_passed",
            "selected_check_inconclusive",
        )
        or not result.get("configuration_binding")
        or not result.get("evidence_ref")
        or not plan.get("configuration_sha256")
    ):
        return
    try:
        row = as_built.replay(
            result["evidence_ref"],
            expected_installation_sha256=result["evidence_sha256"],
            evidence_root=root,
            expected_config_sha256=plan["configuration_sha256"],
            expected_unit_id=plan["unit_id"],
            expected_run_id=result["chain"][-1]["run_id"],
            expected_source=req["source"],
        )
        if (
            row.get("expected_configuration")
            != {k: plan[k] for k in ("model", "hardware_revision", "configuration")}
            or row["unit_id"] != plan["unit_id"]
            or row["configuration_sha256"] != plan["configuration_sha256"]
            or (
                row["firmware"] != result["identity"]["firmware"]
                and not (
                    plan["firmware"]["mode"] == "not-applicable"
                    and row["firmware"] is None
                    and result["identity"]["firmware"] == "not-applicable"
                )
            )
            or row["source"] != req["source"]
            or row["run_id"] != result["chain"][-1]["run_id"]
            or intake_store._utc(row["recorded_at"]) != result["captured_at"]
        ):
            gate["reason"] = "installation_identity_mismatch"
            return
        result["as_built"] = row
    except FAULTS:
        return


def review_requirements(plan, *, stations):
    """Use only operator-selected station paths. Return evidence for each frozen requirement."""
    results = {}
    sources = {}
    archives = {}
    replay_cache = {}
    wanted = {}
    for item in plan["requirements"]:
        bind = item.get("binding")
        if not bind:
            continue
        name = bind["station"]
        if name not in sources:
            try:
                sources[name] = _station_config(stations.get(name))
            except FAULTS:
                sources[name] = None
        unit = bind["evidence_unit_id"] or plan["unit_id"]
        if sources[name] is not None and unit:
            wanted.setdefault(sources[name][0], set()).add(unit)
    for item in plan["requirements"]:
        bind = item.get("binding")
        key = item["id"]
        if bind is None:
            results[key] = _result("method_pending")
            continue
        if not (bind["evidence_unit_id"] or plan["unit_id"]):
            results[key] = _result("awaiting_unit")
            continue
        if item["scope"] == "piece" and item["piece_id"] is None:
            results[key] = _result("awaiting_piece")
            continue
        if bind["firmware"] == "@unit" and plan["firmware"]["mode"] != "exact":
            results[key] = _result("firmware_pending")
            continue
        name = bind["station"]
        if sources[name] is None:
            results[key] = _result("station_unavailable", station=name)
            continue
        db, root, registry = sources[name]
        if db not in archives:
            try:
                archives[db] = _load_station(db, wanted[db])
            except FAULTS:
                archives[db] = None
        if archives[db] is None:
            results[key] = _result("station_archive_unverified", station=name)
            continue
        try:
            results[key] = _review(
                plan, item, (root, registry), archives[db], replay_cache
            )
            if key == plan.get("configuration_requirement_id"):
                _installation(plan, item, results[key], root)
        except FAULTS:
            results[key] = _result("station_evidence_unverified", station=name)
    return results
