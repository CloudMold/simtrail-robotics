import hashlib
import json

import pytest

from simtrail.endurance_capture import collect, seal_interrupted


def write(path, obj):
    data = (json.dumps(obj, sort_keys=True) + "\n").encode()
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def station(tmp_path):
    reg = {
        "schema": "simtrail.endurance-registration/1",
        "source": "synthetic",
        "profile": "feeder",
        "model": "bench",
        "configuration": "A",
        "unit_id": "test-unit",
        "firmware": "1",
        "hardware_revision": "1",
        "fixture_id": "jig",
        "fixture_revision": "2",
        "clock_id": "test-clock",
        "run_id": "run-A",
        "workload_id": "exercise-A",
        "power_id": "bench-power",
        "environment_id": "room",
        "duration_ns": 4_000_000_000,
        "max_gap_ns": 1_100_000_000,
        "channels": [
            {
                "id": "stalls",
                "kind": "counter",
                "quantity": "stalls",
                "unit": "count",
                "method": "fixture latch",
                "definition": "Cumulative confirmed stalls",
                "use": "required",
                "max_delta": 0,
            }
        ],
    }
    pin = write(tmp_path / "reg.json", reg)
    write(
        tmp_path / "inputs.json",
        {
            "schema": "simtrail.endurance-inputs/1",
            "live_ref": "feed.json",
            "max_feed_age_ns": 500_000_000,
            "synthetic_boot_id": "virtual-boot",
            "channels": {"stalls": {"reader": "live_feed"}},
        },
    )
    return reg, pin


def feed(tmp, t, *, value=7):
    write(
        tmp / "feed.json",
        {
            "schema": "simtrail.endurance-live/1",
            "t_ns": t,
            "unit_id": "test-unit",
            "run_id": "run-A",
            "boot_id": "virtual-boot",
            "clock_id": "test-clock",
            "conditions": {
                "workload_id": "exercise-A",
                "power_id": "bench-power",
                "environment_id": "room",
            },
            "dropped_total": 0,
            "channels": {
                "stalls": {"valid": True, "value": value, "epoch": "sensor-A"}
            },
        },
    )


def do(tmp, pin, clock, nap):
    return collect(
        tmp / "reg.json",
        tmp / "inputs.json",
        tmp / "capture",
        evidence_root=tmp,
        period_ns=1_000_000_000,
        expected_registration_sha256=pin,
        clock=clock,
        sleep=nap,
    )


