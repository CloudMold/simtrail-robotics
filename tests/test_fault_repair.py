import pytest

from simtrail.fault_repair import compare_walks


@pytest.mark.parametrize(
    "old,new,delta,effect",
    [
        ("fell", "finished", -0.2, "recovered"),
        ("finished", "fell", 0.9, "new_fall"),
        ("finished", "finished", 0.07, "more_progress"),
        ("finished", "finished", -0.07, "less_progress"),
        ("finished", "finished", 0.01, "within_5cm"),
    ],
)
def test_incident_repair_outcomes(old, new, delta, effect):
    result = compare_walks(
        {"outcome": old, "forward_m": 1.0}, {"outcome": new, "forward_m": 1.0 + delta}
    )
    assert result == {"effect": effect, "delta_forward_m": delta}
