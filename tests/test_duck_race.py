from simtrail.duck_race import step_response, summarize


def test_fall_before_distance_gate_has_no_finishing_speed():
    record = {
        "motion_samples": [{"t": 0, "x": 0}, {"t": 1.5, "x": 0.11}],
        "forward_m": 0.11,
        "outcome": "fell",
    }
    score = summarize(record)
    assert score["first_gate_s"] == 1.5
    assert score["first_meter_s"] is None and score["finished_mean_mps"] is None
    assert score["mean_speed_mps"] == 0.11 / 8


def test_step_is_compared_to_the_same_clock_and_requires_sustained_extra_speed():
    def motion(extra):
        return {
            "motion_samples": [
                {"t": i / 50, "x": extra * max(0, (i / 50) - 2)} for i in range(140)
            ]
        }

    assert step_response(motion(0.05), motion(0)) == 0.20
    assert step_response(motion(0.05), motion(0.05)) is None
