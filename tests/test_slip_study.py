import json
from pathlib import Path

from simtrail import slip_study as s


def signals(count=8):
    base = {name: 0.25 for name in s.FEATURE_NAMES}
    shift = {**base, s.SUPPORT_COUNT: count}
    if count >= s.MIN_CONTACT_PAIRS:
        shift.update({name: 0.3 for name in s.FK_FEATURES})
    return {p: dict(shift if p == s.PROBE_NAME else base) for p in s.ALL_PROBES}


def test_motion_and_features_are_separate_ablations():
    table = signals()
    raw, enriched = (s.arm_view(table, arm) for arm in ("shift", "shift_fk"))
    assert tuple(raw) == tuple(enriched)
    assert raw["stride"] == enriched["stride"]
    assert set(raw[s.PROBE_NAME]) == set(s.FEATURE_NAMES)
    assert set(enriched[s.PROBE_NAME]) - set(raw[s.PROBE_NAME]) == {
        s.SUPPORT_COUNT,
        *s.FK_FEATURES,
    }


def test_insufficient_double_support_consumes_one_probe_and_abstains():
    result = s.decide("shift_fk", None, signals(count=0))
    assert result["diagnosis"] == "unknown" and result["probes_used"] == 1
    assert [x["profile"] for x in result["steps"]] == [s.PROBE_NAME]
    assert not (set(s.FK_FEATURES) & result["steps"][0]["features"].keys())


def test_frozen_holdout_packaged_with_no_calibration_seed_overlap():
    spec = s.matrix()
    original = (
        Path(__file__).resolve().parents[1] / "benchmarks/faults/slip-holdout.json"
    )
    assert spec["holdout"] == json.loads(original.read_text())
    holdout = [c for c in s.cases(spec) if c["split"] == "holdout"]
    assert len(holdout) == 32 and {c["truth"] for c in holdout} == set(s.LABELS)
    original_duck = s.read_matrix()
    for split in ("calibration", "development", "holdout"):
        assert not set(spec["holdout"]["nuisance_seeds"]) & set(
            original_duck[split]["nuisance_seeds"]
        )
