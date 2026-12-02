import pytest

from simtrail import endurance as e


def bundle(*, source="hardware", duration=40, max_gap=10):
    common = {
        "source": source,
        "profile": "bench",
        "model": "unit-type",
        "configuration": "load-A",
        "unit_id": "unit",
        "run_id": "run",
        "hardware_revision": "a",
        "firmware": "f",
        "fixture_id": "logger",
        "fixture_revision": "board",
        "clock_id": "boot-clock",
    }
    condition = {
        "workload_id": "working",
        "power_id": "supply",
        "environment_id": "chamber",
    }
    reg = {
        "schema": e.REGISTRATION,
        **common,
        **condition,
        "duration_ns": duration,
        "max_gap_ns": max_gap,
        "channels": [
            {
                "id": "link",
                "kind": "counter",
                "quantity": "link_down_events",
                "unit": "events",
                "definition": "Driver carrier down notifications",
                "method": "driver-counter",
                "use": "required",
                "max_delta": 0,
            },
            {
                "id": "temp",
                "kind": "gauge",
                "quantity": "temperature",
                "unit": "milliC",
                "definition": "Temperature at declared sensor",
                "method": "local-probe",
                "use": "required",
                "lower": None,
                "upper": 60_000,
            },
            {
                "id": "frequency",
                "kind": "gauge",
                "quantity": "frequency",
                "unit": "kHz",
                "definition": "Observed clock frequency",
                "method": "clock-readout",
                "use": "reference",
                "lower": None,
                "upper": None,
            },
        ],
    }
    window = {
        "schema": e.WINDOW,
        "registration_sha256": e.plan_digest(reg),
        **common,
        "boot_id": "boot-a",
        "start_ns": 100,
        "end_ns": 140,
        "first_seq": 21,
        "last_seq": 25,
        "complete": True,
    }
    samples = []
    for i in range(5):
        samples.append(
            {
                "seq": 21 + i,
                "t_ns": 100 + i * 10,
                "boot_id": "boot-a",
                "dropped_total": 17,
                "conditions": dict(condition),
                "channels": {
                    "link": {"valid": True, "value": 39, "epoch": "ifindex:11"},
                    "temp": {"valid": True, "value": 60_000 - 500 * i, "epoch": None},
                    "frequency": {"valid": True, "value": 800 - i * 10, "epoch": None},
                },
            }
        )
    opts = {
        "expected_registration_sha256": e.plan_digest(reg),
        "qualified_channels": ["link", "temp", "frequency"],
        "approved_thresholds": ["link", "temp"],
        "qualified_conditions": list(condition),
    }
    return reg, window, samples, opts


def assess(data):
    reg, win, rows, opts = data
    return e.evaluate(reg, win, rows, **opts)


def repin(data):
    reg, window, _, opts = data
    window["registration_sha256"] = opts["expected_registration_sha256"] = (
        e.plan_digest(reg)
    )


def test_stable_nonzero_baseline_proves_zero_increase_and_reports_only_sampled_gauge():
    r = assess(bundle())
    counter, temp, freq = r["channels"]
    assert r["status"] == r["physical_status"] == "PASS"
    assert r["coverage"]["complete"] and r["coverage"]["intervals"] == [[100, 140]]
    assert r["coverage"]["covered_ns"] == 40 and r["coverage"]["longest_gap_ns"] == 0
    assert (
        counter["first_value"] == 39
        and counter["delta_lower"] == counter["delta_upper"] == 0
    )
    assert temp["observed_min"] == 58_000 and temp["observed_max"] == 60_000
    assert freq["status"] == "INCONCLUSIVE" and freq["events"] == []


