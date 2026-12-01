"""Sealed simulated fault harness. A probe returns deployed-channel summaries only."""

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
import math

import numpy as np

from . import duck, duck_fast

PROBES = ("stand", "crawl", "stride", "pulse", "stop_go")
PROBE_SECONDS = 4.0
WARMUP_SECONDS = 0.60
_MAX_DELAY_MS = 400
FEATURE_NAMES = (
    "gyro_rms_rad_s",
    "accel_variation_rms_m_s2",
    "encoder_speed_rms_rad_s",
    "command_tracking_rms_rad",
    "command_encoder_lag_s",
    "gyro_proprio_residual_rms_rad_s",
    "accel_proprio_residual_rms_m_s2",
    "gyro_proprio_lag_s",
    "foot_switch_rate_hz",
    "double_support_fraction",
)


@dataclass(frozen=True)
class FaultSpec:
    """Private environment parameters. Never pass this object to a diagnostician."""

    imu_delay_ms: int = 0
    actuator_delay_ms: int = 0
    floor_friction: float = 0.6

    def __post_init__(self):
        for delay in (self.imu_delay_ms, self.actuator_delay_ms):
            if type(delay) is not int or not 0 <= delay <= _MAX_DELAY_MS or delay % 20:
                raise ValueError(
                    "Delays must be whole 20 ms ticks between 0 and 400 ms."
                )
        if (
            not math.isfinite(self.floor_friction)
            or not 0.01 <= self.floor_friction <= 2.0
        ):
            raise ValueError("Floor sliding friction must be in [0.01, 2].")


def _request(probe, tick):
    if probe == "stand":
        return 0.0
    if probe == "crawl":
        return 0.08
    if probe == "stride":
        return 0.18
    if probe == "pulse":
        return 0.18 if tick % 40 < 20 else 0.04
    if probe == "stop_go":
        return 0.0 if tick < 65 or 120 <= tick < 155 else 0.16
    raise ValueError(f"Unknown probe {probe!r}")


@contextmanager
def _surface(model, coefficient):
    # The upstream floor has higher priority than both feet. Its first friction
    # component supplies both tangential coefficients on each foot-floor contact.
    floor = model.geom("floor").id
    previous = float(model.geom_friction[floor, 0])
    model.geom_friction[floor, 0] = coefficient
    try:
        yield
    finally:
        model.geom_friction[floor, 0] = previous


def _rms(values):
    return float(np.sqrt(np.mean(np.square(values))))


def _estimated_lag(reference, response):
    """Lag of best centered vector correlation on a common observation window."""
    max_lag = 12
    tail = response[max_lag:]
    tail = tail - tail.mean(axis=0)
    scores = []
    for lag in range(max_lag + 1):
        head = reference[max_lag - lag : len(reference) - lag]
        head = head - head.mean(axis=0)
        divisor = np.linalg.norm(head) * np.linalg.norm(tail)
        scores.append(float(np.sum(head * tail) / max(divisor, 1e-12)))
    return float(np.argmax(scores) / duck.CONTROL_HZ)


class _Instrumentation:
    def __init__(self, fault, seed, read_sensors):
        if type(seed) is not int or seed < 0:
            raise ValueError(
                "The initial-condition seed must be a nonnegative integer."
            )
        self.seed = seed
        self.delay = fault.actuator_delay_ms // 20
        self.pending = deque(maxlen=self.delay + 1)
        self.probe_ticks = (
            int(PROBE_SECONDS * duck.CONTROL_HZ) if read_sensors else None
        )
        self.rows = []
        self.predict = duck_fast._frozen_filter() if read_sensors else None

    def initialize(self, model, data):
        # Nuisance variation includes a small reset attitude and joint offset.
        # It is identical across probes and fault classes for the same seed.
        rng = np.random.default_rng(self.seed)
        roll, pitch = rng.uniform(-0.014, 0.014, size=2) / 2
        cr, sr = math.cos(roll), math.sin(roll)
        cp, sp = math.cos(pitch), math.sin(pitch)
        data.qpos[3:7] = [cr * cp, sr * cp, cr * sp, -sr * sp]
        addresses = model.jnt_qposadr[model.actuator_trnid[:, 0]]
        data.qpos[addresses] += rng.uniform(-0.006, 0.006, size=model.nu)

    def apply(self, requested, rest):
        if self.delay == 0:
            return requested
        if not self.pending:
            self.pending.extend(rest.copy() for _ in range(self.delay))
        self.pending.append(requested.copy())
        return self.pending[0]

    def observe(
        self, tick, seen_imu, speed, q, dq, history, requested, contacts, phase
    ):
        if self.probe_ticks is None or tick <= WARMUP_SECONDS * duck.CONTROL_HZ:
            return
        # The released observer uses proprioception alone for its prediction.
        # Giving the fusion routine zero IMU and removing the fusion scale
        # extracts that prediction without reading actual, undelayed IMU.
        prediction = (
            self.predict(np.zeros(6), speed, q, dq, history, contacts, phase)
            / duck_fast.FUSION
        )
        self.rows.append(
            (
                seen_imu.copy(),
                q.copy(),
                dq.copy() / 0.05,
                requested.copy(),
                np.array(contacts),
                prediction,
            )
        )

    def features(self):
        imu, q, dq, requested, contacts, prediction = [
            np.asarray(column) for column in zip(*self.rows)
        ]
        gyro, accel = imu[:, :3], imu[:, 3:]
        values = (
            _rms(gyro),
            _rms(accel - accel.mean(axis=0)),
            _rms(dq),
            _rms(requested - q),
            _estimated_lag(requested, q),
            _rms(gyro - prediction[:, :3]),
            _rms(accel - prediction[:, 3:]),
            _estimated_lag(prediction[:, :3], gyro),
            np.abs(np.diff(contacts, axis=0)).sum()
            * duck.CONTROL_HZ
            / (len(contacts) - 1),
            np.mean(np.all(contacts > 0, axis=1)),
        )
        if not np.isfinite(values).all():
            raise ValueError("Nonfinite sensor observation.")
        return {k: round(float(v), 7) for k, v in zip(FEATURE_NAMES, values)}


def run_probe(model, actor, fault: FaultSpec, probe_name: str, nuisance_seed: int = 0):
    """Run one four-second reset experiment; return the same feature keys for every cause."""
    if probe_name not in PROBES:
        raise ValueError(f"Unknown probe {probe_name!r}")
    capture = _Instrumentation(fault, nuisance_seed, True)
    with _surface(model, fault.floor_friction):
        duck._run_trial(
            model,
            actor,
            0.0,
            fault.imu_delay_ms,
            command=lambda tick: _request(probe_name, tick),
            instrumentation=capture,
        )
    return capture.features()


def score_run(model, actor, fault: FaultSpec, *, speed, nuisance_seed, repair=False):
    """Post-diagnosis scoring only. Return physics outcome; never feed it to run_probe."""
    if not math.isfinite(speed) or not 0 <= speed <= 0.35:
        raise ValueError("Command speed must be in [0, 0.35] m/s.")
    inject = _Instrumentation(fault, nuisance_seed, False)
    observer = duck_fast._frozen_filter() if repair else None
    with _surface(model, fault.floor_friction):
        result = duck._run_trial(
            model,
            actor,
            speed,
            fault.imu_delay_ms,
            instrumentation=inject,
            imu_filter=observer,
        )
    return {
        k: result[k]
        for k in ("outcome", "fall_s", "end_s", "forward_m", "max_tilt_deg")
    }
