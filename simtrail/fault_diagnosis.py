"""Sequential diagnosis with a finite library of safe simulated probes.

Inputs at inference are selected probe names and returned signal summaries only.
Fit uses labelled examples of known faults. Soft scores are model scores, not
empirically calibrated probabilities of faults on a physical robot.
"""

import math
import random
from dataclasses import dataclass

import numpy as np


def _normalize(log_weights):
    weights = np.exp(log_weights - np.max(log_weights))
    return weights / weights.sum()


def _entropy(probabilities):
    positive = probabilities[probabilities > 0]
    return float(-np.dot(positive, np.log2(positive)))


@dataclass
class _Probe:
    names: tuple
    samples: np.ndarray
    groups: np.ndarray
    scale: np.ndarray
    weight: np.ndarray
    width: float
    radius: np.ndarray
    channel: np.ndarray

    def distances(self, value):
        return np.sqrt(
            np.sum(self.weight * ((self.samples - value) / self.scale) ** 2, axis=1)
        )

    def likelihood(self, distances):
        """Smooth likelihood per class with equal exemplar weight within a class."""
        values = []
        for group in range(len(self.radius)):
            local = distances[self.groups == group]
            local = local[np.isfinite(local)]
            log_kernel = -0.5 * (local / self.width) ** 2
            largest = np.max(log_kernel)
            values.append(largest + np.log(np.mean(np.exp(log_kernel - largest))))
        values = np.asarray(values)
        # Keep one extreme sample from dominating every later probe.
        return np.maximum(values - values.max(), -8.0)

    def expected_gain(self, prior):
        # The column is the observable nearest-class vote (or out-of-support).
        # Row frequencies come from held-one-example-out calibration predictions.
        joint = self.channel * prior[:, None]
        return _entropy(joint.sum(axis=0)) - sum(
            float(p) * _entropy(row) for p, row in zip(prior, self.channel)
        )


def _vector(features, names):
    if not isinstance(features, dict) or set(features) != set(names):
        raise ValueError("Probe feature names differ from calibration.")
    values = []
    for name in names:
        number = features[name]
        if isinstance(number, (bool, str)) or not isinstance(
            number, (float, int, np.number)
        ):
            raise ValueError(f"Non-numeric feature {name}")
        if not math.isfinite(float(number)) or abs(float(number)) > 1e12:
            raise ValueError(f"Invalid feature {name}")
        values.append(float(number))
    return np.array(values)


def _fit_probe(rows, labels):
    names = tuple(sorted(rows[0]["features"]))
    if not names:
        raise ValueError("A probe needs at least one sensor feature.")
    groups = np.array([labels.index(row["label"]) for row in rows])
    samples = np.stack([_vector(row["features"], names) for row in rows])
    counts = np.bincount(groups, minlength=len(labels))
    if min(counts) < 2:
        raise ValueError(
            "Each probe needs two or more calibration examples per known label."
        )
    # Give each physical feature a comparable scale; downweight noisy features
    # whose calibration variation mostly occurs within each label.
    lo, hi = np.quantile(samples, [0.05, 0.95], axis=0)
    scale = np.maximum(
        hi - lo, np.maximum(np.abs(np.median(samples, axis=0)) * 0.01, 1e-6)
    )
    within = np.average(
        [samples[groups == i].var(axis=0) for i in range(len(labels))],
        axis=0,
        weights=counts,
    )
    total = samples.var(axis=0)
    weights = np.maximum(0.1, 1 - within / np.maximum(total, 1e-16))
    weights[total < 1e-16] = 0.1
    probe = _Probe(
        names,
        samples,
        groups,
        scale,
        weights / weights.sum(),
        1.0,
        np.ones(len(labels)),
        np.zeros((len(labels), len(labels) + 1)),
    )
    pairwise = np.stack([probe.distances(row) for row in samples])
    np.fill_diagonal(pairwise, np.inf)
    nearest_own = np.array([d[groups == g].min() for d, g in zip(pairwise, groups)])
    probe.width = max(0.12, float(np.quantile(nearest_own, 0.7)))
    for i in range(len(labels)):
        probe.radius[i] = max(
            0.2, 1.8 * float(np.quantile(nearest_own[groups == i], 0.9))
        )

    probe.channel.fill(0.2)  # symmetric smoothing of sparse calibration votes
    for i, d in enumerate(pairwise):
        probs = _normalize(probe.likelihood(d))
        winner = int(np.argmax(probs))
        if probs[winner] < 0.50 or d[groups == winner].min() > probe.radius[winner]:
            winner = len(labels)
        probe.channel[groups[i], winner] += 1
    probe.channel /= probe.channel.sum(axis=1, keepdims=True)
    return probe


