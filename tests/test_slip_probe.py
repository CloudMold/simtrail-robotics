from importlib.util import find_spec
from types import SimpleNamespace

import numpy as np
import pytest

from simtrail import duck, slip_probe as slip
from simtrail.fault_lab import FEATURE_NAMES, FaultSpec


def test_contact_proxy_breaks_runs_and_reports_insufficient_double_support():
    assert slip._support_statistics([None, 0.1, None, 0.5]) == {slip.SUPPORT_COUNT: 0}
    result = slip._support_statistics([0.1] * 4 + [None] + [0.5] * 4)
    assert result[slip.SUPPORT_COUNT] == 6
    assert all(result[key] == 0 for key in slip.FK_FEATURES)
    ramp = slip._support_statistics([0.1, 0.11, 0.12, 0.13, 0.14])
    assert ramp["fk_separation_rate_rms_m_s"] == pytest.approx(0.5)
    assert ramp["fk_stance_range_mean_m"] == pytest.approx(0.04)


def test_only_the_lateral_command_and_two_hip_roll_targets_are_modified():
    class Recorder:
        def run(self, outputs, feeds):
            self.seen = feeds["obs"]
            return [np.zeros((1, 14))]

    model = SimpleNamespace(
        actuator=lambda n: SimpleNamespace(
            id={"left_hip_roll": 1, "right_hip_roll": 10}[n]
        )
    )
    actor = Recorder()
    wrapped = slip._WeightTransferActor(model, actor)
    zeros = np.zeros((1, 101))
    for _ in range(45):
        (action,) = wrapped.run(None, {"obs": zeros})
    assert not np.any(zeros)
    assert np.flatnonzero(actor.seen).tolist() == [7]
    assert actor.seen[0, 7] == -slip.LATERAL_MPS
    assert np.flatnonzero(action).tolist() == [1, 10]
    assert action[0, 1] == pytest.approx(-slip.ROLL_AMPLITUDE_ACTION)
    assert action[0, 10] == pytest.approx(slip.ROLL_AMPLITUDE_ACTION)


@pytest.mark.skipif(
    not find_spec("onnxruntime")
    or not all((duck.cache_dir() / f).is_file() for f in duck.FILES),
    reason="requires optional duck extra and the public assets",
)
def test_fixed_base_foot_kinematics_runs_on_encoder_inputs_and_real_contacts():
    model, actor = duck.load(duck.cache_dir())
    zero = np.zeros(model.nu)
    leftward = zero.copy()
    leftward[model.actuator("left_hip_roll").id] = 0.04
    center, moved, absent = slip._encoder_separations(
        model,
        [
            (zero, (1, 1)),
            (leftward, (1, 1)),
            (zero, (1, 0)),
        ],
    )
    assert moved < center and absent is None
    before = slip.run_slip_probe(model, actor, FaultSpec(), nuisance_seed=11)
    low = slip.run_slip_probe(
        model, actor, FaultSpec(floor_friction=0.1), nuisance_seed=11
    )
    assert set(before) == set(FEATURE_NAMES) | set(slip.FK_FEATURES) | {
        slip.SUPPORT_COUNT
    }
    assert before[slip.SUPPORT_COUNT] >= slip.MIN_CONTACT_PAIRS
    assert low["fk_separation_rate_rms_m_s"] > before["fk_separation_rate_rms_m_s"]
    assert before == slip.run_slip_probe(model, actor, FaultSpec(), nuisance_seed=11)
