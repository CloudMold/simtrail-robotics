"""Plan in the world frame, measured in metres. Execute against measured poses."""

from __future__ import annotations

import heapq
import math

Point = tuple[float, float]
Box = tuple[float, float, float, float]


def _crosses_box(start: Point, end: Point, box: Box) -> bool:
    """Slab intersection, including tangency and segments with coincident ends."""
    enter, leave = 0.0, 1.0
    for origin, target, lo, hi in zip(start, end, box[:2], box[2:]):
        delta = target - origin
        if abs(delta) < 1e-12:
            if origin < lo or origin > hi:
                return False
            continue
        first, last = sorted(((lo - origin) / delta, (hi - origin) / delta))
        enter, leave = max(enter, first), min(leave, last)
        if enter > leave:
            return False
    return True


DIRECTIONS = ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1))


class NavigationGrid:
    """Discrete traversable cells, footprint clearance and obstacle visibility."""

    def __init__(self, world: dict, clearance: float, spacing: float = 0.14):
        xmin, ymin, xmax, ymax = world["bounds"]
        self.bounds = (xmin + clearance, ymin + clearance, xmax - clearance, ymax - clearance)
        self.boxes = [
            (b["x"] - b["w"] / 2 - clearance, b["y"] - b["h"] / 2 - clearance,
             b["x"] + b["w"] / 2 + clearance, b["y"] + b["h"] / 2 + clearance)
            for b in world["obstacles"]
        ]
        x0, y0, x1, y1 = self.bounds
        # Keep the outermost graph nodes off the clearance boundary. A real
        # turning robot follows a rounded corner rather than a perfect polyline.
        x0, y0, x1, y1 = x0 + 0.06, y0 + 0.06, x1 - 0.06, y1 - 0.06
        nx = max(1, math.ceil((x1 - x0) / spacing))
        ny = max(1, math.ceil((y1 - y0) / spacing))
        self.nodes: dict[tuple[int, int], Point] = {}
        for ix in range(nx + 1):
            for iy in range(ny + 1):
                p = (x0 + (x1 - x0) * ix / nx, y0 + (y1 - y0) * iy / ny)
                if self.visible(p, p):
                    self.nodes[ix, iy] = p
        self.edges = {}
        for key, a in self.nodes.items():
            edges = []
            for dx, dy in DIRECTIONS:
                other = (key[0] + dx, key[1] + dy)
                b = self.nodes.get(other)
                if b is not None and self.visible(a, b):
                    edges.append((other, math.dist(a, b)))
            self.edges[key] = edges

    def visible(self, start: Point, end: Point) -> bool:
        x0, y0, x1, y1 = self.bounds
        return (all(x0 - 1e-9 <= x <= x1 + 1e-9 and y0 - 1e-9 <= y <= y1 + 1e-9
                    for x, y in (start, end))
                and not any(_crosses_box(start, end, box) for box in self.boxes))

    def nearest(self, p: Point):
        return min((k for k, q in self.nodes.items() if self.visible(p, q)),
                   key=lambda k: math.dist(p, self.nodes[k]), default=None)

    def shorten(self, path: list[Point]) -> list[Point]:
        """Choose visible waypoints only along an already obtained route."""
        waypoints = []
        at = 0
        while at < len(path) - 1:
            nxt = len(path) - 1
            while nxt > at + 1 and not self.visible(path[at], path[nxt]):
                nxt -= 1
            waypoints.append(path[nxt])
            at = nxt
        return waypoints


class GridPlanner(NavigationGrid):
    """Find a route by eight-connected A* search."""

    def route(self, start: Point, goal: Point) -> list[Point]:
        """Return safe waypoints excluding start and including the exact goal."""
        if self.visible(start, goal):
            return [goal]
        first, last = self.nearest(start), self.nearest(goal)
        if first is None or last is None:
            return []
        queue = [(math.dist(start, goal), 0.0, first)]
        costs = {first: 0.0}
        parent = {}
        while queue:
            _, cost, key = heapq.heappop(queue)
            if cost != costs[key]:
                continue
            if key == last:
                break
            for neighbor, distance in self.edges[key]:
                new = cost + distance
                if new + 1e-12 < costs.get(neighbor, math.inf):
                    costs[neighbor] = new
                    parent[neighbor] = key
                    heuristic = math.dist(self.nodes[neighbor], self.nodes[last])
                    heapq.heappush(queue, (new + heuristic, new, neighbor))
        else:
            return []
        path = [goal, self.nodes[last]]
        while last != first:
            last = parent[last]
            path.append(self.nodes[last])
        path.append(start)
        path.reverse()
        return self.shorten(path)


