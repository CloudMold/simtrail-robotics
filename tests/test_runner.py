import math
import unittest

from simtrail.navigation import GridPlanner
from simtrail.runner import run_episode
from simtrail.world import make_world


class EpisodeTests(unittest.TestCase):
    def test_same_course_changes_outcome_with_planner(self):
        request = {"seed": 7, "robot": "rover", "goals": ["blue", "amber", "home"]}
        direct = run_episode(**request, planner="direct")
        planned = run_episode(**request, planner="astar")
        self.assertEqual(direct["world"], planned["world"])
        self.assertEqual(direct["metrics"]["reason"], "collision")
        self.assertEqual(direct["metrics"]["collisions"], 1)
        self.assertEqual(direct["frames"][-1]["collisions"], 1)
        self.assertEqual(planned["metrics"]["reached"], request["goals"])
        self.assertNotIn("joint_names", planned)
        self.assertNotIn("joints_rad", planned["frames"][0])
        self.assertTrue(planned["metrics"]["success"])
        self.assertEqual(planned["metrics"]["collisions"], 0)
        self.assertGreater(planned["metrics"]["distance_m"], 7.0)
        self.assertEqual(planned["frames"][-1]["t"], planned["metrics"]["sim_seconds"])
        timestamps = [f["t"] for f in planned["frames"]]
        self.assertEqual(timestamps, sorted(set(timestamps)))
        last = planned["frames"][-1]
        self.assertLess(math.dist((last["x"], last["y"]), planned["world"]["landmarks"]["home"]), 0.1601)

    def test_wide_rover_reproduces_recorded_episode(self):
        request = {"seed": 42, "robot": "rover-wide", "goals": ["blue", "amber"]}
        first = run_episode(**request)
        self.assertEqual(first["metrics"]["reached"], request["goals"])
        self.assertEqual(run_episode(**request), first)

    def test_starting_at_goal_consumes_zero_time(self):
        replay = run_episode(seed=0, robot="rover", goals=["home", "home"])
        self.assertEqual(replay["metrics"]["reached"], ["home", "home"])
        self.assertEqual(replay["metrics"]["sim_seconds"], 0)
        self.assertEqual(len(replay["frames"]), 1)

    def test_reject_out_of_bounds_requests(self):
        for override in ({"seed": True}, {"seed": -1}, {"goals": []}, {"goals": "blue"},
                         {"goals": ["unknown"]}, {"goals": ["home"] * 7},
                         {"planner": "random"}, {"robot": "unknown"}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                run_episode(**({"seed": 7, "robot": "rover", "goals": ["blue"]} | override))

    def test_grid_does_not_clip_obstacle_corners(self):
        world = make_world(7)
        grid = GridPlanner(world, clearance=0.22)
        start, goal = tuple(world["start"]), tuple(world["landmarks"]["blue"])
        self.assertFalse(grid.visible(start, goal))
        route = grid.route(start, goal)
        self.assertEqual(route[-1], goal)
        self.assertTrue(all(grid.visible(a, b) for a, b in zip([start] + route, route)))
        barrier = world["obstacles"][0]
        self.assertEqual(grid.route(start, (barrier["x"], barrier["y"])), [])
