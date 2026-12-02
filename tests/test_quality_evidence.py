import hashlib
import json
import os

import pytest

from simtrail import quality_evidence as ev


def observe(ref, contents=b'{"metric":[3.2,4.0]}', values=None):
    return {
        "evidence": {"ref": ref, "sha256": hashlib.sha256(contents).hexdigest()},
        "values": [3.2, 4] if values is None else values,
    }


def check(root, observation, pointer=None):
    pointers = {"m": pointer} if pointer is not None else {}
    return ev.verify_evidence(
        {"observations": {"m": observation}}, root, pointers=pointers
    )["m"]


@pytest.mark.parametrize(
    "ref",
    [
        "/some/path",
        "../secret",
        "a/../secret",
        "C:/test",
        "C:foo",
        r"a\b",
        "https://example.org/record",
        "",
        "a\nb",
        "a//b",
        ".",
    ],
)
def test_invalid_ref_never_exposes_local_path(tmp_path, ref):
    result = check(tmp_path, observe(ref))
    assert result["status"] == "UNVERIFIED"
    assert result["reason"] == "invalid_relative_ref"
    assert result["ref"] is None


def test_missing_root_file_and_invalid_digest_fail_closed(tmp_path):
    assert check(None, observe("log"))["reason"] == "no_evidence_root"
    assert (
        check(tmp_path / "absent", observe("log"))["reason"]
        == "unavailable_evidence_root"
    )
    assert check(tmp_path, observe("log"))["reason"] == "missing_attachment"
    obs = observe("log")
    obs["evidence"]["sha256"] = "XYZ"
    assert check(tmp_path, obs)["reason"] == "invalid_sha256"


def test_bytes_and_changed_files(tmp_path):
    ref = "part/measurements.bin"
    data = b"\x01" * 2_000_000
    path = tmp_path / ref
    path.parent.mkdir()
    path.write_bytes(data)
    obs = observe(ref, data)
    assert check(tmp_path, obs)["status"] == "VERIFIED"
    assert check(tmp_path, obs)["binding"] == "file_bytes"
    path.write_bytes(b"changed")
    assert check(tmp_path, obs)["reason"] == "sha256_mismatch"


def test_symlinks_bound_to_explicit_root(tmp_path):
    root = tmp_path / "attachments"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    data = b"secret"
    (outside / "log").write_bytes(data)
    (root / "dir").symlink_to(outside, target_is_directory=True)
    (root / "file").symlink_to(outside / "log")
    for ref in ("dir/log", "file"):
        assert check(root, observe(ref, data))["reason"] == "outside_evidence_root"
    (root / "real").write_bytes(data)
    (root / "alias").symlink_to(root / "real")
    assert check(root, observe("alias", data))["status"] == "VERIFIED"
    assert check(tmp_path, observe("attachments"))["reason"] == "not_a_regular_file"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO")
def test_named_pipe_is_never_read(tmp_path):
    os.mkfifo(tmp_path / "pipe")
    assert check(tmp_path, observe("pipe"))["reason"] == "not_a_regular_file"


def test_json_pointer_proves_scalar_or_array_against_read_bytes(tmp_path):
    data = b'{"a/b":{"~x":[3.2,4.0],"flag":true}, "":9}'
    (tmp_path / "m").write_bytes(data)
    obs = observe("m", data)
    assert check(tmp_path, obs, "/a~1b/~0x")["status"] == "VERIFIED"
    assert (
        check(tmp_path, observe("m", data, [4]), "/a~1b/~0x/1")["status"] == "VERIFIED"
    )
    assert (
        check(tmp_path, observe("m", data, [True]), "/a~1b/flag")["status"]
        == "VERIFIED"
    )
    assert (
        check(tmp_path, observe("m", data, [1]), "/a~1b/flag")["reason"]
        == "json_value_mismatch"
    )
    assert check(tmp_path, observe("m", data, [9]), "/")["status"] == "VERIFIED"
    assert check(tmp_path, obs, "/a~1b/~0x/01")["reason"] == "json_pointer_not_found"
    assert check(tmp_path, obs, "/a~1b/~0x/-")["reason"] == "json_pointer_not_found"
    assert check(tmp_path, obs, "/~2")["reason"] == "invalid_json_pointer"
    assert check(tmp_path, obs, "")["reason"] == "json_value_mismatch"
    (tmp_path / "scalar").write_bytes(b"1")
    assert check(tmp_path, observe("scalar", b"1", [1.0]), "")["status"] == "VERIFIED"


def test_supplied_pointer_cannot_replace_plan_pointer(tmp_path):
    data = b'{"real": 60, "other": 90}'
    (tmp_path / "report.json").write_bytes(data)
    obs = observe("report.json", data, [90])
    obs["evidence"]["pointer"] = "/other"
    assert check(tmp_path, obs, "/real")["reason"] == "json_value_mismatch"


