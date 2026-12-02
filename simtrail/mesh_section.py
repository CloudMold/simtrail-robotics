"""Exact intersections and closest boundaries of two STLs on one common Z plane."""

import hashlib
import heapq
import math
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from functools import cmp_to_key
from itertools import count
from pathlib import Path

import numpy as np

from .quality_evidence import _pinned_attachment
from .quality_mesh import COUNT, TRIANGLE
from .quality_readers import _sha

REPORT = "simtrail.mesh-section/1"
MAX_FACES = 1_000_000
MAX_CUT_FACES = 40_000
MAX_TESTS = 500_000
MAX_NODES = 300_000
MAX_CONTACTS = 40_000


class Budget(Exception):
    pass


def _z(value):
    s = str(value)
    if not re.fullmatch(
        r"[+-]?(?:\d{1,50}(?:\.\d{0,40})?|\.\d{1,40})(?:[eE][+-]?\d{1,2})?", s, re.ASCII
    ):
        raise ValueError(
            "Use a finite decimal Z coordinate (at most 40 fractional places)."
        )
    return Fraction(Decimal(s))


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _along(a, v, t):
    return (a[0] + t * v[0], a[1] + t * v[1])


def _box(a, b):
    return (min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]))


def _lower(a, b):
    dx = max(0, a[0] - b[1], b[0] - a[1])
    dy = max(0, a[2] - b[3], b[2] - a[3])
    return dx * dx + dy * dy


@dataclass(slots=True)
class Cut:
    a: tuple
    b: tuple
    face: int
    box: tuple


@dataclass(slots=True)
class Node:
    box: tuple
    size: int
    leaves: list | None
    children: tuple


def _tree(cuts):
    box = (
        min(s.box[0] for s in cuts),
        max(s.box[1] for s in cuts),
        min(s.box[2] for s in cuts),
        max(s.box[3] for s in cuts),
    )
    if len(cuts) <= 8:
        return Node(box, len(cuts), cuts, ())
    axis = 0 if box[1] - box[0] >= box[3] - box[2] else 2
    # Approximation only orders the tree. All rejection distances and predicates below are exact.
    cuts.sort(key=lambda s: float(s.box[axis] + s.box[axis + 1]))
    m = len(cuts) // 2
    return Node(box, len(cuts), None, (_tree(cuts[:m]), _tree(cuts[m:])))


def _intersection_face(points, z):
    dz = [p[2] - z for p in points]
    u = [points[1][i] - points[0][i] for i in range(3)]
    v = [points[2][i] - points[0][i] for i in range(3)]
    degenerate = all(u[i] * v[j] == u[j] * v[i] for i, j in ((0, 1), (0, 2), (1, 2)))
    if not any(dz) and not degenerate:
        return "coplanar", None
    xy = {p[:2] for p, d in zip(points, dz) if not d}
    for i, j in ((0, 1), (1, 2), (2, 0)):
        if (dz[i] < 0 < dz[j]) or (dz[j] < 0 < dz[i]):
            xy.add(
                _along(points[i], _sub(points[j], points[i]), -dz[i] / (dz[j] - dz[i]))
            )
    if not xy:
        return "empty", None
    return ("degenerate" if degenerate else "cut"), (min(xy), max(xy))


def _covered(piece, tree, budget):
    ranges = []
    a, b = piece.a, piece.b
    stack = [tree] if tree else []
    axis = 0 if a[0] != b[0] else 1
    while stack:
        node = stack.pop()
        budget[0] -= 1
        if budget[0] < 0:
            raise Budget()
        if _lower(piece.box, node.box) > 0:
            continue
        if node.leaves is None:
            stack.extend(node.children)
            continue
        for s in node.leaves:
            budget[0] -= 1
            if budget[0] < 0:
                raise Budget()
            if _lower(piece.box, s.box) > 0:
                continue
            if a == b:
                if not _cross(_sub(s.b, s.a), _sub(a, s.a)):
                    return True
            elif not _cross(_sub(b, a), _sub(s.a, a)) and not _cross(
                _sub(b, a), _sub(s.b, a)
            ):
                ranges.append((min(s.a[axis], s.b[axis]), max(s.a[axis], s.b[axis])))
    if a == b:
        return False
    till = a[axis]
    for lo, hi in sorted(ranges):
        if lo > till:
            break
        till = max(till, hi)
        if till >= b[axis]:
            return True
    return False