@pytest.mark.parametrize(
    "fault",
    [
        "drop",
        "lost_sequence",
        "late",
        "missing_close",
        "short_close",
        "missing_first",
        "missing_last",
        "unknown_counter",
        "reboot",
        "renew_epoch",
        "wrap",
        "unset_valid",
        "drop_counter_reset",
        "changed_load",
        "unknown_power",
        "unknown_environment",
        "no_conditions",
        "unqual_method",
        "no_threshold",
        "wrong_order",
        "missing_unit",
        "raw_break",
    ],
)
def test_missing_evidence_never_proves_clean_window(fault):
    data = bundle()
    reg, window, rows, opts = data
    if fault in ("drop", "drop_counter_reset"):
        rows[2]["dropped_total"] = 18 if fault == "drop" else 0
    if fault == "lost_sequence":
        del rows[2]
    if fault == "late":
        rows[2]["t_ns"] += 1
    if fault == "missing_close":
        window.update(complete=False, end_ns=None, last_seq=None)
    if fault == "short_close":
        window["end_ns"] = 130
    if fault == "missing_first":
        rows.pop(0)
    if fault == "missing_last":
        rows.pop()
    if fault == "unknown_counter":
        rows[2]["dropped_total"] = None
    if fault == "reboot":
        rows[2]["boot_id"] = "other"
    if fault == "renew_epoch":
        rows[2]["channels"]["link"]["epoch"] = "new-interface"
    if fault == "wrap":
        for row in rows[2:]:
            row["channels"]["link"]["value"] = 0
    if fault == "unset_valid":
        rows[1]["channels"]["link"]["valid"] = False
    if fault == "changed_load":
        rows[2]["conditions"]["workload_id"] = "idle"
    if fault == "unknown_power":
        rows[2]["conditions"]["power_id"] = None
    if fault == "unknown_environment":
        rows[2]["conditions"]["environment_id"] = None
    if fault == "no_conditions":
        opts["qualified_conditions"] = []
    if fault == "unqual_method":
        opts["qualified_channels"] = ["temp"]
    if fault == "no_threshold":
        opts["approved_thresholds"] = []
    if fault == "wrong_order":
        rows[2]["seq"] = rows[1]["seq"]
    if fault == "missing_unit":
        reg["unit_id"] = window["unit_id"] = None
        repin(data)
    if fault == "raw_break":
        opts["break_before"] = [2]
    report = assess(data)
    assert report["status"] == "INCONCLUSIVE"
    if fault not in ("no_threshold",):
        assert not report["coverage"]["complete"]


def test_proven_event_is_not_erased_by_other_missing_intervals():
    reg, win, rows, opts = bundle()
    for r in rows[1:]:
        r["channels"]["link"]["value"] += 2
    rows.pop(3)
    result = e.evaluate(reg, win, rows, **opts)
    assert result["status"] == "FAIL" and not result["coverage"]["complete"]
    assert result["coverage"]["gaps"] == [[120, 140]]
    ch = result["channels"][0]
    assert ch["delta_lower"] == 2 and ch["delta_upper"] is None
    assert ch["events"] == [
        {"start_ns": 100, "end_ns": 110, "kind": "counter_increment", "value": 2}
    ]


def test_counter_rise_across_unknown_gap_does_not_establish_attribution():
    data = bundle()
    for row in data[2][2:]:
        row["channels"]["link"]["value"] += 1
    data[3]["break_before"] = [2]
    report = assess(data)
    assert report["status"] == "INCONCLUSIVE"
    assert not report["channels"][0]["events"]
    assert report["coverage"]["gaps"] == [[110, 120]]


def test_boundary_bracket_without_increment_is_clean_but_increment_may_be_outside():
    data = bundle(duration=38)
    report = assess(data)
    assert report["planned_end_ns"] == 138 and report["end_ns"] == 140
    assert report["status"] == "PASS"
    data[2][-1]["channels"]["link"]["value"] += 1
    report = assess(data)
    ch = report["channels"][0]
    assert (
        ch["coverage"]["complete"]
        and ch["status"] == "INCONCLUSIVE"
        and ch["reason"] == "boundary_increment_ambiguous"
    )
    assert (ch["delta_lower"], ch["delta_upper"]) == (0, 1)
    assert ch["events"] == [
        {
            "start_ns": 130,
            "end_ns": 140,
            "kind": "counter_boundary_increment",
            "value": 1,
        }
    ]


def test_exact_temperature_limits_and_observability_are_distinct():
    data = bundle()
    _reg, _win, rows, opts = data
    rows[2]["channels"]["temp"]["value"] += 1001
    report = assess(data)
    assert report["status"] == "FAIL"
    assert report["channels"][1]["events"] == [
        {"start_ns": 120, "end_ns": 120, "kind": "above_limit", "value": 60001}
    ]
    opts["approved_thresholds"] = ["link"]
    report = assess(data)
    assert (
        report["status"] == "INCONCLUSIVE"
        and report["channels"][1]["observed_max"] == 60001
    )
    assert report["coverage"]["complete"]
    # A sender cannot substitute a frequency number for the missing temperature sensor.
    rows[2]["channels"]["temp"] = {"valid": False, "value": 60001, "epoch": None}
    assert assess(data)["channels"][1]["observed_max"] == 60000


def test_earlier_close_or_untrusted_hash_cannot_attribute_later_fault():
    reg, win, rows, opts = bundle()
    rows[-1]["channels"]["temp"]["value"] = 99_000
    assert (
        e.evaluate(reg, win | {"end_ns": 120, "last_seq": 23}, rows, **opts)["status"]
        == "INCONCLUSIVE"
    )
    assert (
        e.evaluate(reg, win, rows, **opts, source_integrity=False)["status"]
        == "INCONCLUSIVE"
    )