@pytest.mark.parametrize(
    "data",
    [b'{"m":1,"m":2}', b'{"m":NaN}', b'{"m":Infinity}', b'{"m":1e999}', b"broken"],
)
def test_bad_json_only_blocks_requested_binding(tmp_path, data):
    (tmp_path / "m").write_bytes(data)
    obs = observe("m", data, [2])
    assert check(tmp_path, obs, "/m")["reason"] == "invalid_json_attachment"
    assert check(tmp_path, obs)["status"] == "VERIFIED"


def test_multiple_references_reuse_one_hash_and_parse(tmp_path, monkeypatch):
    data = b'{"a":1,"b":2}'
    (tmp_path / "m").write_bytes(data)
    original = ev._read_attachment
    calls = []

    def counted(*args):
        calls.append(args)
        return original(*args)

    monkeypatch.setattr(ev, "_read_attachment", counted)
    notes = {"a": observe("m", data, [1]), "b": observe("m", data, [2])}
    rows = ev.verify_evidence(
        {"observations": notes}, tmp_path, pointers={"a": "/a", "b": "/b"}
    )
    assert all(r["status"] == "VERIFIED" for r in rows.values())
    assert len(calls) == 1


def test_archive_rechecks_current_bytes_using_saved_plan(tmp_path, capsys):
    from simtrail import quality
    from simtrail.intake_store import save

    plan = {
        "schema": quality.PLAN_SCHEMA,
        "profile": "bench",
        "hardware_revision": "A",
        "fixture_id": "indicator",
        "fixture_revision": "1",
        "stage": "bench",
        "checks": [
            {
                "id": "signal",
                "kind": "boolean",
                "label": "Indicator responded",
                "basis": "Bench procedure 1",
                "source": "synthetic",
                "expected": True,
                "evidence_pointer": "/flag",
            }
        ],
    }
    capture = quality.template(plan)
    capture.update(
        unit_id="sample",
        run_id="r1",
        firmware="test",
        recorded_at="2026-01-01T00:00:00Z",
    )
    artifact = tmp_path / "indicator.json"
    contents = b'{"flag":true}'
    artifact.write_bytes(contents)
    capture["observations"]["signal"].update(
        run_id="r1", **observe(artifact.name, contents, [True])
    )
    db = tmp_path / "records.sqlite"
    record = save(db, capture, plan=plan, evidence_root=tmp_path)
    assert record["report"]["status"] == "PASS"
    args = [record["record_id"], "--db", str(db), "--evidence-root", str(tmp_path)]
    assert ev.main(args) == 0
    result = json.loads(capsys.readouterr().out)["attachments"]["signal"]
    assert result["binding"] == "json_pointer"
    assert result["pointer"] == "/flag"
    artifact.write_bytes(b'{"flag":false}')
    assert ev.main(args) == 3
    assert (
        json.loads(capsys.readouterr().out)["attachments"]["signal"]["reason"]
        == "sha256_mismatch"
    )


