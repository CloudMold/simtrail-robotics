"""Goal-conditioned tabular Q-learning in a discrete proxy of the current world."""

import numpy as np

from .navigation import DIRECTIONS, NavigationGrid, Point

ACTORS = 64
STEPS = 2400
HORIZON = 60
ALPHA = 0.75
GAMMA = 0.97


class LearnedPlanner(NavigationGrid):
    """Train from transitions, then execute the greedy policy in closed loop.

    Training never queries a shortest path. Independent explorers see discrete
    states, actions, rewards and next states. A separate Q table is kept per
    target; a greedy cycle or an unreachable target fails the trial explicitly.
    """

    def __init__(self, world: dict, clearance: float, seed: int):
        super().__init__(world, clearance)
        self.keys = list(self.nodes)
        self.index = {key: i for i, key in enumerate(self.keys)}
        self.targets = {tuple(p): name for name, p in world["landmarks"].items()}
        self.seed = seed
        self.policies = {}
        self.reports = []
        self.failure_detail = None
        # transition[s, a] is the simulator's result. Obstacle and boundary
        # contact leave an agent in the same cell and produce a collision cost.
        self.transition = np.repeat(np.arange(len(self.keys))[:, None], len(DIRECTIONS), axis=1)
        for state, key in enumerate(self.keys):
            for adjacent, _ in self.edges[key]:
                motion = (adjacent[0] - key[0], adjacent[1] - key[1])
                self.transition[state, DIRECTIONS.index(motion)] = self.index[adjacent]

    def _walk(self, first: int, last: int, greedy: np.ndarray) -> list[int]:
        path = [first]
        visited = {first}
        while path[-1] != last:
            state = path[-1]
            nxt = int(self.transition[state, greedy[state]])
            if nxt in visited:
                return []
            visited.add(nxt)
            path.append(nxt)
        return path

    def _train(self, last: int, target: str):
        count = len(self.keys)
        # A target's training seed does not depend on the mission's goal order.
        seed = (self.seed + 1) * 10007 + last
        rng = np.random.default_rng(seed)
        starts = np.delete(np.arange(count), last)
        probes = np.random.default_rng(seed + 1).choice(starts, min(32, len(starts)), replace=False)
        q = np.zeros(self.transition.shape)
        def probe(greedy):
            return sum(bool(self._walk(int(s), last, greedy)) for s in probes)
        before = probe(q.argmax(axis=1))
        states = rng.choice(starts, ACTORS)
        age = np.zeros(ACTORS, dtype=int)
        finished = updates = 0
        for tick in range(STEPS):
            epsilon = 0.95 - 0.75 * tick / (STEPS - 1)
            actions = np.where(rng.random(ACTORS) < epsilon, rng.integers(8, size=ACTORS),
                               q[states].argmax(axis=1))
            nxt = self.transition[states, actions]
            goal = nxt == last
            # Sparse success reward, per-decision cost and blocked-move penalty.
            reward = np.where(goal, 1.0, np.where(nxt == states, -0.15, -0.016))
            target_values = reward + GAMMA * np.where(goal, 0.0, q[nxt].max(axis=1))
            # Identical (s,a) experiences within this synchronous batch have
            # identical targets. Apply one update per distinct pair.
            unique, first = np.unique(states * len(DIRECTIONS) + actions, return_index=True)
            old = q.flat[unique]
            q.flat[unique] = old + ALPHA * (target_values[first] - old)
            updates += len(unique)
            age += 1
            reset = goal | (age >= HORIZON)
            finished += int(reset.sum())
            states = np.where(reset, rng.choice(starts, ACTORS), nxt)
            age[reset] = 0
        greedy = q.argmax(axis=1)
        self.reports.append({
            "target": target, "training_seed": seed, "states": count, "updates": updates,
            "sampled_steps": STEPS * ACTORS, "finished_episodes": finished,
            "probe_starts": len(probes), "before_successes": before,
            "after_successes": probe(greedy),
        })
        return greedy

    def route(self, start: Point, goal: Point) -> list[Point]:
        self.failure_detail = None
        first, last = self.nearest(start), self.nearest(goal)
        if first is None or last is None:
            self.failure_detail = "pose_or_target_outside_proxy_clearance"
            return []
        target = self.index[last]
        if target not in self.policies:
            self.policies[target] = self._train(target, self.targets[goal])
        path = self._walk(self.index[first], target, self.policies[target])
        if not path:
            self.failure_detail = "greedy_policy_cycle"
            return []
        points = [start, *(self.nodes[self.keys[s]] for s in path), goal]
        return self.shorten(points)
