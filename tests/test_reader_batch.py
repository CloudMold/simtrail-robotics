import base64
import hashlib
import json

import pytest

from simtrail import quality_readers, reader_batch


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(doc):
    return json.dumps(doc, separators=(",", ":")).encode()


def put(root, name, data):
    (root / name).write_bytes(data)
    return {"ref": name, "sha256": sha(data)}


def setup(
    root,
    intervals,
    *,
    statistic="p95",
    bound=0,
    deadline=22,
    hardware=False,
    omit=None,
    bind=True,
    clock="camera-clock",
    cal_clock="camera-clock",
):
    identity = {
        "source": "hardware" if hardware else "synthetic",
        "unit_id": "unit",
        "hardware_revision": "hw",
        "firmware": "fw",
        "fixture_id": "camera",
        "fixture_revision": "revision",
    }
    cal = None
    if hardware and bound is not None:
        cert = put(
            root, "calibration-record.txt", b"Test record for clock uncertainty."
        )
        descriptor = {
            "schema": reader_batch.CALIBRATION,
            **identity,
            "calibration_id": "test-cal",
            "error_bound_ns": bound,
            "clock_id": cal_clock,
            "basis": "Local test record",
            "certificate": cert,
        }
        cal = {
            "calibration_id": "test-cal",
            **put(root, "calibration.json", encoded(descriptor)),
        }
    protocol = {
        **identity,
        "readers": ["r1", "r2"],
        "rounds": 2,
        "stimulus_definition": "First visible cue",
        "response_definition": "First visible movement",
        "deadline_ns": deadline,
    }
    ids = [f"trial-{i}" for i in range(len(intervals))]
    registration = {
        "schema": reader_batch.REGISTRATION,
        **protocol,
        "run_id": "batch",
        "trial_ids": ids,
        "statistic": statistic,
        "error_bound_ns": bound,
        "calibration": cal,
    }
    raw = encoded(registration)
    plan = {
        "schema": quality_readers.PLAN,
        **protocol,
        "study_id": "batch",
        "cases": [],
    }
    for i, (lo, hi) in enumerate(intervals):
        if i == omit:
            continue
        # Selecting frame 1 and frame 3 bounds latency by t2-t1 and t3-t0.
        times = [0, 1, 1 + lo, hi]
        frames = [
            {"timestamp_ns": t, "gray8_b64": base64.b64encode(bytes([i, k])).decode()}
            for k, t in enumerate(times)
        ]
        doc = {
            "schema": quality_readers.SEQUENCE,
            **identity,
            "clock_id": clock,
            "case_id": ids[i],
            "width": 2,
            "height": 1,
            "frames": frames,
        }
        if bind:
            doc["batch_binding"] = {
                "run_id": registration["run_id"],
                "registration_sha256": sha(raw),
            }
        evidence = put(root, ids[i] + ".json", encoded(doc))
        plan["cases"].append(
            {
                "case_id": ids[i],
                "source_ref": evidence["ref"],
                "sha256": evidence["sha256"],
            }
        )
    sheets = []
    for reader in protocol["readers"]:
        for round_number in (1, 2):
            rows = [
                {
                    "case_token": quality_readers.case_token(
                        plan, reader, round_number, c["case_id"]
                    ),
                    "stimulus_frame": 1,
                    "response_frame": 3,
                }
                for c in plan["cases"]
            ]
            sheets.append(
                {
                    "schema": quality_readers.SHEET,
                    "plan_sha256": quality_readers._digest(plan),
                    "reader_id": reader,
                    "round_number": round_number,
                    "session_id": f"{reader}-{round_number}",
                    "annotations": rows,
                }
            )
    return raw, plan, sheets


def evaluate(root, setup_args):
    raw, plan, sheets = setup_args
    return reader_batch.evaluate(
        raw, plan, sheets, expected_registration_sha256=sha(raw), evidence_root=root
    )


@pytest.mark.parametrize(
    ("statistic", "rank", "bounds", "outcome"),
    [("p90", 9, (9, 21), "PASS"), ("p95", 10, (19, 1000), "INCONCLUSIVE")],
)
def test_nearest_rank_sorts_endpoints_independently(
    tmp_path, statistic, rank, bounds, outcome
):
    report = evaluate(
        tmp_path,
        setup(tmp_path, [(1, 3)] * 8 + [(19, 21), (9, 1000)], statistic=statistic),
    )
    assert report["rank"] == rank and report["eligible_trials"] == 10
    assert (report["frame"]["lower_ns"], report["frame"]["upper_ns"]) == bounds
    assert (
        report["frame"]["status"]
        == report["adjusted"]["status"]
        == report["status"]
        == outcome
    )
    assert report["physical"]["status"] == "INCONCLUSIVE"
    assert report["disposition"] == "criterion_only"


def test_per_trial_envelope_includes_widest_reader_round(tmp_path):
    raw, plan, sheets = setup(tmp_path, [(19, 35)], deadline=25)
    sheets[0]["annotations"][0]["response_frame"] = 2
    report = evaluate(tmp_path, (raw, plan, sheets))
    trial = report["trials"][0]
    assert (trial["lower_ns"], trial["upper_ns"]) == (0, 35)
    assert trial["scored_reads"] == 4 and report["status"] == "INCONCLUSIVE"


