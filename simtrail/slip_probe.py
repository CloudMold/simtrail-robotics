"""Four-second side-to-side weight-transfer experiment with encoder-only foot FK.

The distance between two stationary point contacts is independent of base
translation and orientation. Consecutive double-support foot-marker distance
changes are evidence of inconsistent contact kinematics. Finite foot pads
can also roll, and passive backlash is unobserved; the feature alone cannot
identify friction or detect both feet slipping together.
"""

from itertools import groupby
from math import sin, tau

import mujoco
import numpy as np

from . import duck
from .fault_lab import FaultSpec, _Instrumentation, _surface

PROBE_NAME = "weight_shift"
SUPPORT_COUNT = "double_contact_pairs"
FK_FEATURES = (
    "fk_separation_rate_rms_m_s",
    "fk_separation_rate_p90_m_s",
    "fk_stance_range_mean_m",
)
MIN_CONTACT_PAIRS = 4
FORWARD_MPS = 0.04
LATERAL_MPS = 0.10
HALF_CYCLE_TICKS = 30
ROLL_PERIOD_TICKS = 60
ROLL_AMPLITUDE_ACTION = 0.23  # ±0.0575 rad after the actuator's 0.25 scaling


class _WeightTransferActor:
    """Alternate lateral velocity and apply a bounded equal/opposite hip-roll pulse."""

    def __init__(self, model, actor):
        self.actor = actor
        self.tick = 0
        self.left = model.actuator("left_hip_roll").id
        self.right = model.actuator("right_hip_roll").id

    def run(self, outputs, feeds):
        obs = feeds["obs"].copy()
        sign = 1 if self.tick // HALF_CYCLE_TICKS % 2 == 0 else -1
        obs[0, 7] = sign * LATERAL_MPS
        self.tick += 1
        (action,) = self.actor.run(outputs, {"obs": obs})
        if self.tick > HALF_CYCLE_TICKS:
            phase = tau * (self.tick - HALF_CYCLE_TICKS) / ROLL_PERIOD_TICKS
            load = ROLL_AMPLITUDE_ACTION * sin(phase)
            action = action.copy()
            action[0, self.left] -= load
            action[0, self.right] += load
        return [action]


def _support_statistics(separations):
    """None marks a broken contact; never take differences across that gap."""
    rates, ranges = [], []
    for supported, group in groupby(separations, key=lambda x: x is not None):
        if supported:
            stance = list(group)
            if len(stance) >= 2:
                rates.extend(np.diff(stance) * duck.CONTROL_HZ)
                ranges.append(max(stance) - min(stance))
    features = {SUPPORT_COUNT: float(len(rates))}
    if len(rates) >= MIN_CONTACT_PAIRS:
        values = (
            np.sqrt(np.mean(np.square(rates))),
            np.percentile(np.abs(rates), 90),
            np.mean(ranges),
        )
        features.update(
            {name: round(float(val), 7) for name, val in zip(FK_FEATURES, values)}
        )
    return features


def _encoder_separations(model, rows):
    # Independent fixed-base FK. No data from the simulated floating base,
    # passive backlash joints, actual contact positions or contact solver.
    fk = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, fk, model.key("home").id)
    fk.qpos[:7] = [0, 0, 0, 1, 0, 0, 0]
    actuated = model.jnt_qposadr[model.actuator_trnid[:, 0]]
    neutral = fk.ctrl.copy()
    left, right = model.site("left_foot").id, model.site("right_foot").id
    for measured_offsets, contacts in rows:
        if not all(contacts):
            yield None
            continue
        fk.qpos[actuated] = neutral + measured_offsets
        mujoco.mj_kinematics(model, fk)
        yield float(np.linalg.norm(fk.site_xpos[left] - fk.site_xpos[right]))


def run_slip_probe(model, actor, fault: FaultSpec, nuisance_seed=0):
    """Return public sensor summaries. FK fields are absent when support is insufficient."""
    capture = _Instrumentation(fault, nuisance_seed, True)
    with _surface(model, fault.floor_friction):
        duck._run_trial(
            model,
            _WeightTransferActor(model, actor),
            FORWARD_MPS,
            fault.imu_delay_ms,
            instrumentation=capture,
        )
    measurements = ((q, contacts) for _, q, _, _, contacts, _ in capture.rows)
    return {
        **capture.features(),
        **_support_statistics(_encoder_separations(model, measurements)),
    }
