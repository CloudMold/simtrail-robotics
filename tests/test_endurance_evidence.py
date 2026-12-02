"""Generated station logs exercise the ingest contract without running equipment."""

import csv
import hashlib
import io
import json
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from simtrail import endurance
from simtrail import endurance_evidence as ev


def put(root, ref, value):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        value
        if isinstance(value, bytes)
        else (json.dumps(value, indent=2) + "\n").encode()
    )
    path.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def make_station(
    root,
    *,
    run_id="soak-1",
    source="hardware",
    case="pass",
    acquisition_id=None,
    recorded_at="2026-01-01T00:00:00Z",
    start_ns=1_000_000,
    unit_id="one",
    firmware="v1",
    hardware_revision="A",
    model="robot",
    configuration="base",
    qualify=True,
    fmt="jsonl",
    intervals=4,
    period_ns=1_000_000_000,
    collector_config=True,
):
    reg = {
        "schema": endurance.REGISTRATION,
        "source": source,
        "profile": "bench",
        "model": model,
        "configuration": configuration,
        "unit_id": unit_id,
        "run_id": run_id,
        "hardware_revision": hardware_revision,
        "firmware": firmware,
        "fixture_id": "test-stand",
        "fixture_revision": "1",
        "clock_id": "station-counter",
        "workload_id": "cycle",
        "power_id": "bench-supply",
        "environment_id": "chamber",
        "duration_ns": intervals * period_ns,
        "max_gap_ns": min(intervals * period_ns, period_ns * 3 // 2),
        "channels": [
            {
                "id": "disconnects",
                "kind": "counter",
                "quantity": "link drops",
                "unit": "count",
                "method": "network-device-cumulative",
                "definition": "Test interface counts transitions to down",
                "use": "required",
                "max_delta": 0,
            },
            {
                "id": "temp",
                "kind": "gauge",
                "quantity": "thermistor",
                "unit": "mC",
                "method": "test-thermistor",
                "definition": "Fixture recorded temperature",
                "use": "required",
                "lower": None,
                "upper": 80_000,
            },
        ],
    }
    if qualify:

        def proof(name):
            return put(
                root,
                f"qualification/{name}.txt",
                f"Fictional {name} source supporting a test only.".encode(),
            )

        qual = {
            "schema": "simtrail.endurance-qualification/1",
            "policy_sha256": endurance.policy_digest(reg),
            "approved_by": "fixture author",
            "channels": {
                c["id"]: {
                    "method_evidence": proof(c["id"] + "-sense"),
                    "threshold_evidence": proof(c["id"] + "-threshold"),
                }
                for c in reg["channels"]
            },
            "conditions": {k: proof(k) for k in endurance.CONDITIONS},
        }
        reg["qualification"] = put(root, "qualification.json", qual)
    else:
        reg["qualification"] = None
    if collector_config:
        reg["collector_config"] = put(
            root,
            "qualified-input-map.txt",
            b"Fictional external test station wiring: cumulative interface transitions + thermistor.",
        )
    pin = put(root, f"reg-{run_id}.json", reg)["sha256"]
    aid = acquisition_id or str(
        UUID(bytes=hashlib.sha256(run_id.encode()).digest()[:16], version=4)
    )
    start = {
        "schema": ev.START_SCHEMA,
        "registration_sha256": pin,
        "acquisition_id": aid,
        "recorded_at": recorded_at,
        **{k: reg[k] for k in endurance.IDENTITY},
        "boot_id": "observed-boot",
        "start_ns": start_ns,
        "first_seq": 472,
    }
    if collector_config:
        start["collector_config_sha256"] = reg["collector_config"]["sha256"]
    s_link = put(root, f"{run_id}/start.json", start)
    rows = []
    for n in range(intervals + 1):
        if case in ("gap", "fault-gap") and n == 3 or case == "short" and n > 2:
            continue
        rows.append(
            {
                "acquisition_id": aid,
                "run_id": run_id,
                "seq": 472 + n,
                "t_ns": start_ns + n * period_ns,
                "boot_id": "new-boot"
                if case == "reboot" and n >= 3
                else "observed-boot",
                "dropped_total": 4,
                "conditions": {k: reg[k] for k in endurance.CONDITIONS},
                "channels": {
                    "disconnects": {
                        "valid": True,
                        "value": 7 + int(n >= 1 and case in ("fault", "fault-gap")),
                        "epoch": "epoch-1",
                    },
                    "temp": {"valid": True, "value": 35_000 + n, "epoch": None},
                },
            }
        )
    if fmt == "jsonl":
        raw = b"".join((json.dumps(r) + "\n").encode() for r in rows)
    else:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=ev.csv_header(reg))
        writer.writeheader()
        for r in rows:
            row = {k: v for k, v in r.items() if k not in ("conditions", "channels")}
            row.update(r["conditions"])
            for cid, observed in r["channels"].items():
                row.update(
                    {
                        f"{cid}.{k}": str(v).lower() if type(v) is bool else v
                        for k, v in observed.items()
                    }
                )
            writer.writerow(row)
        raw = buffer.getvalue().encode()
    raw_link = put(root, f"{run_id}/samples.{fmt}", raw)
    ended_at = (
        datetime.fromisoformat(recorded_at)
        + timedelta(seconds=(rows[-1]["t_ns"] - start_ns) / 1e9)
    ).isoformat()
    acq = {
        "schema": ev.ACQUISITION_SCHEMA,
        "start": s_link,
        "raw": raw_link,
        "format": fmt,
        "complete": case != "short",
        "row_count": len(rows),
        "end_ns": rows[-1]["t_ns"],
        "last_seq": rows[-1]["seq"],
        "ended_at": ended_at,
    }
    ref = f"{run_id}/close.json"
    put(root, ref, acq)
    return reg, pin, ref