def test_stream_records_measured_times_and_never_seals_a_live_writer(tmp_path):
    _, pin = station(tmp_path)
    now = [100_000_000_000]
    feed(tmp_path, now[0])

    def sleep(seconds):
        with pytest.raises(ValueError, match="in use"):
            seal_interrupted(tmp_path / "capture", evidence_root=tmp_path)
        now[0] += round(seconds * 1e9)
        feed(tmp_path, now[0])

    close = do(tmp_path, pin, lambda: now[0], sleep)
    raw = (tmp_path / "capture/samples.jsonl").read_bytes()
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 5 and close["complete"] and close["last_seq"] == 4
    assert close["raw"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert [r["channels"]["stalls"]["value"] for r in rows] == [7] * 5
    assert all(r["conditions"]["power_id"] == "bench-power" for r in rows)


def test_dead_producer_and_skipped_poll_are_preserved(tmp_path):
    _, pin = station(tmp_path)
    now = [100_000_000_000]
    feed(tmp_path, now[0])
    calls = 0

    def sleep(seconds):
        nonlocal calls
        calls += 1
        now[0] += round(seconds * 1e9) + (2_000_000_000 if calls == 1 else 0)
        if calls > 1:
            feed(tmp_path, now[0])

    close = do(tmp_path, pin, lambda: now[0], sleep)
    rows = [
        json.loads(x)
        for x in (tmp_path / "capture/samples.jsonl").read_bytes().splitlines()
    ]
    assert close["complete"] and [r["seq"] for r in rows] == [0, 3, 4]
    assert (
        rows[1]["conditions"]["workload_id"] is None
        and rows[1]["channels"]["stalls"]["valid"] is False
    )
    assert rows[-1]["dropped_total"] == 2


def test_operator_interrupt_and_hard_stop_do_not_fabricate_tail(tmp_path):
    _, pin = station(tmp_path)
    now = 5_000_000_000
    feed(tmp_path, now)

    def stop(_):
        raise KeyboardInterrupt

    close = do(tmp_path, pin, lambda: now, stop)
    assert close["complete"] is False and close["last_seq"] == 0
    with pytest.raises(ValueError, match="close record"):
        seal_interrupted(tmp_path / "capture", evidence_root=tmp_path)
    (tmp_path / "capture/acquisition.json").unlink()
    recovered = seal_interrupted(tmp_path / "capture", evidence_root=tmp_path)
    assert (
        recovered["complete"] is False
        and recovered["last_seq"] is None
        and recovered["end_ns"] is None
    )
    assert recovered["raw"] == close["raw"]


def test_wrong_pin_cannot_start_recording(tmp_path):
    station(tmp_path)
    with pytest.raises(ValueError, match="digest"):
        do(tmp_path, "0" * 64, lambda: 0, lambda s: None)
    assert not (tmp_path / "capture").exists()


def test_collector_output_is_independently_replayable_and_archivable(tmp_path, capsys):
    from simtrail.cli import main
    from simtrail.endurance import policy_digest

    reg, _ = station(tmp_path)

    # These are explicitly fictional qualifications for testing the file workflow.
    def proof(name):
        p = tmp_path / (name + ".txt")
        p.write_text("Fictional fixture document: " + name)
        return {"ref": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}

    qual = {
        "schema": "simtrail.endurance-qualification/1",
        "policy_sha256": policy_digest(reg),
        "approved_by": "synthetic-fixture",
        "conditions": {
            k: proof(k) for k in ("workload_id", "power_id", "environment_id")
        },
        "channels": {
            "stalls": {
                "method_evidence": proof("detector-method"),
                "threshold_evidence": proof("criterion"),
            }
        },
    }
    write(tmp_path / "qual.json", qual)
    protocol = {
        k: v for k, v in reg.items() if k not in ("unit_id", "run_id", "firmware")
    }
    protocol["schema"] = "simtrail.endurance-protocol/1"
    write(tmp_path / "protocol.json", protocol)
    root = ["--evidence-root", str(tmp_path)]
    cfg = tmp_path / "registered.json"
    assert (
        main(
            [
                "endurance",
                "register",
                "--protocol",
                str(tmp_path / "protocol.json"),
                "--unit-id",
                reg["unit_id"],
                "--run-id",
                reg["run_id"],
                "--firmware",
                reg["firmware"],
                "--qualification",
                "qual.json",
                "--collector-config",
                "inputs.json",
                *root,
                "--out",
                str(cfg),
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    now = [100_000_000_000]
    feed(tmp_path, now[0])

    def sleep(seconds):
        now[0] += round(seconds * 1e9)
        feed(tmp_path, now[0])

    pin = receipt["registration_sha256"]
    collect(
        cfg,
        tmp_path / "inputs.json",
        tmp_path / "live",
        evidence_root=tmp_path,
        period_ns=1_000_000_000,
        expected_registration_sha256=pin,
        clock=lambda: now[0],
        sleep=sleep,
    )
    sel = ["--registration", str(cfg), "--expect-registration-sha256", pin]
    acq = ["--acquisition", "live/acquisition.json", *root]
    assert (
        main(
            [
                "endurance",
                "evaluate",
                *sel,
                *acq,
                "--index-out",
                str(tmp_path / "idx.json"),
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "PASS" and result["physical_status"] == "INCONCLUSIVE"
    index_sha = hashlib.sha256((tmp_path / "idx.json").read_bytes()).hexdigest()
    assert (
        main(
            [
                "endurance",
                "replay",
                "idx.json",
                *root,
                "--expect-index-sha256",
                index_sha,
                "--format",
                "html",
                "--out",
                str(tmp_path / "view.html"),
            ]
        )
        == 0
    )
    stage = tmp_path / "stage.json"
    cap = tmp_path / "capture.json"
    assert main(["endurance", "station-plan", *sel, "--out", str(stage)]) == 0
    assert (
        main(
            [
                "endurance",
                "receive",
                *sel,
                *acq,
                "--station-plan",
                str(stage),
                "--out",
                str(cap),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        main(
            [
                "intake",
                "run",
                str(cap),
                "--plan",
                str(stage),
                *root,
                "--db",
                str(tmp_path / "station.sqlite"),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["report"]["status"] == "PASS"
    mapping = json.loads((tmp_path / "inputs.json").read_bytes())
    mapping["live_ref"] = "switched.json"
    write(tmp_path / "inputs.json", mapping)
    with pytest.raises(ValueError, match="registered path or SHA"):
        collect(
            cfg,
            tmp_path / "inputs.json",
            tmp_path / "other",
            evidence_root=tmp_path,
            period_ns=1_000_000_000,
            expected_registration_sha256=pin,
            clock=lambda: 0,
            sleep=lambda s: None,
        )


def test_driver_readers_use_declared_quantities_and_report_missing_context(
    tmp_path, monkeypatch
):
    from simtrail import endurance_capture as capture

    reg, _ = station(tmp_path)
    reg["channels"] = [
        {"id": "T", "kind": "gauge", "quantity": "temperature", "unit": "mdegC"},
        {
            "id": "link",
            "kind": "counter",
            "quantity": "carrier_down_transitions",
            "unit": "count",
        },
    ]
    thermal = "/sys/class/thermal/thermal_zone2/temp"
    counter = "/sys/class/net/test0/carrier_down_count"
    m = {
        "schema": "simtrail.endurance-inputs/1",
        "synthetic_boot_id": "boot-fixture",
        "max_feed_age_ns": 200_000_000,
        "live_ref": "no-feed",
        "channels": {
            "T": {"reader": "linux_thermal_zone", "path": thermal},
            "link": {"reader": "linux_carrier_down", "path": counter},
        },
    }
    inputs = capture._map(json.dumps(m).encode(), reg)

    def mock_driver(path, limit):
        values = {
            thermal: b"43500\n",
            counter: b"7\n",
            "/sys/class/net/test0/ifindex": b"13\n",
        }
        if str(path) not in values:
            raise FileNotFoundError
        return values[str(path)]

    monkeypatch.setattr(capture, "_file", mock_driver)
    row, _ = capture._sample(
        reg,
        inputs,
        tmp_path / "no-feed",
        lambda: 1000,
        lambda: "boot-fixture",
        None,
        0,
        0,
        "s",
    )
    assert row["channels"]["T"] == {"value": 43500, "epoch": None, "valid": True}
    assert row["channels"]["link"] == {
        "value": 7,
        "epoch": "boot-fixture/13",
        "valid": True,
    }
    assert row["dropped_total"] is None and all(
        x is None for x in row["conditions"].values()
    )
    reg["channels"][1]["quantity"] = "wifi_association_loss"
    with pytest.raises(ValueError, match="quantity"):
        capture._map(json.dumps(m).encode(), reg)


def test_preflight_shows_unknown_context_and_leaves_no_run_files(tmp_path):
    from simtrail.endurance_capture import preflight

    reg, _ = station(tmp_path)
    reg["collector_config"] = {
        "ref": "inputs.json",
        "sha256": hashlib.sha256((tmp_path / "inputs.json").read_bytes()).hexdigest(),
    }
    pin = write(tmp_path / "reg.json", reg)
    now = 3_000_000_000
    kwargs = {
        "evidence_root": tmp_path,
        "expected_registration_sha256": pin,
        "period_ns": 1_000_000_000,
        "clock": lambda: now,
    }
    missing = preflight(tmp_path / "reg.json", tmp_path / "inputs.json", **kwargs)
    assert missing["status"] == "INPUTS_INCOMPLETE" and missing[
        "missing_required_channels"
    ] == ["stalls"]
    feed(tmp_path, now)
    ok = preflight(tmp_path / "reg.json", tmp_path / "inputs.json", **kwargs)
    assert (
        ok["status"] == "INPUTS_READABLE" and ok["endurance_status"] == "INCONCLUSIVE"
    )
    wrong = json.loads((tmp_path / "feed.json").read_bytes())
    wrong["clock_id"] = "different-clock"
    write(tmp_path / "feed.json", wrong)
    assert (
        preflight(tmp_path / "reg.json", tmp_path / "inputs.json", **kwargs)["status"]
        == "INPUTS_INCOMPLETE"
    )
    assert (
        not (tmp_path / "start.json").exists()
        and not (tmp_path / "samples.jsonl").exists()
    )
