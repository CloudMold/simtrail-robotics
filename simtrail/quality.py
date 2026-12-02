"""Evaluate a locally supplied, non-executable, single-stage acceptance plan."""

import math
import re
from copy import deepcopy
from statistics import fmean

from .inspection import _aware_time, _digest
from .quality_evidence import (
    MESH_COUNT_POINTERS,
    MESH_SCHEMA,
    evidence_options,
    valid_pointer,
    verify_evidence,
)

PLAN_SCHEMA = "simtrail.quality-plan/1"
INPUT_SCHEMA = "simtrail.quality-capture/1"
REPORT_SCHEMA = "simtrail.quality-report/1"
RULE_VERSION = "quality/1.0"
SOURCES = ("hardware", "digital-design", "synthetic", "software-release")
INDEXED_KINDS = (
    "reader_batch",
    "dimensional",
    "servo_identity",
    "endurance",
    "tool_contract",
    "static_weighing",
)
IDENTITY = ("profile", "hardware_revision", "fixture_id", "fixture_revision", "stage")
RUN_IDENTITY = ("unit_id", "run_id", "firmware")
STATS = ("all", "min", "max", "mean", "p90", "p95")
STATUSES = ("PASS", "FAIL", "INCONCLUSIVE")


def _text(value):
    return (
        isinstance(value, str)
        and value == value.strip()
        and 0 < len(value) <= 1024
        and value.isprintable()
    )


def _number(value):
    # Reject booleans, nonfinite JSON extensions and integers too large for numerical aggregation.
    return type(value) in (int, float) and abs(value) <= 1e100 and math.isfinite(value)


def _exact_keys(value, required, optional=()):
    return isinstance(value, dict) and set(required) <= value.keys() <= set(
        required
    ) | set(optional)