def _section(path, sha, z):
    path = Path(path).resolve(strict=True)
    with _pinned_attachment(path.parent, path.name) as (stream, size):
        if not 84 + TRIANGLE.size <= size <= 84 + MAX_FACES * TRIANGLE.size:
            raise ValueError("Expected a nonempty binary STL within the face limit.")
        raw = stream.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("STL bytes differ from the independently selected SHA-256.")
    n = COUNT.unpack_from(raw, 80)[0]
    if 84 + n * TRIANGLE.size != size:
        raise ValueError("Binary STL face count does not match its byte length.")
    xyz = np.ndarray((n, 3, 3), dtype="<f4", buffer=raw, offset=96, strides=(50, 12, 4))
    if not np.isfinite(xyz).all():
        raise ValueError("Nonfinite STL vertex.")
    # Every binary32 is exactly representable as binary64. Rounding the requested
    # plane to binary64 can admit spurious candidates; the rational pass removes them.
    heights = xyz[:, :, 2].astype(np.float64)
    hits = np.flatnonzero(
        (heights.min(axis=1) <= float(z)) & (heights.max(axis=1) >= float(z))
    )
    summary = {
        "name": path.name,
        "sha256": sha,
        "triangle_count": n,
        "counts_complete": True,
        "candidate_face_count": len(hits),
        "segment_count": 0,
        "point_count": 0,
        "coplanar_face_count": 0,
        "coplanar_face_examples": [],
        "intersecting_degenerate_count": 0,
        "uncovered_degenerate_count": 0,
        "uncovered_degenerate_examples": [],
    }
    if len(hits) > MAX_CUT_FACES:
        summary.update(reason="section_face_limit", counts_complete=False)
        for field in (
            "segment_count",
            "point_count",
            "coplanar_face_count",
            "intersecting_degenerate_count",
            "uncovered_degenerate_count",
        ):
            summary[field] = None
        return summary, None
    cuts = {}
    degenerates = []
    for index in hits:
        i = int(index)
        points = [tuple(Fraction(float(x)) for x in p) for p in xyz[i]]
        kind, pair = _intersection_face(points, z)
        if kind == "coplanar":
            summary["coplanar_face_count"] += 1
            if len(summary["coplanar_face_examples"]) < 16:
                summary["coplanar_face_examples"].append(i)
        elif pair is not None:
            primitive = Cut(*pair, i, _box(*pair))
            if kind == "degenerate":
                degenerates.append(primitive)
            else:
                cuts.setdefault(pair, primitive)
    summary["intersecting_degenerate_count"] = len(degenerates)
    segments = [s for s in cuts.values() if s.a != s.b]
    summary["segment_count"] = len(segments)
    endpoints = {p for segment in segments for p in (segment.a, segment.b)}
    tree = _tree(segments) if segments else None
    try:
        budget = [MAX_TESTS]
        isolated = [
            s
            for s in cuts.values()
            if s.a == s.b and s.a not in endpoints and not _covered(s, tree, budget)
        ]
        summary["point_count"] = len(isolated)
        if isolated:
            tree = _tree(segments + isolated)
        for piece in degenerates:
            if not _covered(piece, tree, budget):
                summary["uncovered_degenerate_count"] += 1
                if len(summary["uncovered_degenerate_examples"]) < 16:
                    summary["uncovered_degenerate_examples"].append(piece.face)
    except Budget:
        summary.update(
            reason="redundancy_check_limit",
            counts_complete=False,
            uncovered_degenerate_count=None,
        )
        return summary, tree
    summary["reason"] = (
        "coplanar_surface_on_plane"
        if summary["coplanar_face_count"]
        else "uncovered_degenerate_geometry"
        if summary["uncovered_degenerate_count"]
        else "no_intersection"
        if not tree
        else "exact_section"
    )
    return summary, tree


