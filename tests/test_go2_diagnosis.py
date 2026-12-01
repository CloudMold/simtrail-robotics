import importlib.util

import numpy as np
import pytest

from simtrail import go2, go2_diagnosis as transfer


def test_transfer_uses_disjoint_simulated_conditions():
    training = set(transfer._conditions("calibration"))
    held = set(transfer._conditions("held_out"))
    assert len(held) == 18 and not (training & held)
    assert {x[-1] for x in training}.isdisjoint({x[-1] for x in held})
    for fault, i in (("low_friction", 1), ("torque_derating", 2)):
        assert {x[i] for x in training if x[0] == fault}.isdisjoint(
            {x[i] for x in held if x[0] == fault}
        )


@pytest.mark.skipif(
    importlib.util.find_spec("torch") is None or not go2.assets_available(),
    reason="requires optional Go2 assets and torch",
)
def test_faults_change_real_mujoco_limits_and_only_sensor_features_escape():
    body = transfer._new_body(0.11, 7.5, 17)
    assert np.all(body.model.actuator_ctrllimited)
    assert np.allclose(body.model.actuator_ctrlrange, [-7.5, 7.5])
    for leg in ("FL", "FR", "RL", "RR"):
        assert body.model.geom(leg).friction[0] == 0.11
        assert body.model.geom(leg).priority[0] > body.model.geom("floor").priority[0]
    observed = transfer.run_probe("stride", None, None, 17)
    assert set(observed) == set(transfer.FEATURES)
    assert observed == transfer.run_probe("stride", None, None, 17)
    assert observed != transfer.run_probe("stride", 0.11, None, 17)
    assert observed != transfer.run_probe("stride", None, 7.5, 17)
