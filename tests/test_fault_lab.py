from importlib.util import find_spec

import mujoco
import numpy as np
import pytest

from simtrail import duck, fault_lab as lab


def test_actuator_fifo_applies_the_earlier_command_and_copies_it():
    rig = lab._Instrumentation(lab.FaultSpec(actuator_delay_ms=40), 4, False)
    rest = np.zeros(1)
    desired = np.ones(1)
    assert rig.apply(desired, rest) == pytest.approx([0])
    desired[:] = 2
    assert rig.apply(desired, rest) == pytest.approx([0])
    assert rig.apply(np.full(1, 3), rest) == pytest.approx([1])


@pytest.fixture
def duck_runtime():
    if not find_spec("onnxruntime") or not all(
        (duck.cache_dir() / n).is_file() for n in duck.FILES
    ):
        pytest.skip("requires duck extra and pinned public assets")
    return duck.load(duck.cache_dir())


def test_injection_changes_real_contact_friction_and_restores_model(duck_runtime):
    model, _ = duck_runtime
    floor = model.geom("floor").id
    mu = model.geom_friction[floor].copy()
    with lab._surface(model, 0.19):
        data = mujoco.MjData(model)
        mujoco.mj_resetDataKeyframe(model, data, model.key("home").id)
        for _ in range(120):
            mujoco.mj_step(model, data)
        foot_bodies = {model.body(n).id for n in ("foot_assembly", "foot_assembly_2")}
        contacts = [
            c
            for c in data.contact
            if floor in (c.geom1, c.geom2)
            and foot_bodies.intersection(
                (model.geom_bodyid[c.geom1], model.geom_bodyid[c.geom2])
            )
        ]
        assert contacts
        for c in contacts:
            assert c.friction[:2] == pytest.approx([0.19, 0.19])
    np.testing.assert_equal(model.geom_friction[floor], mu)


def test_probe_reproducible_and_schema_does_not_identify_cause(duck_runtime):
    model, actor = duck_runtime
    baseline = lab.run_probe(model, actor, lab.FaultSpec(), "pulse", 21)
    for spec in (
        lab.FaultSpec(imu_delay_ms=100),
        lab.FaultSpec(actuator_delay_ms=60),
        lab.FaultSpec(floor_friction=0.25),
    ):
        obs = lab.run_probe(model, actor, spec, "pulse", 21)
        assert tuple(obs) == tuple(baseline) == lab.FEATURE_NAMES
        assert obs != baseline
        assert all(np.isfinite(v) for v in obs.values())
    assert baseline == lab.run_probe(model, actor, lab.FaultSpec(), "pulse", 21)
    assert baseline != lab.run_probe(model, actor, lab.FaultSpec(), "pulse", 22)


def test_fault_parameters_and_unrecognized_probe_rejected():
    with pytest.raises(ValueError):
        lab.FaultSpec(imu_delay_ms=21)
    with pytest.raises(ValueError):
        lab.FaultSpec(floor_friction=float("nan"))
    with pytest.raises(ValueError):
        lab.run_probe(None, None, lab.FaultSpec(), "read_ground_truth")
