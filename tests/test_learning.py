import unittest
from unittest.mock import patch

import numpy as np

from simtrail.learning import ACTORS, STEPS, LearnedPlanner
from simtrail.navigation import GridPlanner
from simtrail.runner import run_episode
from simtrail.world import make_world


class LearningTests(unittest.TestCase):
    def test_training_improves_greedy_policy_without_search(self):
        with patch.object(GridPlanner, "route", side_effect=AssertionError("unexpected A* fallback")):
            result = run_episode(seed=7, robot="rover", goals=["blue", "amber", "home"], planner="qlearn")
        self.assertEqual(result["metrics"]["reached"], ["blue", "amber", "home"])
        self.assertEqual(result["metrics"]["collisions"], 0)
        self.assertEqual(result["learning"]["environment"], "discrete-proxy")
        reports = result["learning"]["targets"]
        self.assertEqual([report["target"] for report in reports], ["blue", "amber", "home"])
        for report in reports:
            self.assertEqual(report["sampled_steps"], ACTORS * STEPS)
            self.assertGreater(report["updates"], 0)
            self.assertLessEqual(report["updates"], report["sampled_steps"])
            self.assertGreater(report["after_successes"], report["before_successes"])

    def test_untrained_greedy_cycle_fails_instead_of_falling_back(self):
        world = make_world(7)
        planner = LearnedPlanner(world, clearance=0.22, seed=7)
        goal = tuple(world["landmarks"]["blue"])
        start = tuple(world["start"])
        with patch.object(planner, "_train", return_value=np.zeros(len(planner.keys), dtype=int)):
            self.assertEqual(planner.route(start, goal), [])
            self.assertEqual(planner.failure_detail, "greedy_policy_cycle")

    def test_per_goal_learning_is_deterministic_and_cached(self):
        world = make_world(7)
        blue = tuple(world["landmarks"]["blue"])
        start = tuple(world["start"])
        first = LearnedPlanner(world, clearance=0.22, seed=7)
        second = LearnedPlanner(world, clearance=0.22, seed=7)
        route = first.route(start, blue)
        self.assertTrue(route)
        self.assertEqual(second.route(start, blue), route)
        self.assertEqual(first.reports, second.reports)
        first.route(start, blue)
        self.assertEqual(len(first.reports), 1)
