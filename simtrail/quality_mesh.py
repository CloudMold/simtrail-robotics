"""Audit binary STL triangle records and stage a verified derivative on request."""

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
from pathlib import Path

COUNT = struct.Struct("<I")
TRIANGLE = struct.Struct("<12fH")


def _lattice(value):
    # Every finite binary32 is an exact integer multiple of 2**-149.
    numerator, denominator = value.as_integer_ratio()
    return numerator << (150 - denominator.bit_length())


def _collinear(a, b, c):
    u = tuple(y - x for x, y in zip(a, b))
    v = tuple(y - x for x, y in zip(a, c))
    return (
        u[0] * v[1] == u[1] * v[0]
        and u[1] * v[2] == u[2] * v[1]
        and u[2] * v[0] == u[0] * v[2]
    )


def _add_edge(edges, left, right, traversals=1):
    key = (min(left, right), max(left, right))
    total, balance = edges.get(key, (0, 0))
    edges[key] = (
        total + traversals,
        balance + (traversals if left < right else -traversals),
    )


def _edge_counts(edges):
    boundary = sum(n == 1 for n, _ in edges.values())
    nonmanifold = sum(n > 2 for n, _ in edges.values())
    return {
        "edge_count": len(edges),
        "boundary_edges": boundary,
        "nonmanifold_edges": nonmanifold,
        "non_two_incident_edges": boundary + nonmanifold,
        "orientation_imbalanced_edges": sum(
            balance != 0 for _, balance in edges.values()
        ),
        "two_incident_orientation_imbalanced_edges": sum(
            n == 2 and balance != 0 for n, balance in edges.values()
        ),
    }


def _scan(source, retained=None):
    """Audit both the raw facet soup and the retained three-distinct-vertex faces."""
    header = source.read(84)
    if len(header) != 84:
        raise ValueError("Missing binary STL header or face count.")
    count = COUNT.unpack_from(header, 80)[0]
    if count == 0:
        raise ValueError("An empty mesh cannot be audited.")
    if retained is not None:
        retained.write(header)
    original_hash = hashlib.sha256(header)
    kept_hash = hashlib.sha256()
    vertex_ids = {}
    lattice = []
    edges = {}
    excluded_traversals = {}
    low = [math.inf] * 3
    high = [-math.inf] * 3
    repeated = zero = 0
    removed = []
    for index in range(count):
        record = source.read(TRIANGLE.size)
        if len(record) != TRIANGLE.size:
            raise ValueError(f"Truncated binary STL at zero-based face {index}.")
        original_hash.update(record)
        values = TRIANGLE.unpack(record)
        points = [values[3:6], values[6:9], values[9:12]]
        for point in points:
            for axis, value in enumerate(point):
                if not math.isfinite(value):
                    raise ValueError(
                        f"Nonfinite coordinate at zero-based face {index}."
                    )
                low[axis] = min(low[axis], value)
                high[axis] = max(high[axis], value)
        if len(set(points)) < 3:
            a, b, c = points
            for directed in ((a, b), (b, c), (c, a)):
                excluded_traversals[directed] = excluded_traversals.get(directed, 0) + 1
            repeated += 1
            zero += 1
            if retained is not None:
                removed.append(index)
            continue
        kept_hash.update(record)
        if retained is not None:
            retained.write(record)
        ids = []
        for point in points:
            if point not in vertex_ids:
                vertex_ids[point] = len(lattice)
                lattice.append(tuple(_lattice(v) for v in point))
            ids.append(vertex_ids[point])
        if _collinear(*(lattice[i] for i in ids)):
            zero += 1
        a, b, c = ids
        for left, right in ((a, b), (b, c), (c, a)):
            _add_edge(edges, left, right)
    if source.read(1):
        raise ValueError("Unexpected bytes after declared binary STL faces.")
    if retained is not None:
        retained.seek(80)
        retained.write(COUNT.pack(count - repeated))
        retained.flush()
    # Add discarded-face traversals only after assigning all retained vertices their IDs.
    # This keeps the candidate's retained edge map directly comparable to the original.
    raw_edges = dict(edges)
    for (left, right), n in excluded_traversals.items():
        left_id = vertex_ids.setdefault(left, len(vertex_ids))
        right_id = vertex_ids.setdefault(right, len(vertex_ids))
        _add_edge(raw_edges, left_id, right_id, n)
    raw_counts = _edge_counts(raw_edges)
    loops = [edge for edge in raw_edges if edge[0] == edge[1]]
    raw_counts["self_loop_edges"] = len(loops)
    raw_counts["self_loop_traversals"] = sum(raw_edges[e][0] for e in loops)
    for e in loops:
        del raw_edges[e]
    report = {
        "schema": "simtrail.quality-mesh/1",
        "sha256": original_hash.hexdigest(),
        "triangle_count": count,
        "repeated_vertex_faces": repeated,
        "zero_area_faces": zero,
        "bounds": {"min": low, "max": high},
        "retained_records_sha256": kept_hash.hexdigest(),
        "edge_scope": "faces_with_three_distinct_vertices",
        **_edge_counts(edges),
        "raw_edges": raw_counts,
        "raw_edges_without_self_loops": _edge_counts(raw_edges),
    }
    return report, edges, removed


def audit_stream(source):
    """Audit a binary STL stream opened by the caller."""
    return _scan(source)[0]


def audit(path, *, remove_repeated_vertices_to=None):
    """Read the source once. Publish an optional checked, non-overwriting copy."""
    with Path(path).open("rb") as source:
        if remove_repeated_vertices_to is None:
            return audit_stream(source)
        destination = Path(remove_repeated_vertices_to)
        if os.path.lexists(destination):
            raise FileExistsError(f"Copy destination exists: {destination}")
        with tempfile.NamedTemporaryFile(dir=destination.parent) as candidate:
            original, original_edges, removed = _scan(source, candidate)
            candidate.seek(0)
            copy, copy_edges, _ = _scan(candidate)
            if (
                copy["triangle_count"] != original["triangle_count"] - len(removed)
                or copy["retained_records_sha256"]
                != original["retained_records_sha256"]
                or copy["repeated_vertex_faces"] != 0
                or copy_edges != original_edges
            ):
                raise ValueError("Candidate verification failed.")
            # Link a completed private temp file without replacement, including across racing writers.
            os.link(candidate.name, destination)
            original["copy"] = {
                "sha256": copy["sha256"],
                "triangle_count": copy["triangle_count"],
                "removed_face_indices_zero_based": removed,
                "retained_records_and_order_verified": True,
                "directed_edge_incidences_verified": True,
            }
        return original


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stl", type=Path)
    parser.add_argument(
        "--out", type=Path, help="Write a new JSON file (default stdout)"
    )
    parser.add_argument(
        "--remove-repeated-vertices-to",
        type=Path,
        metavar="NEW.stl",
        help="Write a new STL omitting only faces with a repeated vertex",
    )
    args = parser.parse_args(argv)
    try:
        if args.out is not None:
            if os.path.lexists(args.out):
                raise FileExistsError(f"Report destination exists: {args.out}")
            if (
                args.remove_repeated_vertices_to is not None
                and args.out.resolve() == args.remove_repeated_vertices_to.resolve()
            ):
                raise ValueError("Report and copy need different output paths.")
        report = audit(
            args.stl, remove_repeated_vertices_to=args.remove_repeated_vertices_to
        )
        payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.out is None:
            sys.stdout.write(payload)
        else:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=args.out.parent
            ) as temp:
                temp.write(payload)
                temp.flush()
                os.link(temp.name, args.out)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