def test_large_attachment_can_be_hashed_but_not_used_for_json_binding(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(ev, "MAX_BOUND_JSON_BYTES", 3)
    contents = b"[1, 2]"
    (tmp_path / "raw").write_bytes(contents)
    obs = observe("raw", contents, [1, 2])
    assert check(tmp_path, obs, "")["reason"] == "json_attachment_too_large"
    assert check(tmp_path, obs)["status"] == "VERIFIED"


@pytest.fixture
def timing_bundle(tmp_path):
    from simtrail.quality_timing import summarize

    folder = tmp_path / "readings"
    folder.mkdir()
    identity = {
        key: key
        for key in (
            "unit_id",
            "run_id",
            "hardware_revision",
            "firmware",
            "fixture_id",
            "fixture_revision",
        )
    }
    identity["source"] = "synthetic"
    common = {"identity": identity, "clock_id": "counter", "time_unit": "ms"}
    manifest = {
        **common,
        "schema": "simtrail.timing-manifest/1",
        "trial_ids": ["first"],
        "observation_ms": 40,
        "stimulus_channel": "switch",
        "response_channel": "mic",
        "end_channel": "logger",
    }
    events = []
    for tick, kind, channel in [
        (0, "stimulus", "switch"),
        (3, "independent_observation", "mic"),
        (41, "window_end", "logger"),
    ]:
        events.append(
            {
                "tick": tick,
                "kind": kind,
                "channel": channel,
                "run_id": "run_id",
                "clock_id": "counter",
                "trial_id": "first",
            }
        )
    events[-1].update(complete=True, dropped_events=0)
    trace = {**common, "schema": "simtrail.timing-trace/1", "events": events}
    manifest_path = folder / "manifest.json"
    trace_path = folder / "trace.json"
    manifest_path.write_text(json.dumps(manifest))
    trace_path.write_text(json.dumps(trace))
    summary = summarize(manifest_path, trace_path)

    def make_capture(doc, values=None):
        artifact = folder / "summary.json"
        contents = json.dumps(doc).encode()
        artifact.write_bytes(contents)
        return {
            **identity,
            "observations": {
                "m": observe(
                    "readings/summary.json", contents, [3] if values is None else values
                )
            },
        }

    return make_capture, summary


def timing_result(folder, capture, pointer="/values", *, untyped=False, deadline=None):
    return ev.verify_evidence(
        capture,
        folder,
        pointers={"m": pointer},
        schemas={} if untyped else {"m": ev.TIMING_SCHEMA},
        deadlines={"m": deadline} if deadline else {},
    )["m"]


@pytest.mark.parametrize(
    "key",
    [
        "unit_id",
        "run_id",
        "firmware",
        "hardware_revision",
        "fixture_id",
        "fixture_revision",
        "source",
    ],
)
def test_timing_summary_must_belong_to_current_acquisition(
    tmp_path, timing_bundle, key
):
    make, summary = timing_bundle
    capture = make(summary)
    capture[key] = "another"
    assert (
        timing_result(tmp_path, capture)["reason"] == "timing_capture_identity_mismatch"
    )


def test_typed_summary_requires_schema_and_entire_raw_replay(tmp_path, timing_bundle):
    make, summary = timing_bundle
    assert (
        timing_result(tmp_path, make(summary))["provenance"]
        == "replayed_manifest_and_trace"
    )
    # Declaring self-consistent values in both summary and observation cannot replace a timed measurement.
    forged = make({**summary, "values": [1]}, [1])
    assert (
        timing_result(tmp_path, forged)["reason"]
        == "timing_summary_differs_from_replay"
    )
    assert (
        timing_result(tmp_path, forged, untyped=True)["reason"]
        == "timing_summary_differs_from_replay"
    )
    assert (
        timing_result(tmp_path, make({"values": [3]}))["reason"]
        == "evidence_schema_mismatch"
    )
    assert (
        timing_result(tmp_path, make({**summary, "manifest_ref": "../manifest.json"}))[
            "reason"
        ]
        == "timing_invalid_manifest_ref"
    )


def test_timing_raw_paths_and_digests_are_rechecked(tmp_path, timing_bundle):
    make, summary = timing_bundle
    capture = make(summary)
    trace = tmp_path / "readings" / "trace.json"
    original = trace.read_bytes()
    trace.write_bytes(original + b" ")
    assert timing_result(tmp_path, capture)["reason"] == "timing_trace_sha256_mismatch"
    trace.unlink()
    assert timing_result(tmp_path, capture)["reason"] == "timing_missing_trace"
    outside = tmp_path / "outside.json"
    outside.write_bytes(original)
    trace.symlink_to(outside)
    capture["observations"]["m"]["evidence"]["ref"] = "summary.json"
    assert timing_result(trace.parent, capture)["reason"] == "outside_evidence_root"


def test_timing_window_is_bound_to_frozen_plan(tmp_path, timing_bundle):
    make, summary = timing_bundle
    capture = make(summary, [True])
    assert (
        timing_result(tmp_path, capture, "/responded_by_deadline", deadline=40)[
            "status"
        ]
        == "VERIFIED"
    )
    assert (
        timing_result(tmp_path, capture, "/responded_by_deadline", deadline=20)[
            "reason"
        ]
        == "timing_observation_window_mismatch"
    )


def test_timing_archive_rechecks_raw_sources(tmp_path, timing_bundle, capsys):
    from simtrail import quality
    from simtrail.intake_store import save

    make, summary = timing_bundle
    partial = make(summary, [True])
    plan = {
        "schema": quality.PLAN_SCHEMA,
        "profile": "test",
        "stage": "test",
        **{
            key: partial[key]
            for key in ("hardware_revision", "fixture_id", "fixture_revision")
        },
        "checks": [
            {
                "id": "m",
                "kind": "boolean",
                "source": "synthetic",
                "label": "Response",
                "basis": "test",
                "expected": True,
                "evidence_pointer": "/responded_by_deadline",
                "evidence_schema": ev.TIMING_SCHEMA,
                "observation_ms": 40,
            }
        ],
    }
    capture = quality.template(plan)
    observed = capture["observations"]["m"]
    capture.update(partial)
    capture["recorded_at"] = "2026-01-01T00:00:00Z"
    capture["observations"]["m"] = {
        **observed,
        **partial["observations"]["m"],
        "run_id": "run_id",
    }
    db = tmp_path / "records.sqlite"
    record = save(db, capture, plan=plan, evidence_root=tmp_path)
    assert record["report"]["status"] == "PASS"
    args = [record["record_id"], "--db", str(db), "--evidence-root", str(tmp_path)]
    assert ev.main(args) == 0
    assert (
        json.loads(capsys.readouterr().out)["attachments"]["m"]["provenance"]
        == "replayed_manifest_and_trace"
    )
    (tmp_path / "readings" / "manifest.json").unlink()
    assert ev.main(args) == 3
    assert (
        json.loads(capsys.readouterr().out)["attachments"]["m"]["reason"]
        == "timing_missing_manifest"
    )