def build(root, reg, pin, ref):
    return ev.build_endurance(
        f"reg-{reg['run_id']}.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )


def replay(root, index):
    link = put(root, "archive/index.json", index)
    return ev.replay_endurance(
        link["ref"], expected_index_sha256=link["sha256"], evidence_root=root
    )


@pytest.mark.parametrize("fmt", ["csv", "jsonl"])
@pytest.mark.parametrize(
    "case,expected",
    [
        ("pass", "PASS"),
        ("fault", "FAIL"),
        ("gap", "INCONCLUSIVE"),
        ("short", "INCONCLUSIVE"),
        ("reboot", "INCONCLUSIVE"),
        ("fault-gap", "FAIL"),
    ],
)
def test_raw_formats_reconstruct_coverage_and_retain_confirmed_events(
    tmp_path, fmt, case, expected
):
    reg, pin, ref = make_station(tmp_path, fmt=fmt, case=case)
    idx, report = build(tmp_path, reg, pin, ref)
    assert report["status"] == report["physical_status"] == expected, report
    assert (
        report["sample_count"] in (3, 4, 5)
        and report["evidence_integrity"] == "VERIFIED"
    )
    assert replay(tmp_path, idx) == report
    assert report["channels"][0]["observed_min"] == 7
    if case == "reboot":
        assert report["first_sample_ns"] is report["last_sample_ns"] is None


def test_each_previously_frozen_source_is_reopened_on_replay(tmp_path):
    reg, pin, ref = make_station(tmp_path)
    idx, report = build(tmp_path, reg, pin, ref)
    assert report["status"] == "PASS"
    raw = tmp_path / reg["run_id"] / "samples.jsonl"
    old = raw.read_bytes()
    raw.write_bytes(old + b" ")
    bad = replay(tmp_path, idx)
    assert bad["status"] == "INCONCLUSIVE" and bad["evidence_integrity"] == "UNVERIFIED"
    raw.write_bytes(old)
    (tmp_path / "qualification/temp-sense.txt").unlink()
    bad = replay(tmp_path, idx)
    assert bad["evidence"]["qualification"]["status"] == "UNVERIFIED"
    assert bad["channels"][1]["status"] == "INCONCLUSIVE"
    raw.unlink()
    assert replay(tmp_path, idx)["raw_sha256"] is None


def rewrite_raw(root, ref, edit):
    close = json.loads((root / ref).read_bytes())
    file = root / close["raw"]["ref"]
    lines = file.read_bytes().splitlines(keepends=True)
    close["raw"] = put(root, close["raw"]["ref"], b"".join(edit(lines)))
    put(root, ref, close)


@pytest.mark.parametrize(
    "damage", ["unterminated", "wrong_count", "malformed", "foreign"]
)
def test_frozen_bytes_with_recording_damage_cannot_supply_clean_pass(tmp_path, damage):
    reg, pin, ref = make_station(tmp_path)
    if damage == "unterminated":
        rewrite_raw(tmp_path, ref, lambda rows: rows[:-1] + [rows[-1].rstrip(b"\r\n")])
    elif damage == "wrong_count":
        doc = json.loads((tmp_path / ref).read_bytes())
        doc["row_count"] += 1
        put(tmp_path, ref, doc)
    elif damage == "malformed":
        rewrite_raw(tmp_path, ref, lambda rows: [*rows[:2], b"broken\n", *rows[2:]])
    else:
        rewrite_raw(
            tmp_path,
            ref,
            lambda rows: [rows[0].replace(b"soak-1", b"other-run"), *rows[1:]],
        )
    _, r = build(tmp_path, reg, pin, ref)
    assert r["status"] == "INCONCLUSIVE"
    assert r["evidence_integrity"] == (
        "UNVERIFIED" if damage == "foreign" else "VERIFIED"
    )


def test_interruption_never_synthesizes_clock_or_tail(tmp_path):
    reg, pin, ref = make_station(tmp_path, case="fault-gap")
    closing = json.loads((tmp_path / ref).read_bytes())
    closing.update(
        complete=False, row_count=None, end_ns=None, last_seq=None, ended_at=None
    )
    put(tmp_path, ref, closing)
    _, r = build(tmp_path, reg, pin, ref)
    assert r["ended_at"] is None and r["end_ns"] is None
    assert r["status"] == "FAIL"
    idx, r = build(tmp_path, reg, pin, None)
    assert (
        r["sample_count"] == 0
        and r["status"] == "INCONCLUSIVE"
        and len(r["channels"]) == 2
    )
    assert replay(tmp_path, idx) == r


def test_synthetic_and_unqualified_runs_do_not_certify_physical_units(tmp_path):
    reg, pin, ref = make_station(tmp_path, source="synthetic")
    _, r = build(tmp_path, reg, pin, ref)
    assert (r["status"], r["physical_status"]) == ("PASS", "INCONCLUSIVE")
    reg, pin, ref = make_station(tmp_path, qualify=False, source="hardware")
    _, r = build(tmp_path, reg, pin, ref)
    assert r["status"] == r["physical_status"] == "INCONCLUSIVE"


def test_registration_and_evidence_roots_cannot_be_substituted(tmp_path):
    root = tmp_path / "root"
    reg, pin, ref = make_station(root)
    with pytest.raises(ValueError):
        build(root, reg, "0" * 64, ref)
    old = root / reg["run_id"] / "samples.jsonl"
    outside = tmp_path / "outside"
    old.rename(outside)
    old.symlink_to(outside)
    _, r = build(root, reg, pin, ref)
    assert (
        r["status"] == "INCONCLUSIVE" and r["evidence"]["raw"]["status"] == "UNVERIFIED"
    )


def test_hardware_requires_actual_frozen_configuration(tmp_path):
    reg, pin, ref = make_station(tmp_path, collector_config=False)
    _, report = build(tmp_path, reg, pin, ref)
    assert (
        report["status"] == "INCONCLUSIVE"
        and report["channels"][0]["observed_min"] == 7
    )
    reg, pin, ref = make_station(tmp_path)
    idx, good = build(tmp_path, reg, pin, ref)
    assert good["evidence"]["collector_config"]["status"] == "VERIFIED"
    (tmp_path / reg["collector_config"]["ref"]).write_text("other input")
    assert replay(tmp_path, idx)["evidence_integrity"] == "UNVERIFIED"
    reg, pin, ref = make_station(tmp_path)
    close = json.loads((tmp_path / ref).read_bytes())
    start = json.loads((tmp_path / close["start"]["ref"]).read_bytes())
    start["collector_config_sha256"] = "4" * 64
    close["start"] = put(tmp_path, close["start"]["ref"], start)
    put(tmp_path, ref, close)
    _, bad = build(tmp_path, reg, pin, ref)
    assert (
        bad["status"] == "INCONCLUSIVE"
        and bad["evidence"]["collector_config"]["reason"]
        == "collector_configuration_mismatch"
    )


def test_oversized_or_cut_final_line_preserves_prior_known_fault(tmp_path):
    reg, pin, ref = make_station(tmp_path, case="fault")
    rewrite_raw(tmp_path, ref, lambda rows: [*rows[:-1], b"{" + b" " * 70_000])
    _, r = build(tmp_path, reg, pin, ref)
    assert r["status"] == "FAIL" and r["raw_input"]["line_issues"] == [
        {"line": 5, "reason": "raw_line_size_limit"}
    ]


def test_native_mapping_rechecks_reused_feed_without_reading_live_paths(tmp_path):
    reg, pin, ref = make_station(tmp_path)
    native = {
        "schema": "simtrail.endurance-inputs/1",
        "live_ref": "not-read-on-replay.json",
        "max_feed_age_ns": 1_000_000_000,
        "channels": {k: {"reader": "live_feed"} for k in ("temp", "disconnects")},
    }
    reg["collector_config"] = put(tmp_path, "input-map.json", native)
    pin = put(tmp_path, "reg-soak-1.json", reg)["sha256"]
    close = json.loads((tmp_path / ref).read_bytes())
    start = json.loads((tmp_path / close["start"]["ref"]).read_bytes())
    start.update(
        registration_sha256=pin,
        collector_config_sha256=reg["collector_config"]["sha256"],
    )
    close["start"] = put(tmp_path, close["start"]["ref"], start)
    lines = (tmp_path / close["raw"]["ref"]).read_bytes().splitlines()

    def with_origin(reuse):
        out = []
        for i, line in enumerate(lines):
            row = json.loads(line)
            t = row["t_ns"]
            row["origin"] = {
                "read_begin_ns": t - 10,
                "read_end_ns": t,
                "feed_t_ns": t - (1_000_000_000 if reuse and i == 2 else 0),
                "feed_sha256": hashlib.sha256(
                    str(i - 1 if reuse and i == 2 else i).encode()
                ).hexdigest(),
            }
            out.append((json.dumps(row) + "\n").encode())
        close["raw"] = put(tmp_path, close["raw"]["ref"], b"".join(out))
        put(tmp_path, ref, close)
        return build(tmp_path, reg, pin, ref)[1]

    assert with_origin(False)["status"] == "PASS"
    disputed = with_origin(True)
    assert (
        disputed["status"] == "INCONCLUSIVE"
        and "unconfirmed_native_input_claim" in disputed["issues"]
    )


def test_foreign_row_and_interleaved_malformed_record_cannot_create_an_event(tmp_path):
    reg, pin, ref = make_station(tmp_path, case="fault")
    rewrite_raw(tmp_path, ref, lambda rows: [rows[0], b"not-json\n", *rows[1:]])
    _, r = build(tmp_path, reg, pin, ref)
    assert r["status"] == "INCONCLUSIVE" and r["channels"][0]["delta_lower"] == 0


@pytest.mark.parametrize(
    "changed", ["future", "incomplete", "missing_last", "different_boot"]
)
def test_untrusted_or_partial_utc_close_is_never_a_retest_ordering_bound(
    tmp_path, changed
):
    reg, pin, ref = make_station(
        tmp_path, case="reboot" if changed == "different_boot" else "pass"
    )
    receipt = json.loads((tmp_path / ref).read_bytes())
    if changed == "future":
        receipt["ended_at"] = "2036-12-31T00:00:00Z"
    if changed == "incomplete":
        receipt.update(complete=False, stop_reason="operator_interrupt")
    if changed == "missing_last":
        receipt["last_seq"] = None
    put(tmp_path, ref, receipt)
    _, r = build(tmp_path, reg, pin, ref)
    assert r["ended_at"] is None and r["reported_ended_at"] == receipt["ended_at"]
    assert r["stop_reason"] == receipt.get("stop_reason")


def test_stop_reason_is_metadata_and_utc_bound_is_derived_from_actual_span(tmp_path):
    reg, pin, ref = make_station(tmp_path)
    receipt = json.loads((tmp_path / ref).read_bytes())
    receipt["stop_reason"] = "planned_window_elapsed"
    put(tmp_path, ref, receipt)
    _, r = build(tmp_path, reg, pin, ref)
    assert (
        r["status"] == "PASS"
        and r["ended_at"] == receipt["ended_at"]
        and r["stop_reason"] == "planned_window_elapsed"
    )
    receipt["complete"] = False
    put(tmp_path, ref, receipt)
    assert build(tmp_path, reg, pin, ref)[1]["status"] == "INCONCLUSIVE"
    receipt["stop_reason"] = "invented"
    put(tmp_path, ref, receipt)
    assert build(tmp_path, reg, pin, ref)[1]["evidence_integrity"] == "UNVERIFIED"