def _project(p, a, b):
    v = _sub(b, a)
    denominator = _dot(v, v)
    if not denominator:
        return a
    t = _dot(_sub(p, a), v)
    if t <= 0:
        return a
    if t >= denominator:
        return b
    return _along(a, v, t / denominator)


def _pair(left, right):
    a, b, c, d = left.a, left.b, right.a, right.b
    r, s = _sub(b, a), _sub(d, c)
    offset = _sub(c, a)
    den = _cross(r, s)
    if den:
        t, u = _cross(offset, s) / den, _cross(offset, r) / den
        if 0 <= t <= 1 and 0 <= u <= 1:
            p = _along(a, r, t)
            return 0, p, p, "CROSSING" if 0 < t < 1 and 0 < u < 1 else "TOUCHING", ()
    elif a != b and c != d and not _cross(r, offset):
        lo, hi = (
            max(a, c),
            min(b, d),
        )  # endpoints of each primitive are lexicographically sorted
        if lo <= hi:
            return (
                0,
                lo,
                lo,
                "OVERLAPPING" if lo < hi else "TOUCHING",
                (hi,) if lo < hi else (),
            )
    pairs = (
        (a, _project(a, c, d)),
        (b, _project(b, c, d)),
        (_project(c, a, b), c),
        (_project(d, a, b), d),
    )
    closest = min((_dot(_sub(p, q), _sub(p, q)), p, q) for p, q in pairs)
    return (*closest, "SEPARATED" if closest[0] else "TOUCHING", ())