class Diagnoser:
    def __init__(self, labels, profiles, models):
        self.labels = labels
        self.profiles = profiles
        self.models = models

    @classmethod
    def fit(cls, calibration, probes):
        rows = list(calibration)
        profiles = tuple(probes)
        if len(set(profiles)) != len(profiles) or not profiles or not rows:
            raise ValueError("Provide distinct probes and a nonempty calibration set.")
        labels = tuple(sorted({row["label"] for row in rows}))
        if "unknown" in labels or len(labels) < 2:
            raise ValueError(
                "Fit at least two known labels; reserve 'unknown' for abstention."
            )
        if {r["profile"] for r in rows} != set(profiles):
            raise ValueError("Every requested probe must be calibrated.")
        models = {
            p: _fit_probe([r for r in rows if r["profile"] == p], labels)
            for p in profiles
        }
        return cls(labels, profiles, models)


def diagnose(model, observe, *, method="active", budget=3, seed=0, order=None):
    """Buy one observation per call, with an identical decoder/gate for every method."""
    if (
        method not in ("active", "fixed", "random")
        or type(budget) is not int
        or not 1 <= budget <= len(model.profiles)
    ):
        raise ValueError(
            "Choose active/fixed/random and a budget within the probe library."
        )
    if order is not None and method != "fixed":
        raise ValueError("An explicit order is only used with the fixed baseline.")
    remaining = list(model.profiles if order is None else order)
    if (
        len(remaining) < budget
        or len(set(remaining)) != len(remaining)
        or not set(remaining) <= set(model.profiles)
    ):
        raise ValueError("Invalid fixed probe order.")
    if method == "random":
        random.Random(seed).shuffle(remaining)
    log_weights = np.zeros(len(model.labels))
    prior = _normalize(log_weights)
    steps = []
    supports = []
    for _ in range(budget):
        if method == "active":
            profile = max(remaining, key=lambda p: model.models[p].expected_gain(prior))
        else:
            profile = remaining[0]
        remaining.remove(profile)
        probe = model.models[profile]
        gain = probe.expected_gain(prior)
        value = _vector(observe(profile), probe.names)
        distances = probe.distances(value)
        log_weights += probe.likelihood(distances)
        prior = _normalize(log_weights)
        first, second = np.argsort(-prior, kind="stable")[:2]
        nearest = [
            int(np.where(probe.groups == i, distances, np.inf).argmin())
            for i in range(len(model.labels))
        ]
        supports.append(distances[nearest] <= probe.radius)
        supported = all(flags[first] for flags in supports)
        margin = float(prior[first] - prior[second])
        # These are observed feature contrasts against two example signatures,
        # not proof that a sensor or actuator is the root cause on hardware.
        a, b = probe.samples[nearest[first]], probe.samples[nearest[second]]
        contrast = probe.weight * (np.abs(value - b) - np.abs(value - a)) / probe.scale
        evidence = [
            {
                "feature": probe.names[i],
                "value": float(value[i]),
                "nearest_calibration": float(a[i]),
                "alternative_calibration": float(b[i]),
                "alternative_label": model.labels[second],
            }
            for i in np.argsort(-contrast, kind="stable")[:3]
            if contrast[i] > 0
        ]
        steps.append(
            {
                "profile": profile,
                "top_label": model.labels[first],
                "scores": dict(zip(model.labels, map(float, prior))),
                "margin": margin,
                "support": bool(supported),
                "expected_gain_bits": max(0.0, float(gain)),
                "evidence": evidence,
            }
        )
        if len(steps) >= 2 and supported and prior[first] >= 0.75 and margin >= 0.4:
            return {
                "diagnosis": model.labels[first],
                "reason": "supported_signature",
                "probes_used": len(steps),
                "steps": steps,
            }
    return {
        "diagnosis": "unknown",
        "reason": "insufficient_support" if not supported else "ambiguous_or_budget",
        "probes_used": len(steps),
        "steps": steps,
    }