def _validate_rule(rule):
    common = {"id", "kind", "label", "source", "basis"}
    if not isinstance(rule, dict) or not common <= rule.keys():
        raise ValueError("Each check needs id, kind, label, source and basis.")
    ident = rule["id"]
    if not isinstance(ident, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", ident
    ):
        raise ValueError("Invalid quality check ID.")
    if rule["source"] not in SOURCES or not all(
        _text(rule[k]) for k in ("basis", "label")
    ):
        raise ValueError(
            f"{ident}: specify the required source, label and acceptance basis."
        )
    if ident.casefold() == "capture.validation":
        raise ValueError("The capture.validation ID is reserved.")
    if "evidence_pointer" in rule:
        if not valid_pointer(rule["evidence_pointer"]):
            raise ValueError(f"{ident}: invalid evidence JSON pointer.")
        common = common | {"evidence_pointer"}
    kind = rule["kind"]
    if kind == "static_weighing":
        if (
            not _exact_keys(
                rule,
                {
                    "id",
                    "kind",
                    "label",
                    "source",
                    "basis",
                    "criterion",
                    "weighing_policy_sha256",
                },
            )
            or rule["source"] not in ("hardware", "synthetic")
            or rule["criterion"] not in ("mass_mg", "cop_x_um", "cop_y_um", "margin_um")
            or not isinstance(rule["weighing_policy_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", rule["weighing_policy_sha256"])
        ):
            raise ValueError(
                f"{ident}: pin a static weighing policy and one supported mass, horizontal coordinate or margin criterion."
            )
        return
    if kind == "tool_contract":
        if (
            not _exact_keys(
                rule,
                {
                    "id",
                    "kind",
                    "label",
                    "source",
                    "basis",
                    "tool_contract_policy_sha256",
                },
            )
            or rule["source"] != "software-release"
            or not isinstance(rule["tool_contract_policy_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", rule["tool_contract_policy_sha256"])
        ):
            raise ValueError(
                f"{ident}: a tool contract station requires a frozen software-release policy."
            )
        return
    if rule["source"] == "software-release":
        raise ValueError(
            "A software-release station requires a replayable tool contract."
        )
    if kind in ("dimensional", "servo_identity"):
        digest_field = (
            "dimensional_policy_sha256"
            if kind == "dimensional"
            else "servo_policy_sha256"
        )
        if (
            not _exact_keys(
                rule,
                {
                    "id",
                    "kind",
                    "label",
                    "source",
                    "basis",
                    "part_id",
                    "side",
                    digest_field,
                },
            )
            or rule["source"] == "digital-design"
            or not all(_text(rule[k]) for k in ("part_id", "side"))
            or not isinstance(rule[digest_field], str)
            or not re.fullmatch(r"[0-9a-f]{64}", rule[digest_field])
        ):
            raise ValueError(
                f"{ident}: a {kind} check requires a part ID, side and pinned station policy for hardware or synthetic evidence."
            )
        return
    if kind in ("reader_batch", "endurance"):
        field = (
            "batch_policy_sha256"
            if kind == "reader_batch"
            else "endurance_policy_sha256"
        )
        if (
            not _exact_keys(rule, {"id", "kind", "label", "source", "basis", field})
            or rule["source"] == "digital-design"
            or not isinstance(rule[field], str)
            or not re.fullmatch(r"[0-9a-f]{64}", rule[field])
        ):
            name = (
                "reader batches" if kind == "reader_batch" else "endurance inspections"
            )
            raise ValueError(
                f"{ident}: {name} require hardware or synthetic evidence and one pinned policy SHA-256."
            )
        return
    if rule.get("evidence_schema") == MESH_SCHEMA:
        if (
            kind != "numeric"
            or rule["source"] != "digital-design"
            or rule.get("unit") != "count"
            or rule.get("evidence_pointer") not in MESH_COUNT_POINTERS
            or rule.get("min_samples") != 1
            or not isinstance(rule.get("mesh_sha256"), str)
            or not re.fullmatch("[0-9a-f]{64}", rule["mesh_sha256"])
        ):
            raise ValueError(
                f"{ident}: select one digital STL count and pin its original SHA-256."
            )
        common = common | {"evidence_schema", "mesh_sha256"}
    elif "evidence_schema" in rule:
        if (
            rule["evidence_schema"] != "simtrail.timing-summary/1"
            or rule["source"] == "digital-design"
            or not (
                (
                    kind == "numeric"
                    and rule.get("evidence_pointer") == "/values"
                    and rule.get("unit") == "ms"
                )
                or (
                    kind == "boolean"
                    and rule.get("evidence_pointer") == "/responded_by_deadline"
                )
            )
        ):
            raise ValueError(
                f"{ident}: timing evidence requires the full latency or response series."
            )
        if "observation_ms" in rule or kind == "boolean":
            deadline = rule.get("observation_ms")
            if type(deadline) is not int or not 0 < deadline < 2**63:
                raise ValueError(
                    f"{ident}: timing response requires a positive observation_ms window."
                )
            common = common | {"observation_ms"}
        common = common | {"evidence_schema"}
    if kind == "unresolved":
        if not _exact_keys(rule, common) or "evidence_pointer" in rule:
            raise ValueError(
                f"{ident}: unresolved requirements cannot carry acceptance limits."
            )
        return
    if kind == "boolean":
        if (
            not _exact_keys(rule, common | {"expected"}, {"min_samples"})
            or type(rule["expected"]) is not bool
        ):
            raise ValueError(f"{ident}: expected must be a boolean.")
    elif kind == "numeric":
        if not _exact_keys(
            rule, common | {"unit", "stat", "min_samples"}, {"lower", "upper"}
        ):
            raise ValueError(f"{ident}: invalid numeric rule fields.")
        if not _text(rule["unit"]) or rule["stat"] not in STATS:
            raise ValueError(f"{ident}: invalid unit or aggregation statistic.")
        bounds = [rule[k] for k in ("lower", "upper") if k in rule]
        if not bounds or not all(
            _exact_keys(b, {"value", "inclusive"})
            and _number(b["value"])
            and type(b["inclusive"]) is bool
            for b in bounds
        ):
            raise ValueError(
                f"{ident}: supply at least one finite bound with explicit inclusivity."
            )
        if len(bounds) == 2:
            lo, hi = bounds
            if lo["value"] > hi["value"] or (
                lo["value"] == hi["value"] and not (lo["inclusive"] and hi["inclusive"])
            ):
                raise ValueError(f"{ident}: empty acceptance interval.")
    else:
        raise ValueError(f"{ident}: unsupported check kind.")
    count = rule.get("min_samples", 1)
    if type(count) is not int or not 1 <= count <= 100000:
        raise ValueError(
            f"{ident}: min_samples must be a positive integer no greater than 100000."
        )


def validate_plan(plan):
    """Validate a complete local declaration. Every listed check is required."""
    if (
        not _exact_keys(plan, {"schema", *IDENTITY, "checks"})
        or plan["schema"] != PLAN_SCHEMA
    ):
        raise ValueError("Unsupported quality plan or invalid top-level fields.")
    if not all(_text(plan[k]) for k in IDENTITY):
        raise ValueError(
            "Plan requires explicit profile, hardware/fixture revisions, fixture ID and stage."
        )
    checks = plan["checks"]
    if not isinstance(checks, list) or not 1 <= len(checks) <= 1024:
        raise ValueError("A quality plan must contain 1 to 1024 required checks.")
    seen = set()
    for rule in checks:
        _validate_rule(rule)
        ident = rule["id"].casefold()
        if ident in seen:
            raise ValueError(f"Duplicate quality check ID: {rule['id']}")
        seen.add(ident)
    weighing = [r for r in checks if r["kind"] == "static_weighing"]
    if len({r["weighing_policy_sha256"] for r in weighing}) > 1 or len(
        {r["criterion"] for r in weighing}
    ) != len(weighing):
        raise ValueError(
            "Select each quantity once under the same weighing policy for one acquisition."
        )
    if sum(rule["kind"] == "servo_identity" for rule in checks) > 1:
        raise ValueError(
            "A station checks one isolated servo per capture. Compare separate receipts in a roster for bus assignments."
        )
    if len({r["source"] for r in checks}) != 1:
        raise ValueError(
            "Each stage must use one evidence source. Split digital, hardware and synthetic plans."
        )
    return deepcopy(plan)


def plan_digest(plan):
    return _digest(validate_plan(plan))


def template(plan):
    plan = validate_plan(plan)
    observations = {}
    source = plan["checks"][0]["source"]
    for rule in plan["checks"]:
        if rule["kind"] == "unresolved":
            continue
        observations[rule["id"]] = {
            "source": source,
            "run_id": None,
            "evidence": {"ref": None, "sha256": None},
        }
        if rule["kind"] not in INDEXED_KINDS:
            observations[rule["id"]]["values"] = []
        if rule["kind"] == "numeric":
            observations[rule["id"]]["unit"] = rule["unit"]
    return {
        "schema": INPUT_SCHEMA,
        **{k: plan[k] for k in IDENTITY},
        "plan_sha256": _digest(plan),
        **dict.fromkeys(RUN_IDENTITY),
        "recorded_at": None,
        "source": source,
        "observations": observations,
    }


def _expected(rule):
    if rule["kind"] == "static_weighing":
        return f"Registered limits for {rule['criterion']} under the frozen static fixture and pose."
    if rule["kind"] == "tool_contract":
        return f"Complete frozen tool-contract suite and release policy {rule['tool_contract_policy_sha256']}"
    if rule["kind"] == "endurance":
        return f"Registered uninterrupted operating window and channel limits in policy {rule['endurance_policy_sha256']}"
    if rule["kind"] == "servo_identity":
        return f"{rule['part_id']} ({rule['side']}) · a verified isolated response must identify the registered servo model."
    if rule["kind"] == "dimensional":
        return f"{rule['part_id']} ({rule['side']}) · dimensions and approved tolerances from the selected station policy."
    if rule["kind"] == "reader_batch":
        return f"Registered reader batch meets policy {rule['batch_policy_sha256']}"
    if rule["kind"] == "unresolved":
        return "Acceptance criterion unresolved"
    if rule["kind"] == "boolean":
        return str(rule["expected"])
    bounds = []
    if "lower" in rule:
        b = rule["lower"]
        bounds.append(f"{'≥' if b['inclusive'] else '>'} {b['value']}")
    if "upper" in rule:
        b = rule["upper"]
        bounds.append(f"{'≤' if b['inclusive'] else '<'} {b['value']}")
    return f"{rule['stat']} {', '.join(bounds)} {rule['unit']}"


def _within(v, rule):
    if "lower" in rule:
        lo = rule["lower"]
        if v < lo["value"] or (v == lo["value"] and not lo["inclusive"]):
            return False
    if "upper" in rule:
        hi = rule["upper"]
        if v > hi["value"] or (v == hi["value"] and not hi["inclusive"]):
            return False
    return True


def _check(rule, obs, run_id, attachment):
    provenance = "operator_reported"
    if (
        attachment
        and attachment.get("status") == "VERIFIED"
        and "evidence_pointer" in rule
    ):
        provenance = (
            "reaudited_original_stl"
            if attachment.get("provenance") == "reaudited_original_stl"
            else "matched_attachment_json"
        )

    def row(status, code, reason, measured=None):
        return {
            "id": rule["id"],
            "label": rule["label"],
            "category": rule["kind"],
            "status": status,
            "code": code,
            "reason": reason,
            "expected": _expected(rule),
            "measured": measured,
            "basis": rule["basis"],
            "source": rule["source"],
            "value_provenance": provenance,
            "evidence": attachment or {},
        }

    if rule["kind"] == "unresolved":
        return row(
            "INCONCLUSIVE",
            "criterion_unresolved",
            "Approve a criterion and issue a new plan revision.",
        )
    required = {"source", "run_id", "evidence"}
    if rule["kind"] not in INDEXED_KINDS:
        required.add("values")
    if rule["kind"] == "numeric":
        required.add("unit")
    if not _exact_keys(obs, required) or not _exact_keys(
        obs["evidence"], {"ref", "sha256"}
    ):
        return row(
            "INCONCLUSIVE",
            "missing_or_invalid_observation",
            "Provide a complete observation for this check.",
        )
    if obs["source"] != rule["source"] or obs["run_id"] != run_id:
        return row(
            "INCONCLUSIVE",
            "observation_identity",
            "Evidence source or acquisition run differs.",
        )
    if rule["kind"] == "numeric" and obs["unit"] != rule["unit"]:
        return row(
            "INCONCLUSIVE", "unit_mismatch", "The unit must match the plan exactly."
        )
    if rule["kind"] == "static_weighing" and attachment and attachment.get("weighing"):
        provenance = "replayed_static_weighing"
        tested = attachment["weighing"]
        measured = {
            k: tested[k]
            for k in (
                "criterion",
                "criterion_result",
                "recording_method",
                "acquisition_id",
                "height_observable",
                "motion_evaluated",
                "setups",
                "frame_id",
                "pose_id",
                "payload_id",
                "battery_id",
            )
        }
        if attachment.get("status") != "VERIFIED":
            provenance = "unqualified_static_weighing"
            return row(
                "INCONCLUSIVE",
                "weighing_evidence_changed",
                "Original readings are available. Restore the missing or changed qualification evidence before judging this quantity.",
                measured,
            )
        return row(
            tested["status"],
            "static_weighing_criterion",
            tested["criterion_result"]["reason"],
            measured,
        )
    if not attachment or attachment.get("status") != "VERIFIED":
        if rule.get("evidence_schema") == MESH_SCHEMA and attachment:
            issue = attachment["reason"]
            if issue == "mesh_count_mismatch":
                return row(
                    "INCONCLUSIVE",
                    issue,
                    f"The pinned STL produced {attachment['audited_count']} at {rule['evidence_pointer']}. The capture must contain that one integer.",
                )
            if issue in ("invalid_mesh_pointer_or_revision", "mesh_sha256_mismatch"):
                return row(
                    "INCONCLUSIVE",
                    issue,
                    "Use the binary STL revision pinned in the approved plan.",
                )
            if issue in ("missing_attachment", "invalid_binary_stl", "mesh_too_large"):
                return row(
                    "INCONCLUSIVE",
                    issue,
                    "Supply the complete pinned binary STL within the station size limit.",
                )
        return row(
            "INCONCLUSIVE",
            "unverified_artifact",
            "Supply the original evidence and verify its digest.",
        )
    if rule["kind"] == "tool_contract":
        provenance = "replayed_tool_contract"
        release = attachment["software_release"]
        measured = {
            k: release[k]
            for k in (
                "model",
                "model_revision",
                "software_version",
                "configuration_revision",
                "suite_id",
                "catalogue_sha256",
                "expected_cases",
                "valid_cases",
                "invalid_cases",
                "inconclusive_cases",
                "minimum_valid",
                "maximum_valid",
                "threshold",
                "release_status",
            )
        }
        if release["status"] == "INCONCLUSIVE":
            if release["release_artifact_sha256"] is None:
                return row(
                    "INCONCLUSIVE",
                    "release_artifact_missing",
                    "Supply the original release artifact to bind the score to a build.",
                    measured,
                )
            if release["inconclusive_cases"]:
                return row(
                    "INCONCLUSIVE",
                    "tool_contract_incomplete_suite",
                    "Verify responses for the full registered suite.",
                    measured,
                )
        return row(
            release["status"],
            "tool_contract_criterion",
            "Recomputed tool calls against every registered case and the selected release policy.",
            measured,
        )
    if rule["kind"] == "endurance":
        provenance = "replayed_endurance_trace"
        endurance = attachment["endurance"]
        measured = {
            k: endurance[k]
            for k in (
                "start_ns",
                "end_ns",
                "sample_count",
                "duration_ns",
                "max_gap_ns",
                "coverage",
                "channels",
                "issues",
                "configuration",
                "workload_id",
                "power_id",
                "environment_id",
                "physical_status",
            )
        }
        return row(
            endurance["status"],
            "endurance_criterion",
            "Review elapsed coverage, verified events and outstanding evidence for each channel.",
            measured,
        )
    if rule["kind"] == "servo_identity":
        provenance = "replayed_isolated_servo"
        servo = attachment["servo"]
        measured = {
            k: servo[k]
            for k in (
                "expected_model_number",
                "target_id",
                "baudrate",
                "wire_status",
                "operations",
                "scope",
                "observed_model_number",
                "observed_firmware_version",
                "observed_id",
                "part_id",
                "side",
                "piece_id",
                "lot_id",
                "bus_id",
                "probe_bus_id",
                "physical_status",
                "reason",
            )
        }
        return row(
            servo["status"], "servo_identity_criterion", servo["reason"], measured
        )
    if rule["kind"] == "dimensional":
        provenance = "replayed_dimensional_acquisition"
        measurement = attachment["dimensions"]
        measured = {
            k: measurement[k]
            for k in (
                "part_id",
                "side",
                "piece_id",
                "lot_id",
                "instrument_id",
                "uncertainty_nm",
                "acquisition_method",
                "axes",
            )
        }
        return row(
            measurement["status"],
            "dimensional_criterion",
            "See each axis for readings, measurement intervals and tolerance decisions.",
            measured,
        )
    if rule["kind"] == "reader_batch":
        provenance = "replayed_registered_reader_batch"
        batch = attachment["batch"]
        measured = {
            k: batch[k]
            for k in (
                "statistic",
                "rank",
                "lower_ns",
                "upper_ns",
                "deadline_ns",
                "expected_trials",
                "eligible_trials",
                "reader_count",
                "scored_reader_count",
                "rounds",
                "expected_reads",
                "scored_reads",
                "pending_trials",
            )
        }
        if batch["pending_trials"]:
            todo = ", ".join(t["trial_id"] for t in batch["pending_trials"])
            return row(
                "INCONCLUSIVE",
                "reader_batch_incomplete",
                f"Complete the missing acquisitions or readings for the registered trials: {todo}.",
                measured,
            )
        return row(batch["status"], "reader_batch_criterion", batch["reason"], measured)
    values = obs["values"]
    if (
        not isinstance(values, list)
        or not rule.get("min_samples", 1) <= len(values) <= 100000
    ):
        return row(
            "INCONCLUSIVE", "sample_count", "Insufficient or excessive sample count."
        )
    if rule["kind"] == "boolean":
        if not all(type(v) is bool for v in values):
            return row(
                "INCONCLUSIVE", "invalid_value", "Expected boolean observations."
            )
        passed = all(v == rule["expected"] for v in values)
        measured = {
            "samples": len(values),
            "true": sum(values),
            "false": len(values) - sum(values),
        }
    else:
        if not all(_number(v) for v in values):
            return row(
                "INCONCLUSIVE", "invalid_value", "Expected finite numeric measurements."
            )
        stat = rule["stat"]
        if stat == "all":
            measured = {
                "samples": len(values),
                "min": min(values),
                "max": max(values),
                "unit": rule["unit"],
            }
            passed = all(_within(v, rule) for v in values)
        else:
            if stat in ("p90", "p95"):
                rank = (int(stat[1:]) * len(values) + 99) // 100
                value = sorted(values)[rank - 1]
            else:
                value = {"min": min, "max": max, "mean": fmean}[stat](values)
            measured = {
                "samples": len(values),
                "stat": stat,
                "value": value,
                "unit": rule["unit"],
            }
            passed = _within(value, rule)
    return row(
        "PASS" if passed else "FAIL",
        "within_rule" if passed else "outside_rule",
        "Observed values satisfy the criterion."
        if passed
        else "Observed values violate the criterion.",
        measured,
    )


def evaluate(plan, capture, *, evidence_root=None, registry=None):
    """Evaluate all requirements against one evidence acquisition, without operating hardware."""
    plan = validate_plan(plan)
    digest = _digest(plan)
    data = capture if isinstance(capture, dict) else {}
    report = {
        k: data.get(k) if _text(data.get(k)) else None
        for k in (*IDENTITY, *RUN_IDENTITY, "source", "recorded_at")
    }
    try:
        input_digest = _digest(capture)
    except (TypeError, ValueError, OverflowError, RecursionError):
        input_digest = None
    report.update(
        schema=REPORT_SCHEMA,
        disposition="shadow_only",
        recipe_sha256=digest,
        input_sha256=input_digest,
        rule_version=RULE_VERSION,
    )
    allowed = {
        "schema",
        *IDENTITY,
        *RUN_IDENTITY,
        "recorded_at",
        "source",
        "plan_sha256",
        "observations",
    }
    source = plan["checks"][0]["source"]
    rows = []

    def block(code, reason):
        rows.append(
            {
                "id": "capture.validation",
                "label": "Acquisition identity",
                "category": "capture",
                "status": "INCONCLUSIVE",
                "code": code,
                "reason": reason,
                "measured": None,
                "expected": "Compatible local plan and identified evidence run.",
                "evidence": {},
            }
        )

    if (
        not _exact_keys(data, allowed)
        or input_digest is None
        or data["schema"] != INPUT_SCHEMA
        or data["plan_sha256"] != digest
        or any(data[k] != plan[k] for k in IDENTITY)
        or not all(_text(data[k]) for k in RUN_IDENTITY)
        or not _aware_time(data["recorded_at"])
        or data["source"] != source
        or not isinstance(data["observations"], dict)
    ):
        block(
            "capture_identity",
            "Acquisition schema, revision, source, run or plan digest is invalid.",
        )
        # Show the operator what is pending without reading observations from
        # a capture that cannot be associated with this unit and plan.
        for rule in plan["checks"]:
            pending = _check(rule, None, None, None)
            if rule["kind"] != "unresolved":
                pending.update(
                    code="awaiting_identified_capture",
                    reason="This check requires an identified capture for the selected plan.",
                )
            rows.append(pending)
    else:
        observations = data["observations"]
        rule_ids = {r["id"] for r in plan["checks"]}
        if extra := set(observations) - rule_ids:
            block(
                "unexpected_observations",
                f"Unrecognized observation IDs: {', '.join(sorted(map(str, extra)))}",
            )
        declared = {
            r["id"]: observations[r["id"]]
            for r in plan["checks"]
            if r["kind"] != "unresolved" and r["id"] in observations
        }
        attachments = verify_evidence(
            {**capture, "observations": declared},
            evidence_root,
            registry=registry,
            **evidence_options(plan["checks"]),
        )
        rows.extend(
            _check(
                r, observations.get(r["id"]), data["run_id"], attachments.get(r["id"])
            )
            for r in plan["checks"]
        )
    counts = {
        status: sum(row["status"] == status for row in rows) for status in STATUSES
    }
    report.update(
        checks=rows,
        counts=counts,
        status=next((s for s in ("FAIL", "INCONCLUSIVE") if counts[s]), "PASS"),
    )
    return report
