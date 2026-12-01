from copy import deepcopy

import pytest

from simtrail.inspection_fixture import example_captures
from simtrail.intake_shadow import summarize
from simtrail.intake_store import save


def test_shadow_denominators_do_not_hide_wrong_calls_or_missing_evidence(tmp_path):
    db = tmp_path / "ledger.db"
    samples = example_captures()

    def row(name, verdict, seconds):
        record = save(db, samples[name])
        return {
            "record_id": record["record_id"],
            "unit_id": record["unit_id"],
            "reference_id": "manual-" + name,
            "reference": verdict,
            "station_seconds": seconds,
        }

    # Deliberately disagree with both automated dispositions to exercise both error counts.
    rows = [
        row("healthy", "defective", 60),
        row("faulty", "good", 90),
        row("incomplete", "unresolved", 120),
    ]
    spec = {"schema": "simtrail.shadow-reference/1", "lot": "DEMO", "units": rows}
    summary = summarize(db, spec)
    assert summary["units"] == 3 and summary["cohort"]["source"] == "synthetic"
    assert (
        summary["bad_units_marked_pass"]["rate"] == 1
        and summary["good_units_marked_fail"]["rate"] == 1
    )
    assert (
        summary["needs_review"]["count"] == 1 and summary["unresolved_reference"] == 1
    )
    assert summary["station_seconds_p50"] == 90
    with pytest.raises(ValueError):
        summarize(db, {**spec, "units": rows + [rows[0]]})
    follow = save(db, samples["repaired"], against=rows[1]["record_id"])
    with pytest.raises(ValueError):
        summarize(db, {**spec, "units": [dict(rows[1], record_id=follow["record_id"])]})
    assert (
        summarize(db, {**spec, "units": rows[1:2]})["bad_units_marked_pass"]["rate"]
        is None
    )


def test_mixed_configurations_cannot_be_pooled(tmp_path):
    db = tmp_path / "ledger.db"
    samples = example_captures()
    cases = [samples["healthy"], dict(deepcopy(samples["faulty"]), firmware="other")]
    rows = []
    for i, capture in enumerate(cases):
        r = save(db, capture)
        rows.append(
            {
                "record_id": r["record_id"],
                "unit_id": r["unit_id"],
                "reference": "good",
                "reference_id": str(i),
            }
        )
    with pytest.raises(ValueError, match="cohort"):
        summarize(
            db, {"schema": "simtrail.shadow-reference/1", "lot": "x", "units": rows}
        )