def test_during_changed_workload_and_after_reboot_are_not_verified_failures():
    for field in ("boot", "conditions"):
        reg, win, rows, opts = bundle()
        rows[2]["channels"]["temp"]["value"] = 99_000
        if field == "boot":
            rows[2]["boot_id"] = "other"
        else:
            rows[2]["conditions"]["power_id"] = "other"
        assert e.evaluate(reg, win, rows, **opts)["status"] == "INCONCLUSIVE"


def test_registration_identity_and_policy_scope():
    reg, window, rows, opts = bundle()
    assert e.policy_digest(reg) == e.policy_digest(
        reg | {"unit_id": "another", "run_id": "next"}
    )
    assert e.policy_digest(reg) != e.policy_digest(reg | {"environment_id": "warmer"})
    for key in (
        "model",
        "configuration",
        "fixture_revision",
        "firmware",
        "unit_id",
        "source",
        "clock_id",
        "run_id",
        "registration_sha256",
    ):
        with pytest.raises(ValueError):
            e.evaluate(reg, window | {key: "other"}, rows, **opts)
    with pytest.raises(ValueError):
        e.evaluate(reg | {"duration_ns": 30}, window, rows, **opts)


def test_public_archive_observations_without_clock_or_conditions_remain_visible():
    data = bundle()
    reg, window, rows, _opts = data
    for key in e.OPTIONAL_IDENTITY:
        reg[key] = window[key] = None
    for r in reg["channels"]:
        r["use"] = "reference"
    window["boot_id"] = None
    window["complete"] = False
    for row in rows:
        row.update(
            boot_id=None, dropped_total=None, conditions=dict.fromkeys(e.CONDITIONS)
        )
    repin(data)
    report = assess(data)
    assert (
        report["status"] == "INCONCLUSIVE"
        and report["channels"][1]["observed_min"] == 58000
    )
    assert not report["coverage"]["intervals"]


def test_missing_acquisition_never_invents_a_window_or_disappears_a_channel():
    reg, _, _, opts = bundle()
    r = e.evaluate(reg, None, [], **opts)
    assert (
        r["status"] == "INCONCLUSIVE"
        and r["start_ns"] is None
        and r["planned_end_ns"] is None
    )
    assert r["coverage"]["longest_gap_ns"] is None and not r["coverage"]["gaps"]
    assert len(r["channels"]) == 3 and all(
        c["observed_max"] is None for c in r["channels"]
    )


def test_limits_and_non_measurements_are_rejected():
    reg, window, rows, opts = bundle()
    for change in (
        {"max_gap_ns": 41},
        {"duration_ns": True},
        {"channels": []},
        {"channels": reg["channels"] * 2},
    ):
        with pytest.raises(ValueError):
            e.validate_registration(reg | change)
    for changes in (
        {"break_before": [True]},
        {"approved_thresholds": ["unregistered"]},
        {"source_integrity": 1},
    ):
        with pytest.raises(ValueError):
            e.evaluate(reg, window, rows, **(opts | changes))


def test_contradictory_duplicate_does_not_prove_a_fault_at_that_tick():
    data = bundle()
    _, window, rows, _ = data
    rows[2]["channels"]["temp"]["value"] = 85_000
    duplicate = {**rows[2], "channels": rows[1]["channels"]}
    rows.insert(3, duplicate)
    report = assess(data)
    assert (
        report["status"] == "INCONCLUSIVE"
        and "sample_order_invalid" in report["issues"]
    )
    assert not report["channels"][1]["events"]
    assert report["raw_last_sample_ns"] == window["end_ns"]


def test_apparent_counter_jump_after_unannounced_reset_is_not_a_hard_failure():
    data = bundle()
    _, _, rows, _ = data
    rows[1]["channels"]["link"]["value"] = 0
    report = assess(data)
    assert report["status"] == "INCONCLUSIVE" and not report["channels"][0]["events"]
    assert "counter_reset_or_epoch_changed" in report["channels"][0]["issues"]


def test_source_tamper_withholds_raw_extrema_and_windowless_draft_is_empty():
    reg, win, rows, opts = bundle()
    result = e.evaluate(reg, win, rows, **opts, source_integrity=False)
    assert all(
        c["observed_min"] is None and c["observed_max"] is None
        for c in result["channels"]
    )


def test_reports_which_operating_condition_was_missing_or_different():
    data = bundle()
    data[2][1]["conditions"]["environment_id"] = None
    data[2][3]["conditions"]["workload_id"] = "idle"
    report = assess(data)
    readings = report["condition_observations"]
    assert readings["environment_id"]["missing_samples"] == 1
    assert readings["workload_id"]["first_mismatch"] == {
        "t_ns": 130,
        "observed": "idle",
    }
    assert readings["power_id"]["matching_samples"] == 5
    assert report["unresolved_required_channels"] == ["link", "temp"]
