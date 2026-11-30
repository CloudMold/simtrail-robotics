import math

import pytest

from simtrail.world import Rover, make_world


@pytest.mark.parametrize("seed", [True, -1, 10000, 1.5])
def test_seed_contract(seed):
    with pytest.raises(ValueError):
        make_world(seed)


def test_layout_is_repeatable_and_has_a_clear_crossing():
    assert make_world(7) == make_world(7)
    assert make_world(0)["obstacles"] != make_world(7)["obstacles"]
    for seed in range(10000):
        south, north = make_world(seed)["obstacles"]
        passage = (north["y"] - north["h"] / 2) - (south["y"] + south["h"] / 2)
        assert passage >= 1.14


@pytest.mark.parametrize("profile", ["compact", "wide"])
def test_commands_drive_wheels_and_walls_stop_motion(profile):
    world = make_world(7)
    rover = Rover(world, profile)
    for _ in range(35):
        rover.step(.35, 0)
    x, y, yaw = rover.pose()
    assert .17 < x - world["start"][0] < .30
    assert abs(y - world["start"][1]) < .02
    assert abs(yaw) < .05
    assert rover.collision_count == 0
    for _ in range(250):
        rover.step(.35, 0)
    assert rover.collision_count >= 1
    blocker = world["obstacles"][0]
    assert rover.pose()[0] < blocker["x"] - blocker["w"] / 2
    assert not rover.fallen
    assert math.isclose(rover.data.time, 285 * rover.dt)


def test_spin_and_invalid_input():
    rover = Rover(make_world(11))
    for _ in range(100):
        rover.step(0, 1.0)
    x, y, yaw = rover.pose()
    assert 1.3 < yaw < 2.3
    assert math.dist((x, y), make_world(11)["start"]) < .05
    assert rover.collision_count == 0
    with pytest.raises(ValueError):
        rover.step(float("nan"), 0)