def steering(pose: tuple[float, float, float], target: Point) -> tuple[float, float]:
    """Bounded velocity commands; a large bearing error calls for turning first."""
    x, y, yaw = pose
    dx, dy = target[0] - x, target[1] - y
    error = math.atan2(dy, dx) - yaw
    error = math.atan2(math.sin(error), math.cos(error))
    speed = min(0.52, 1.65 * math.hypot(dx, dy))
    speed *= max(0.0, 1.0 - abs(error) / 0.75) ** 2
    return speed, max(-1.45, min(1.45, error * 3.0))


class ClearanceReentry:
    """Rejoin the learned grid after a small measured tracking overshoot.

    Distances are signed against the conservative planning envelope. At most
    2.5 cm of the 7 cm tracking reserve may be used, leaving the physical
    footprint plus 4.5 cm in the conservative box model throughout reentry.
    """

    MAX_OVERSHOOT = 0.025
    REJOIN_MARGIN = 0.05
    MAX_DISTANCE = 0.32
    MAX_SECONDS = 4.0
    MAX_SPEED = 0.18
    MAX_ATTEMPTS = 3

    def __init__(self, grid: NavigationGrid):
        self.grid = grid
        self.waypoint: Point | None = None
        self.events: list[dict] = []

    def margin(self, p: Point) -> float:
        x, y = p
        x0, y0, x1, y1 = self.grid.bounds
        outer = min(x-x0, x1-x, y-y0, y1-y)
        return min([outer] + [max(a-x, x-c, b-y, y-d) for a, b, c, d in self.grid.boxes])

    def path_clear(self, start: Point, end: Point) -> bool:
        # Bound how much of the planning reserve even a straight recovery
        # segment may use. Both points must clear the enclosing walls.
        inset = self.MAX_OVERSHOOT
        return (min(self.margin(start), self.margin(end)) >= -inset
                and not any(_crosses_box(start, end, (a+inset, b+inset, c-inset, d-inset))
                            for a, b, c, d in self.grid.boxes))

    def start(self, pose: tuple[float, float, float], t: float, goal: str) -> bool:
        xy = pose[:2]
        margin = self.margin(xy)
        if not -self.MAX_OVERSHOOT <= margin < 0 or len(self.events) >= self.MAX_ATTEMPTS:
            return False
        candidates = []
        for node in self.grid.nodes.values():
            distance = math.dist(xy, node)
            if (distance > self.MAX_DISTANCE or self.margin(node) < self.REJOIN_MARGIN
                    or not self.path_clear(xy, node)):
                continue
            angle = math.atan2(node[1]-xy[1], node[0]-xy[0]) - pose[2]
            # Prefer a nearby node that requires less rotation in tight space.
            turn = abs(math.atan2(math.sin(angle), math.cos(angle)))
            candidates.append((distance / self.MAX_SPEED + turn / 1.45, node))
        if not candidates:
            return False
        self.waypoint = min(candidates)[1]
        self.events.append({"t": round(t, 3), "target": goal, "pose_xy": list(xy),
                            "waypoint": list(self.waypoint), "margin_m": round(margin, 5),
                            "outcome": "interrupted"})
        return True

    def finish(self, outcome: str, t: float) -> None:
        if self.waypoint is not None:
            self.events[-1].update(outcome=outcome, end_t=round(t, 3))
            self.waypoint = None

    def update(self, xy: Point, t: float) -> str:
        """Return follow, replan or stop for an active reentry."""
        if self.margin(xy) >= self.REJOIN_MARGIN:
            result, action = "rejoined", "replan"
        elif not self.path_clear(xy, self.waypoint):
            result, action = "clearance_lost", "stop"
        elif t - self.events[-1]["t"] >= self.MAX_SECONDS:
            result, action = "timed_out", "stop"
        else:
            return "follow"
        self.finish(result, t)
        return action
