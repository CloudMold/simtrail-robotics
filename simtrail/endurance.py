"""Evaluate observations on one preregistered monotonic-clock endurance window."""

import re
from copy import deepcopy

from .inspection import _digest
from .quality_readers import _integer, _keys, _sha, _text

REGISTRATION = "simtrail.endurance-registration/1"
WINDOW = "simtrail.endurance-window/1"
REPORT = "simtrail.endurance-report/1"
IDENTITY = (
    "source",
    "profile",
    "model",
    "configuration",
    "unit_id",
    "run_id",
    "hardware_revision",
    "firmware",
    "fixture_id",
    "fixture_revision",
    "clock_id",
)
OPTIONAL_IDENTITY = (
    "unit_id",
    "hardware_revision",
    "firmware",
    "fixture_id",
    "fixture_revision",
)
CONDITIONS = ("workload_id", "power_id", "environment_id")
MAX_NS = 2**63 - 1
DETAIL_LIMIT = 512


def _tick(n):
    return _integer(n, 0, MAX_NS)


def validate_registration(reg):
    if (
        not _keys(
            reg,
            {"schema", *IDENTITY, *CONDITIONS, "duration_ns", "max_gap_ns", "channels"},
        )
        or reg["schema"] != REGISTRATION
    ):
        raise ValueError("Invalid endurance registration schema or fields.")
    if (
        not all(
            _text(reg[k], 256) or k in OPTIONAL_IDENTITY and reg[k] is None
            for k in (*IDENTITY, *CONDITIONS)
        )
        or reg["source"] not in ("hardware", "synthetic")
        or not _integer(reg["duration_ns"], 1, MAX_NS)
        or not _integer(reg["max_gap_ns"], 1, reg["duration_ns"])
    ):
        raise ValueError(
            "Declare one source, clock, assembly, operating conditions, duration and maximum sampling gap."
        )
    rules = reg["channels"]
    if not isinstance(rules, list) or not 1 <= len(rules) <= 32:
        raise ValueError("Declare 1–32 monitored channels.")
    ids = set()
    common = {"id", "kind", "quantity", "unit", "method", "definition", "use"}
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("kind") not in ("counter", "gauge"):
            raise ValueError(
                "Only cumulative counters and sampled integer gauges are supported."
            )
        bounds = {"max_delta"} if rule["kind"] == "counter" else {"lower", "upper"}
        if (
            not _keys(rule, common | bounds)
            or not isinstance(rule["id"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", rule["id"])
            or rule["id"].casefold() in ids
            or rule["use"] not in ("required", "reference")
            or not all(
                _text(rule[k], 2048)
                for k in ("quantity", "method", "definition", "unit")
            )
        ):
            raise ValueError(
                "Each channel needs a unique ID, quantity, unit, documented method and role."
            )
        ids.add(rule["id"].casefold())
        if any(
            rule[k] is not None
            and not _integer(rule[k], 0 if k == "max_delta" else -MAX_NS, MAX_NS)
            for k in bounds
        ):
            raise ValueError(
                "Use integer limits in the declared unit, or null for unspecified limits."
            )
        if (
            rule["kind"] == "gauge"
            and rule["lower"] is not None
            and rule["upper"] is not None
            and rule["lower"] > rule["upper"]
        ):
            raise ValueError("Lower bound exceeds upper bound.")
    return deepcopy(reg)


def plan_digest(registration):
    return _digest(validate_registration(registration))


def policy_digest(registration):
    policy = validate_registration(registration)
    for name in ("unit_id", "run_id"):
        del policy[name]
    return _digest(policy)


def _append(intervals, left, right):
    if left >= right:
        return
    if intervals and intervals[-1][1] == left:
        intervals[-1][1] = right
    else:
        intervals.append([left, right])


def _intersection(first, second):
    out = []
    i = j = 0
    while i < len(first) and j < len(second):
        a, b = first[i]
        c, d = second[j]
        _append(out, max(a, c), min(b, d))
        if b <= d:
            i += 1
        if d <= b:
            j += 1
    return out


def _coverage(intervals, start, end, ok):
    cursor = start
    gaps = []
    for l, r in intervals:
        if l > cursor:
            gaps.append([cursor, l])
        cursor = r
    if end is not None and cursor < end:
        gaps.append([cursor, end])
    return {
        "complete": bool(ok and end is not None and not gaps),
        "covered_ns": sum(r - l for l, r in intervals),
        "longest_gap_ns": max((r - l for l, r in gaps), default=0)
        if end is not None
        else None,
        "intervals": intervals[:DETAIL_LIMIT],
        "gaps": gaps[:DETAIL_LIMIT],
        "interval_count": len(intervals),
        "gap_count": len(gaps),
        "details_truncated": max(len(intervals), len(gaps)) > DETAIL_LIMIT,
    }


def _window(reg, window, pin):
    if (
        not _keys(
            window,
            {
                "schema",
                *IDENTITY,
                "registration_sha256",
                "boot_id",
                "start_ns",
                "end_ns",
                "first_seq",
                "last_seq",
                "complete",
            },
        )
        or window["schema"] != WINDOW
        or window["registration_sha256"] != pin
        or any(reg[k] != window[k] for k in IDENTITY)
    ):
        raise ValueError(
            "Window differs from its registered identity, clock or registration digest."
        )
    if (
        not _tick(window["start_ns"])
        or window["start_ns"] + reg["duration_ns"] > MAX_NS
        or not _tick(window["first_seq"])
        or window["end_ns"] is not None
        and not _tick(window["end_ns"])
        or window["last_seq"] is not None
        and not _tick(window["last_seq"])
        or window["boot_id"] is not None
        and not _text(window["boot_id"], 256)
        or type(window["complete"]) is not bool
    ):
        raise ValueError("Malformed start/end receipt metadata.")


def _prepare(reg, window, samples, start, end, condition_keys, breaks):
    rows = []
    issues = set()
    prev = None
    ordered = True
    first = last = None
    conflict_seq = conflict_time = None
    boot_closed = False
    names = {r["id"] for r in reg["channels"]}
    for index, raw in enumerate(samples):
        if (
            not _keys(
                raw,
                {"seq", "t_ns", "boot_id", "dropped_total", "conditions", "channels"},
            )
            or not _tick(raw["seq"])
            or not _tick(raw["t_ns"])
        ):
            issues.add("invalid_sample_record")
            rows.append(None)
            continue
        seq, t = raw["seq"], raw["t_ns"]
        last = {"seq": seq, "t": t}
        if first is None:
            first = last
        if prev and (t <= prev[1] or seq <= prev[0]):
            issues.add("sample_order_invalid")
            ordered = False
            if window["boot_id"] is not None and raw["boot_id"] == window["boot_id"]:
                if seq <= prev[0]:
                    conflict_seq = (
                        min(conflict_seq, seq) if conflict_seq is not None else seq
                    )
                if t <= prev[1]:
                    conflict_time = (
                        min(conflict_time, t) if conflict_time is not None else t
                    )
        prev = (seq, t)
        if not ordered:
            rows.append(None)
            continue
        valid_channels = isinstance(raw["channels"], dict)
        if not valid_channels or set(raw["channels"]) - names:
            issues.add("undeclared_or_invalid_channels")
        if (
            _text(raw["boot_id"], 256)
            and window["boot_id"] is not None
            and raw["boot_id"] != window["boot_id"]
        ):
            boot_closed = True
        matches_boot = not boot_closed and (
            window["boot_id"] is not None and raw["boot_id"] == window["boot_id"]
        )
        conditions = raw["conditions"]
        matches_conditions = (
            _keys(conditions, CONDITIONS)
            and condition_keys == set(CONDITIONS)
            and all(conditions[k] == reg[k] for k in CONDITIONS)
        )
        rows.append(
            {
                "seq": seq,
                "break_before": index in breaks,
                "attributable": seq >= window["first_seq"]
                and (window["last_seq"] is None or seq <= window["last_seq"])
                and (window["end_ns"] is None or t <= window["end_ns"]),
                "t": t,
                "boot": matches_boot,
                "conditions": matches_conditions,
                "readbacks": conditions if isinstance(conditions, dict) else {},
                "dropped": raw["dropped_total"]
                if _integer(raw["dropped_total"], 0, 2**64 - 1)
                else None,
                "channels": raw["channels"] if valid_channels else {},
            }
        )
    if not ordered:
        # Two records claiming the same acquisition sequence or tick cannot prove
        # an event at that contested boundary. Earlier disjoint intervals remain usable.
        for row in rows:
            if row and (
                (conflict_seq is not None and row["seq"] >= conflict_seq)
                or (conflict_time is not None and row["t"] >= conflict_time)
            ):
                row["attributable"] = False
    if first is None or first["seq"] != window["first_seq"]:
        issues.add("start_sequence_missing")
    if last is None or last["seq"] != window["last_seq"]:
        issues.add("end_sequence_missing")
    if not window["complete"] or window["end_ns"] is None or window["end_ns"] < end:
        issues.add("incomplete_end_receipt")
    if last and window["end_ns"] is not None and last["t"] > window["end_ns"]:
        issues.add("samples_after_receipt")
    if first and first["t"] > start:
        issues.add("start_sample_missing")
    if last and last["t"] < end:
        issues.add("end_sample_missing")
    if window["boot_id"] is None:
        issues.add("boot_identity_unknown")
    return rows, issues, first, last


def _value(row, rule):
    obs = row["channels"].get(rule["id"])
    if not _keys(obs, {"valid", "value", "epoch"}) or obs["valid"] is not True:
        return None
    if rule["kind"] == "counter":
        if not _integer(obs["value"], 0, 2**64 - 1) or not _text(obs["epoch"], 256):
            return None
    elif not _integer(obs["value"], -MAX_NS, MAX_NS) or obs["epoch"] is not None:
        return None
    return obs


def _channel(rule, rows, start, end, max_gap, *, trust, qualified, approved, global_ok):
    counter = rule["kind"] == "counter"
    intervals = []
    issues = set()
    events = []
    total_events = delta = possible = 0
    observed_min = observed_max = first = last = None
    outside = False
    adjacent = False
    epoch_max = {}
    tainted_epochs = set()
    longest_spacing = None
    brackets = {"start": None, "end": None}

    def event(lo, hi, kind, value):
        nonlocal total_events
        total_events += 1
        if len(events) < DETAIL_LIMIT:
            events.append({"start_ns": lo, "end_ns": hi, "kind": kind, "value": value})

    prior = None
    for row in rows:
        if row is None:
            prior = None
            continue
        t = row["t"]
        obs = _value(row, rule)
        value = obs["value"] if obs else None
        inside = start <= t <= end
        if counter and obs and row["attributable"]:
            epoch = obs["epoch"]
            if value < epoch_max.get(epoch, value):
                # A decrease under one stated reset epoch makes subsequent increases
                # ambiguous (a single bad low reading would otherwise look like a burst).
                tainted_epochs.add(epoch)
            epoch_max[epoch] = max(value, epoch_max.get(epoch, value))
        if inside and obs and row["attributable"]:
            if first is None:
                first = (t, value)
            last = (t, value)
            observed_min = value if observed_min is None else min(observed_min, value)
            observed_max = value if observed_max is None else max(observed_max, value)
            if (
                not counter
                and trust
                and qualified
                and approved
                and row["boot"]
                and row["attributable"]
                and row["conditions"]
            ):
                if rule["lower"] is not None and value < rule["lower"]:
                    event(t, t, "below_limit", value)
                    outside = True
                if rule["upper"] is not None and value > rule["upper"]:
                    event(t, t, "above_limit", value)
                    outside = True
        if inside:
            if not row["attributable"]:
                issues.add("sample_outside_receipts")
            if not row["boot"]:
                issues.add("boot_changed_or_unknown")
            if not row["conditions"]:
                issues.add("operating_conditions_unconfirmed")
            if row["dropped"] is None:
                issues.add("drop_counter_unknown")
            if obs is None:
                issues.add("channel_invalid")
        if prior:
            previous, old = prior
            begin = previous["t"]
            l, r = max(start, begin), min(end, t)
            if l < r:
                longest_spacing = max(t - begin, longest_spacing or 0)
                bad = set()
                if counter and obs and obs["epoch"] in tainted_epochs:
                    bad.add("counter_reset_or_epoch_changed")
                if row["break_before"]:
                    bad.add("interrupted_raw_stream")
                if not (previous["attributable"] and row["attributable"]):
                    bad.add("sample_outside_receipts")
                if not (previous["boot"] and row["boot"]):
                    bad.add("boot_changed_or_unknown")
                if not (previous["conditions"] and row["conditions"]):
                    bad.add("operating_conditions_unconfirmed")
                if row["seq"] != previous["seq"] + 1:
                    bad.add("sequence_gap")
                if (
                    row["dropped"] is None
                    or previous["dropped"] is None
                    or row["dropped"] != previous["dropped"]
                ):
                    bad.add("drop_counter_unknown_or_changed")
                if t - begin > max_gap:
                    bad.add("sampling_gap_exceeded")
                if old is None or obs is None:
                    bad.add("channel_invalid")
                elif counter and (old["epoch"] != obs["epoch"] or value < old["value"]):
                    bad.add("counter_reset_or_epoch_changed")
                issues.update(bad)
                if not bad and trust and qualified:
                    adjacent = True
                    for name, edge in (("start", start), ("end", end)):
                        if begin <= edge <= t:
                            points = [
                                {"t_ns": begin, "value": old["value"]},
                                {"t_ns": t, "value": value},
                            ]
                            brackets[name] = [
                                p for p in points if p["t_ns"] == edge
                            ] or points
                    _append(intervals, l, r)
                    if counter:
                        change = value - old["value"]
                        possible += change
                        if change:
                            full = start <= begin and t <= end
                            if full:
                                delta += change
                            event(
                                begin,
                                t,
                                "counter_increment"
                                if full
                                else "counter_boundary_increment",
                                change,
                            )
        prior = (row, obs)
    if not counter and first is None:
        issues.add("no_in_window_reading")
    if not qualified:
        issues.add("channel_method_unqualified")
    if not approved:
        issues.add("threshold_unapproved")
    threshold_known = (
        rule["max_delta"] is not None
        if counter
        else rule["lower"] is not None or rule["upper"] is not None
    )
    if not threshold_known:
        issues.add("threshold_unspecified")
    temporal_ok = global_ok and not (
        issues - {"threshold_unapproved", "threshold_unspecified"}
    )
    cov = _coverage(intervals, start, end, temporal_ok)
    if not cov["complete"]:
        issues.add("coverage_incomplete")
    status = "INCONCLUSIVE"
    reason = "insufficient_evidence"
    if trust and qualified and approved and threshold_known:
        if outside or counter and delta > rule["max_delta"]:
            status, reason = "FAIL", "observed_limit_violation"
        elif cov["complete"]:
            if counter and possible > rule["max_delta"]:
                reason = "boundary_increment_ambiguous"
                issues.add(reason)
            else:
                status, reason = "PASS", "registered_criterion_met"
    return {
        **rule,
        "status": status,
        "reason": reason,
        "issues": sorted(issues),
        "coverage": cov,
        "boundary_samples": brackets,
        "method_qualified": qualified,
        "threshold_approved": approved,
        "longest_sample_spacing_ns": longest_spacing,
        "observed_min": observed_min,
        "observed_max": observed_max,
        "first_value": first[1] if first else None,
        "last_value": last[1] if last else None,
        "first_sample_ns": first[0] if first else None,
        "last_sample_ns": last[0] if last else None,
        "delta_lower": delta if counter and adjacent else None,
        "delta_upper": possible if counter and cov["complete"] else None,
        "events": events,
        "event_count": total_events,
        "event_count_semantics": "counter_increment_intervals"
        if counter
        else "out_of_limit_sample_records",
        "events_truncated": total_events > len(events),
    }, intervals


def _conditions(reg, rows, start, end, qualified):
    results = {}
    for key in CONDITIONS:
        expected = reg[key]
        matching = missing = different = 0
        first_mismatch = None
        for row in rows:
            if row is None or not start <= row["t"] <= end:
                continue
            actual = row["readbacks"].get(key)
            if not _text(actual, 256):
                missing += 1
            elif actual == expected:
                matching += 1
            else:
                different += 1
                if first_mismatch is None:
                    first_mismatch = {"t_ns": row["t"], "observed": actual}
        results[key] = {
            "expected": expected,
            "method_qualified": key in qualified,
            "matching_samples": matching,
            "missing_samples": missing,
            "different_samples": different,
            "first_mismatch": first_mismatch,
        }
    return results


def evaluate(
    registration,
    window,
    samples,
    *,
    expected_registration_sha256,
    qualified_channels=(),
    approved_thresholds=(),
    qualified_conditions=(),
    source_integrity=True,
    input_issues=(),
    break_before=(),
):
    reg = validate_registration(registration)
    pin = _digest(reg)
    if not _sha(expected_registration_sha256) or expected_registration_sha256 != pin:
        raise ValueError("Registration differs from the independently pinned protocol.")
    if (
        not isinstance(samples, list)
        or len(samples) > 200_000
        or len(samples) * len(reg["channels"]) > 2_000_000
    ):
        raise ValueError("Expected a bounded list of original sample records.")
    ids = {c["id"] for c in reg["channels"]}
    for values, allowed in (
        (qualified_channels, ids),
        (approved_thresholds, ids),
        (qualified_conditions, set(CONDITIONS)),
    ):
        if not isinstance(values, (list, tuple, set, frozenset)) or not all(
            isinstance(v, str) and v in allowed for v in values
        ):
            raise ValueError(
                "Qualification lists must name registered methods, thresholds and conditions."
            )
    if (
        not isinstance(input_issues, (list, tuple, set, frozenset))
        or not all(_text(v, 256) for v in input_issues)
        or type(source_integrity) is not bool
    ):
        raise ValueError("Invalid raw acquisition integrity status.")
    if not isinstance(break_before, (list, tuple, set, frozenset)) or not all(
        _integer(i, 0, len(samples) - 1) for i in break_before
    ):
        raise ValueError("Invalid raw-stream break index.")
    if window is None:
        if samples:
            raise ValueError("Cannot attribute samples without a start receipt.")
        start = end = first = last = None
        rows = []
        issues = {"missing_acquisition"}
    else:
        _window(reg, window, pin)
        start = window["start_ns"]
        end = start + reg["duration_ns"]
        rows, issues, first, last = _prepare(
            reg,
            window,
            samples,
            start,
            end,
            set(qualified_conditions),
            set(break_before),
        )
    if break_before:
        issues.add("interrupted_raw_stream")
    issues.update(input_issues)
    identified = all(reg[k] is not None for k in OPTIONAL_IDENTITY)
    if not source_integrity:
        issues.add("unverified_raw_source")
    if not identified:
        issues.add("incomplete_unit_identity")
    trusted = source_integrity and identified
    stream_ok = not issues
    channels = []
    common = [[start, end]] if window else []
    for rule in reg["channels"]:
        result, intervals = _channel(
            rule,
            rows if source_integrity else (),
            start,
            end,
            reg["max_gap_ns"],
            trust=trusted,
            qualified=rule["id"] in qualified_channels,
            approved=rule["id"] in approved_thresholds,
            global_ok=stream_ok,
        )
        channels.append(result)
        if rule["use"] == "required":
            common = _intersection(common, intervals)
    required = [c for c in channels if c["use"] == "required"]
    if not required:
        issues.add("no_required_criterion")
        common = []
    coverage = _coverage(
        common,
        start,
        end,
        bool(required)
        and stream_ok
        and all(c["coverage"]["complete"] for c in required),
    )
    if not coverage["complete"]:
        issues.add("coverage_incomplete")
    outcomes = {c["status"] for c in required}
    result = (
        "FAIL"
        if "FAIL" in outcomes
        else "PASS"
        if outcomes == {"PASS"} and coverage["complete"]
        else "INCONCLUSIVE"
    )
    return {
        "schema": REPORT,
        **{k: reg[k] for k in (*IDENTITY, *CONDITIONS, "duration_ns", "max_gap_ns")},
        "registration_sha256": pin,
        "policy_sha256": policy_digest(reg),
        "start_ns": start,
        "planned_end_ns": end,
        "end_ns": window["end_ns"] if window else None,
        "boot_id": window["boot_id"] if window else None,
        "source_integrity": source_integrity and window is not None,
        "condition_observations": _conditions(
            reg, rows if source_integrity else (), start, end, qualified_conditions
        ),
        "failed_required_channels": [
            c["id"] for c in required if c["status"] == "FAIL"
        ],
        "unresolved_required_channels": [
            c["id"] for c in required if c["status"] == "INCONCLUSIVE"
        ],
        "sample_count": len(samples),
        "raw_first_sample_ns": first["t"] if first else None,
        "raw_last_sample_ns": last["t"] if last else None,
        "status": result,
        "physical_status": result if reg["source"] == "hardware" else "INCONCLUSIVE",
        "disposition": "criterion_only",
        "issues": sorted(issues),
        "coverage": coverage,
        "channels": channels,
    }