def test_error_bounds_expand_both_sides_and_floor_zero(tmp_path):
    report = evaluate(
        tmp_path, setup(tmp_path, [(1, 3)], bound=9, deadline=5, hardware=True)
    )
    assert report["frame"]["status"] == "PASS"
    assert (report["physical"]["lower_ns"], report["physical"]["upper_ns"]) == (0, 12)
    assert (
        report["calibration"]["status"] == "VERIFIED"
        and report["status"] == "INCONCLUSIVE"
    )
    report = evaluate(
        tmp_path, setup(tmp_path, [(19, 21)], bound=2, deadline=16, hardware=True)
    )
    assert report["physical"]["lower_ns"] == 17 and report["status"] == "FAIL"


def test_hardware_only_with_clock_matched_and_original_calibration(tmp_path):
    args = setup(tmp_path, [(9, 12)], hardware=True, bound=1)
    report = evaluate(tmp_path, args)
    assert (
        report["calibration"]["clock_id"] == "camera-clock"
        and report["physical"]["status"] == "PASS"
    )
    assert report["trials"][0]["clock_id"] == "camera-clock"
    for file in ("calibration-record.txt", "calibration.json"):
        path = tmp_path / file
        before = path.read_bytes()
        path.write_bytes(b"changed")
        report = evaluate(tmp_path, args)
        assert (
            report["frame"]["status"] == "PASS"
            and report["physical"]["status"] == "INCONCLUSIVE"
        )
        assert report["calibration"]["status"] == "UNVERIFIED"
        path.write_bytes(before)
    report = evaluate(
        tmp_path, setup(tmp_path, [(9, 12)], hardware=True, cal_clock="another-clock")
    )
    assert report["status"] == "INCONCLUSIVE" and report["frame"]["status"] == "PASS"
    assert "clock differs" in report["calibration"]["reason"]
    report = evaluate(tmp_path, setup(tmp_path, [(9, 12)], hardware=True, bound=None))
    assert report["frame"]["status"] == "PASS" and report["status"] == "INCONCLUSIVE"


@pytest.mark.parametrize("gap", ["trial", "sheet", "mark", "tampered", "binding"])
def test_missing_or_unrelated_evidence_withholds_entire_percentile(tmp_path, gap):
    raw, plan, sheets = setup(
        tmp_path,
        [(3, 5)] * 12,
        omit=1 if gap == "trial" else None,
        bind=gap != "binding",
    )
    if gap == "sheet":
        sheets.pop()
    elif gap == "mark":
        sheets[0]["annotations"][1]["response_frame"] = None
    elif gap == "tampered":
        (tmp_path / plan["cases"][1]["source_ref"]).write_text("{}")
    report = evaluate(tmp_path, (raw, plan, sheets))
    trial = report["trials"][1]
    assert report["expected_trials"] == 12 and report["eligible_trials"] < 12
    assert report["status"] == report["frame"]["status"] == "INCONCLUSIVE"
    assert report["frame"]["lower_ns"] is None and trial["missing_reads"]
    reasons = {
        "trial": "missing_trial",
        "sheet": "incomplete_readings",
        "mark": "incomplete_readings",
        "tampered": "unverified_source",
        "binding": "batch_binding_mismatch",
    }
    assert trial["reason"] == reasons[gap]


def test_anchored_registration_and_policy_identity(tmp_path):
    raw, plan, sheets = setup(tmp_path, [(1, 3)])
    reg = json.loads(raw)
    assert reader_batch.policy_digest(reg) == reader_batch.policy_digest(
        reg | {"run_id": "new-run"}
    )
    for patch in (
        {"error_bound_ns": 1},
        {"trial_ids": ["replacement"]},
        {"statistic": "p90"},
        {"deadline_ns": 20},
        {"hardware_revision": "v2"},
    ):
        assert reader_batch.policy_digest(reg) != reader_batch.policy_digest(
            reg | patch
        )
    with pytest.raises(ValueError):
        reader_batch.evaluate(
            raw + b" ",
            plan,
            sheets,
            expected_registration_sha256=sha(raw),
            evidence_root=tmp_path,
        )
    for corrupted in (
        raw.replace(b'{"schema"', b'{"schema":"ignored","schema"'),
        raw.replace(b"22,", b"NaN,"),
    ):
        with pytest.raises(ValueError):
            reader_batch.evaluate(
                corrupted,
                plan,
                sheets,
                expected_registration_sha256=sha(corrupted),
                evidence_root=tmp_path,
            )
    for patch in (
        {"study_id": "wrong"},
        {"source": "hardware"},
        {"firmware": "wrong"},
        {"deadline_ns": 21},
        {"readers": ["r1", "r3"]},
    ):
        with pytest.raises(ValueError):
            evaluate(tmp_path, (raw, plan | patch, sheets))
    # A new registration still needs a new acquisition, even if plan IDs were rewritten.
    new_raw = encoded(reg | {"run_id": "different"})
    mismatched = reader_batch.evaluate(
        new_raw,
        plan | {"study_id": "different"},
        [],
        expected_registration_sha256=sha(new_raw),
        evidence_root=tmp_path,
    )
    assert mismatched["trials"][0]["reason"] == "batch_binding_mismatch"
