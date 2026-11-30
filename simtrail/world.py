"""Seeded, meter-scale indoor navigation worlds. Coordinates are x/right, y/up."""

import random

from .rover import Rover

__all__ = ["make_world", "Rover"]


def make_world(seed: int) -> dict:
    """Build a repeatable course. Rectangle x/y denote center, w/h full size."""
    if type(seed) is not int or not 0 <= seed <= 9999:
        raise ValueError("seed must be an integer from 0 to 9999")
    rng = random.Random(seed)

    def sample(low: float, high: float) -> float:
        return round(rng.uniform(low, high), 3)

    # The first wall blocks a direct drive from home to blue. Routes around the
    # ends stay open. The second wall separates blue and amber.
    return {
        "bounds": [-2.2, -2.2, 2.2, 2.2],
        "start": [-1.51, -1.35],
        "landmarks": {
            "blue": [1.52, -1.32],
            "amber": [1.45, 1.62],
            "home": [-1.51, -1.35],
        },
        "obstacles": [
            {"x": sample(-0.63, -0.25), "y": sample(-1.20, -1.13),
             "w": sample(0.40, 0.62), "h": sample(0.95, 1.18)},
            {"x": sample(0.75, 0.93), "y": sample(0.78, 0.86),
             "w": sample(1.18, 1.57), "h": sample(0.25, 0.34)},
        ],
    }