def _ray(vector):
    x, y = vector
    if not x and not y:
        return None
    i, j = x.numerator * y.denominator, y.numerator * x.denominator
    g = math.gcd(i, j)
    return (i // g, j // g)


def _angular(a, b):
    h = lambda v: 0 if v[1] > 0 or v[1] == 0 and v[0] >= 0 else 1
    if h(a) != h(b):
        return h(a) - h(b)
    cross = _cross(a, b)
    return (cross < 0) - (cross > 0)


def _nearest(left_root, right_root):
    serial = count()
    queue = [(0, next(serial), left_root, right_root)]
    best = None
    fans = {}
    checked = nodes = 0
    priority = {"SEPARATED": 0, "TOUCHING": 1, "OVERLAPPING": 2, "CROSSING": 3}
    while queue:
        lower, _, ln, rn = heapq.heappop(queue)
        if best and lower > best[0]:
            break
        nodes += 1
        if nodes > MAX_NODES:
            raise Budget()
        if ln.leaves is None or rn.leaves is None:
            pairs = (
                ((n, rn) for n in ln.children)
                if rn.leaves is not None or ln.leaves is None and ln.size >= rn.size
                else ((ln, n) for n in rn.children)
            )
            for x, y in pairs:
                lb = _lower(x.box, y.box)
                if best is None or lb <= best[0]:
                    if len(queue) >= MAX_NODES:
                        raise Budget()
                    heapq.heappush(queue, (lb, next(serial), x, y))
            continue
        for ls in ln.leaves:
            for rs in rn.leaves:
                if best and _lower(ls.box, rs.box) > best[0]:
                    continue
                checked += 1
                if checked > MAX_TESTS:
                    raise Budget()
                d, p, q, rel, extra = _pair(ls, rs)
                basis = {
                    "CROSSING": "proper_segment_crossing",
                    "OVERLAPPING": "collinear_segment_overlap",
                    "TOUCHING": "point_contact",
                    "SEPARATED": "closest_segment_points",
                }[rel]
                witness = (d, p, q, rel, [ls.face], [rs.face], basis, extra)
                if (
                    best is None
                    or d < best[0]
                    or d == best[0]
                    and priority[rel] > priority[best[3]]
                ):
                    best = witness
                if rel == "CROSSING":
                    return best, checked
                if d == 0:
                    for contact in (p, *extra):
                        dirs = fans.setdefault(contact, ({}, {}))
                        if len(fans) > MAX_CONTACTS:
                            raise Budget()
                        for cut, rays in zip((ls, rs), dirs):
                            for endpoint in (cut.a, cut.b):
                                ray = _ray(_sub(endpoint, contact))
                                if ray:
                                    rays.setdefault(ray, cut.face)
    # A real crossing can coincide with subdivision vertices on both contours.
    # Four alternating directions establish that crossing without extending a segment.
    for point, (lr, rr) in fans.items():
        directions = sorted(lr.keys() | rr.keys(), key=cmp_to_key(_angular))
        # At a branch, a ray shared by both sections may supply one side of
        # the crossing. Each of the four witness directions must be distinct.
        for order in ((lr, rr, lr, rr), (rr, lr, rr, lr)):
            faces = [[], []]
            step = 0
            for ray in directions:
                rays = order[step]
                if ray not in rays:
                    continue
                faces[0 if rays is lr else 1].append(rays[ray])
                step += 1
                if step == 4:
                    return (
                        0,
                        point,
                        point,
                        "CROSSING",
                        sorted(set(faces[0])),
                        sorted(set(faces[1])),
                        "alternating_incident_segments",
                        (),
                    ), checked
    return best, checked


def _point(p, z, faces):
    coords = (*p, z)
    return {
        "point": list(map(float, coords)),
        "point_exact": list(map(str, coords)),
        "face_index": faces[0],
        "support_face_indices": faces,
    }


def _drawing(tree):
    segments, points = [], []
    todo = [tree] if tree else []
    while todo:
        node = todo.pop()
        if node.leaves is None:
            todo.extend(node.children)
            continue
        for s in node.leaves:
            if s.a == s.b:
                points.append({"point": list(map(float, s.a)), "face_index": s.face})
            else:
                segments.append(
                    {
                        "a": list(map(float, s.a)),
                        "b": list(map(float, s.b)),
                        "face_index": s.face,
                    }
                )
    return {
        "segments": sorted(segments, key=lambda s: s["face_index"]),
        "points": sorted(points, key=lambda s: s["face_index"]),
    }


def compare(
    left,
    right,
    *,
    left_sha256,
    right_sha256,
    z,
    unit="model_units",
    include_segments=False,
):
    """Compare surface-plane intersection sets in as-exported, assumed common coordinates."""
    if (
        not _sha(left_sha256)
        or not _sha(right_sha256)
        or unit not in ("mm", "in", "model_units")
    ):
        raise ValueError("Supply both pinned STL digests and a common declared unit.")
    if type(include_segments) is not bool:
        raise ValueError("Choose whether to include drawing coordinates.")
    height = _z(z)
    l, ltree = _section(left, left_sha256, height)
    r, rtree = _section(right, right_sha256, height)
    out = {
        "schema": REPORT,
        "status": "INCONCLUSIVE",
        "relation": None,
        "z": float(height),
        "z_exact": str(height),
        "unit": unit,
        "frame": "as_exported_assumed_common",
        "scope": "section_boundary_distance_only",
        "left": l,
        "right": r,
        "distance": None,
        "distance_squared_exact": None,
        "closest": None,
    }
    if include_segments:
        out["sections"] = {"left": _drawing(ltree), "right": _drawing(rtree)}
    if l["reason"] != "exact_section" or r["reason"] != "exact_section":
        out["reason"] = "section_unavailable"
        return out
    try:
        witness, checked = _nearest(ltree, rtree)
    except Budget:
        out["reason"] = "comparison_budget_exceeded"
        return out
    d, p, q, rel, li, ri, basis, extra = witness
    with localcontext() as ctx:
        ctx.prec = 34
        decimal = (Decimal(d.numerator) / Decimal(d.denominator)).sqrt()
    return {
        **out,
        "status": "MEASURED",
        "reason": "exact_section_comparison",
        "relation": rel,
        "relation_basis": basis,
        "overlap_end_exact": list(map(str, (*extra[0], height))) if extra else None,
        "distance": float(decimal),
        "distance_decimal": str(decimal),
        "distance_squared_exact": str(d),
        "tested_pairs": checked,
        "closest": {"left": _point(p, height, li), "right": _point(q, height, ri)},
    }
