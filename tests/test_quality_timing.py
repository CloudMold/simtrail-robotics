import hashlib
import json

import pytest

from simtrail.quality_timing import main, summarize


def fixture():
    identity = {
        "source": "synthetic",
        "unit_id": "demo",
        "run_id": "demo-run",
        "firmware": "a",
        "hardware_revision": "a",
        "fixture_id": "lab",
        "fixture_revision": "a",
    }
    m = {
        "schema": "simtrail.timing-manifest/1",
        "identity": identity,
        "clock_id": "station-boot-1",
        "time_unit": "us",
        "observation_ms": 50,
        "trial_ids": ["one", "two"],
        "stimulus_channel": "button",
        "response_channel": "lamp_photodiode",
        "end_channel": "logger",
    }

    def event(trial, tick, kind, chan, **meta):
        return {
            "trial_id": trial,
            "run_id": identity["run_id"],
            "clock_id": m["clock_id"],
            "tick": tick,
            "kind": kind,
            "channel": chan,
            **meta,
        }

    events = [
        event("one", 100, "stimulus", "button"),
        event("one", 1300, "independent_observation", "lamp_photodiode"),
        event("one", 51000, "window_end", "logger", complete=True, dropped_events=0),
        event("two", 52000, "stimulus", "button"),
        event("two", 102000, "independent_observation", "lamp_photodiode"),
        event("two", 102001, "window_end", "logger", complete=True, dropped_events=0),
    ]
    trace = {
        "schema": "simtrail.timing-trace/1",
        "identity": dict(identity),
        "time_unit": "us",
        "clock_id": m["clock_id"],
        "events": events,
    }
    return m, trace


def write(tmp, m, t):
    paths = tmp / "manifest.json", tmp / "trace.json"
    for path, data in zip(paths, (m, t)):
        path.write_text(json.dumps(data) + "\n", encoding="utf-8")
    return paths


@pytest.mark.parametrize("unit,factor", [("us", 1), ("ns", 1000)])
def test_all_trials_in_declared_order_and_raw_file_provenance(tmp_path, unit, factor):
    m, t = fixture()
    m["time_unit"] = t["time_unit"] = unit
    for e in t["events"]:
        e["tick"] *= factor
    m["trial_ids"].reverse()
    paths = write(tmp_path, m, t)
    obj = summarize(*paths)
    assert obj["status"] == "MEASURED" and obj["values"] == [50.0, 1.2]
    assert obj["responded_by_deadline"] == [True, True]
    assert obj["trace_sha256"] == hashlib.sha256(paths[1].read_bytes()).hexdigest()
    assert obj["manifest_sha256"] == hashlib.sha256(paths[0].read_bytes()).hexdigest()
    assert (obj["manifest_ref"], obj["trace_ref"]) == ("manifest.json", "trace.json")


def test_relocatable_input_sidecars_stay_in_the_summary_bundle(tmp_path):
    m, t = fixture()
    raw = tmp_path / "raw"
    raw.mkdir()
    manifest, trace = write(raw, m, t)
    obj = summarize(manifest, trace, summary_dir=tmp_path)
    assert obj["manifest_ref"] == "raw/manifest.json"
    assert obj["trace_ref"] == "raw/trace.json"
    other = tmp_path / "other"
    other.mkdir()
    assert main([str(manifest), str(trace), "--out", str(other / "summary.json")]) == 2


def test_timeout_is_censored_never_replaced_with_deadline_or_dropped(tmp_path):
    m, t = fixture()
    del t["events"][4]
    paths = write(tmp_path, m, t)
    r = summarize(*paths)
    assert r["status"] == "DEADLINE_MISSED" and r["responded_by_deadline"] == [
        True,
        False,
    ]
    assert r["trials"][1]["status"] == "NO_RESPONSE" and "values" not in r
    target = tmp_path / "summary.json"
    assert main([*map(str, paths), "--out", str(target)]) == 1
    original = target.read_bytes()
    assert (
        main([*map(str, paths), "--out", str(target)]) == 2
        and target.read_bytes() == original
    )
    t["events"][-1]["tick"] = 101999
    r = summarize(*write(tmp_path, m, t))
    assert r["status"] == "INCONCLUSIVE" and "responded_by_deadline" not in r


def test_late_but_observed_response_preserves_actual_latency(tmp_path):
    m, t = fixture()
    t["events"][4]["tick"] = t["events"][5]["tick"] = 102100
    r = summarize(*write(tmp_path, m, t))
    assert r["status"] == "DEADLINE_MISSED" and r["values"] == [1.2, 50.1]


@pytest.mark.parametrize(
    "bad",
    [
        "missing_trial",
        "missing_end",
        "duplicate",
        "dropped",
        "no_confirmation",
        "phase_order",
    ],
)
def test_incomplete_rows_withhold_both_plan_evidence_vectors(tmp_path, bad):
    m, t = fixture()
    e = t["events"]
    if bad == "missing_trial":
        del e[3:]
    elif bad == "missing_end":
        e.pop()
    elif bad == "duplicate":
        e.insert(2, dict(e[1]))
    elif bad == "dropped":
        e[-1]["dropped_events"] = 1
    elif bad == "no_confirmation":
        e[-1]["complete"] = 1
    else:
        e[0]["kind"], e[0]["channel"], e[1]["kind"], e[1]["channel"] = (
            e[1]["kind"],
            e[1]["channel"],
            e[0]["kind"],
            e[0]["channel"],
        )
    r = summarize(*write(tmp_path, m, t))
    assert len(r["trials"]) == 2 and r["status"] == "INCONCLUSIVE"
    assert "values" not in r and "responded_by_deadline" not in r


@pytest.mark.parametrize(
    "bad",
    [
        "clock",
        "unit",
        "serial",
        "run",
        "source",
        "negative",
        "backward",
        "echo",
        "model",
        "timer",
        "extra_trial",
        "duplicate_trial",
        "overspec",
        "bad_tick",
    ],
)
def test_invalid_event_contracts_refuse_output(tmp_path, bad):
    m, t = fixture()
    e = t["events"][1]
    if bad == "clock":
        e["clock_id"] = "board-uptime"
    elif bad == "unit":
        t["time_unit"] = "ns"
    elif bad == "serial":
        t["identity"]["unit_id"] = "other"
    elif bad == "run":
        e["run_id"] = "other"
    elif bad == "source":
        t["identity"]["source"] = "hardware"
    elif bad == "negative":
        e["tick"] = -1
    elif bad == "backward":
        e["tick"] = 99
    elif bad == "echo":
        e["channel"] = m["stimulus_channel"]
    elif bad == "model":
        e["kind"] = "model_output"
    elif bad == "timer":
        m["end_channel"] = m["response_channel"]
    elif bad == "extra_trial":
        e["trial_id"] = "extra"
    elif bad == "duplicate_trial":
        m["trial_ids"].append("one")
    elif bad == "overspec":
        e["time_unit"] = "ns"
    else:
        e["tick"] = True
    paths = write(tmp_path, m, t)
    with pytest.raises(ValueError):
        summarize(*paths)
    assert main([*map(str, paths), "--out", str(tmp_path / "output.json")]) == 2
    assert not (tmp_path / "output.json").exists()
