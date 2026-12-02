"""Independently verify a local binary STL subdivision against its original faces."""

import hashlib
import io
import json
import math
import os
import stat
import struct
from fractions import Fraction
from pathlib import Path

from .quality_evidence import _finite_float, _unique_pairs
from .quality_mesh import audit_stream

POINT = struct.Struct("<3f")
MAX_STL_BYTES = 84 + 250_000 * 50
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
MANIFEST_FIELDS = {
    "schema",
    "source_sha256",
    "candidate_sha256",
    "source_triangle_count",
    "candidate_triangle_count",
    "removed_repeated_face_indices",
    "edits",
    "before",
    "after",
}


def _snapshot(path, limit):
    fd = os.open(
        path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ValueError(
                "Choose a nonempty regular file within the verification limit."
            )
        data = stream.read(before.st_size + 1)
        after = os.fstat(fd)
        if (
            len(data) != before.st_size
            or (before.st_mtime_ns, before.st_ctime_ns)
            != (after.st_mtime_ns, after.st_ctime_ns)
            or not os.path.samestat(after, Path(path).stat())
        ):
            raise ValueError("An input changed while it was being verified.")
    return data


def _snapshot_count(raw):
    if not isinstance(raw, bytes) or not 134 <= len(raw) <= MAX_STL_BYTES:
        raise ValueError("Expected 1–250000 binary STL records.")
    count = int.from_bytes(raw[80:84], "little")
    if count * 50 + 84 != len(raw):
        raise ValueError("Binary STL declared count and byte length differ.")
    return count


def _face(raw, index):
    offset = 84 + 50 * index
    record = raw[offset : offset + 50]
    if len(record) != 50:
        raise ValueError("Edit mapping exceeds the candidate STL.")
    return record


def _vertex_bytes(record):
    return [record[12:24], record[24:36], record[36:48]]


def _vertices(record):
    return [POINT.unpack(data) for data in _vertex_bytes(record)]


def _index(index, count):
    if type(index) is not int or not 0 <= index < count:
        raise ValueError("Expected an in-range, zero-based integer face index.")
    return index


def _point(obj):
    if (
        not isinstance(obj, list)
        or len(obj) != 3
        or any(
            type(x) not in (int, float) or abs(x) > 3.403e38 or not math.isfinite(x)
            for x in obj
        )
    ):
        raise ValueError("Invalid point coordinates in the edit manifest.")
    return tuple(obj)


def _same(expected, actual):
    # Boolean values cannot masquerade as counts in an audit snapshot.
    if isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and expected.keys() == actual.keys()
            and all(_same(v, actual[k]) for k, v in expected.items())
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(expected) == len(actual)
            and all(_same(a, b) for a, b in zip(expected, actual))
        )
    if type(expected) is float:
        return type(actual) in (int, float) and actual == expected
    return type(actual) is type(expected) and actual == expected


def _area_normal(p, q, r):
    u = [b - a for a, b in zip(p, q)]
    v = [b - a for a, b in zip(p, r)]
    return tuple(
        u[(i + 1) % 3] * v[(i + 2) % 3] - u[(i + 2) % 3] * v[(i + 1) % 3]
        for i in range(3)
    )


def _prove_split(bridge, parent, children, edit):
    pbytes = _vertex_bytes(parent)
    p = _vertices(parent)
    seam = _vertices(bridge)
    mid = _point(edit["middle_vertex"])
    edge = edit["long_edge"]
    if not isinstance(edge, list) or len(edge) != 2:
        raise ValueError("An edit must name two directed long-edge endpoints.")
    start, end = map(_point, edge)
    if (
        len(set(seam)) != 3
        or len({start, mid, end}) != 3
        or set(seam) != {start, mid, end}
        or start not in p
    ):
        raise ValueError(
            "Claimed removed collinear face or shared edge does not match the source."
        )
    slot = p.index(start)
    if p[(slot + 1) % 3] != end or seam[(seam.index(end) + 1) % 3] != start:
        raise ValueError(
            "Source neighbors must traverse the same long edge in opposite directions."
        )
    apex = p[(slot + 2) % 3]
    a, b, c, m = (
        tuple(Fraction(x) for x in point) for point in (start, end, apex, mid)
    )
    axis = next(i for i in range(3) if a[i] != b[i])
    fraction = (m[axis] - a[axis]) / (b[axis] - a[axis])
    if not 0 < fraction < 1 or any(
        x + fraction * (y - x) != z for x, y, z in zip(a, b, m)
    ):
        raise ValueError(
            "The split vertex must lie strictly inside the original segment in exact arithmetic."
        )

    middle_bytes = _vertex_bytes(bridge)[seam.index(mid)]
    expected_vertices = (
        [pbytes[slot], middle_bytes, pbytes[(slot + 2) % 3]],
        [middle_bytes, pbytes[(slot + 1) % 3], pbytes[(slot + 2) % 3]],
    )
    for child, expected in zip(children, expected_vertices):
        if (
            child[:12] != parent[:12]
            or child[48:] != parent[48:]
            or _vertex_bytes(child) != expected
        ):
            raise ValueError(
                "A replacement face differs from its source vertices, order, normal or attribute."
            )
    whole = _area_normal(a, b, c)
    if not any(whole):
        raise ValueError("Replacement parent must have positive area.")
    # Check actual output coordinates after confirming their source byte provenance.
    normals = [
        _area_normal(*(tuple(Fraction(x) for x in pt) for pt in _vertices(child)))
        for child in children
    ]
    for v, left, right in zip(whole, *normals):
        if left != fraction * v or right != (1 - fraction) * v or left + right != v:
            raise ValueError(
                "Replacement does not preserve directed area and coverage."
            )


def _surface(source, count, candidate, after_count):
    original_vertices = {p for i in range(count) for p in _vertices(_face(source, i))}
    ids = {}
    links = []
    triangles = set()
    for i in range(after_count):
        pts = _vertices(_face(candidate, i))
        if len(set(pts)) != 3 or any(p not in original_vertices for p in pts):
            raise ValueError("Candidate has repeated or non-source vertices.")
        corners = []
        for point in pts:
            if point not in ids:
                ids[point] = len(links)
                links.append([])
            corners.append(ids[point])
        face = tuple(sorted(corners))
        if face in triangles:
            raise ValueError("Coincident candidate triangle records.")
        triangles.add(face)
        for j, center in enumerate(corners):
            links[center].append((corners[(j + 1) % 3], corners[(j + 2) % 3]))
    for fan in links:
        neighbors = {}
        for first, second in fan:
            neighbors.setdefault(first, []).append(second)
            neighbors.setdefault(second, []).append(first)
        if any(len(adj) != 2 for adj in neighbors.values()):
            raise ValueError("Candidate vertex link is not two-regular.")
        visited = set()
        stack = [next(iter(neighbors))]
        while stack:
            point = stack.pop()
            if point not in visited:
                visited.add(point)
                stack.extend(neighbors[point])
        if len(visited) != len(neighbors):
            raise ValueError("Candidate vertex has disconnected incident face fans.")
    return len(original_vertices), len(ids)


def verify_repair_bytes(source, candidate, manifest):
    """Verify the three supplied byte snapshots without calling the repair generator."""
    n = _snapshot_count(source)
    k = _snapshot_count(candidate)
    if not isinstance(manifest, bytes) or not 0 < len(manifest) <= MAX_MANIFEST_BYTES:
        raise ValueError("Expected a UTF-8 JSON repair manifest of at most 32 MiB.")
    try:
        claim = json.loads(
            manifest.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_float=_finite_float,
            parse_constant=_finite_float,
        )
    except RecursionError as exc:
        raise ValueError("Repair manifest nesting is too deep.") from exc
    if (
        not isinstance(claim, dict)
        or set(claim) != MANIFEST_FIELDS
        or claim["schema"] != "simtrail.mesh-repair/1"
    ):
        raise ValueError("Unsupported repair manifest or unknown fields.")
    if (
        source[:80] != candidate[:80]
        or not _same(n, claim["source_triangle_count"])
        or not _same(k, claim["candidate_triangle_count"])
        or hashlib.sha256(source).hexdigest() != claim["source_sha256"]
        or hashlib.sha256(candidate).hexdigest() != claim["candidate_sha256"]
    ):
        raise ValueError("Source/candidate header, count or frozen digest differs.")
    before = audit_stream(io.BytesIO(source))
    after = audit_stream(io.BytesIO(candidate))
    if not _same(before, claim["before"]) or not _same(after, claim["after"]):
        raise ValueError("A claimed STL audit differs from the actual records.")
    if before["non_two_incident_edges"] or before["orientation_imbalanced_edges"]:
        raise ValueError(
            "Source distinct-vertex facets have open, non-manifold or inconsistently wound edges."
        )
    if (
        after["zero_area_faces"]
        or after["non_two_incident_edges"]
        or after["orientation_imbalanced_edges"]
        or before["bounds"] != after["bounds"]
    ):
        raise ValueError(
            "Candidate failed zero-area, incidence, winding or bounding-box checks."
        )
    skipped = claim["removed_repeated_face_indices"]
    edits = claim["edits"]
    if (
        not isinstance(skipped, list)
        or not isinstance(edits, list)
        or not (skipped or edits)
    ):
        raise ValueError("Expected at least one documented repair.")
    if len(skipped) > n or len(edits) > n // 2:
        raise ValueError("Edit list exceeds the number of available source records.")
    repeated = {_index(index, n) for index in skipped}
    if len(repeated) != len(skipped):
        raise ValueError("A repeated-vertex record can only be removed once.")
    for index in repeated:
        if len(set(_vertices(_face(source, index)))) == 3:
            raise ValueError(
                "A face marked repeated has three distinct source vertices."
            )
    bridges = set()
    parents = {}
    keys = {"collinear_face_index", "neighbor_face_index", "middle_vertex", "long_edge"}
    for e in edits:
        if not isinstance(e, dict) or set(e) != keys:
            raise ValueError("Invalid subdivision entry.")
        bridge = _index(e["collinear_face_index"], n)
        parent = _index(e["neighbor_face_index"], n)
        if bridge in bridges or parent in parents:
            raise ValueError("Duplicate use of a source face in the edit mapping.")
        bridges.add(bridge)
        parents[parent] = e
    if (
        repeated & bridges
        or repeated & parents.keys()
        or bridges & parents.keys()
        or k != n - len(repeated)
    ):
        raise ValueError(
            "Edit roles overlap or candidate size does not match the declared removals and splits."
        )
    if (
        len(repeated) != before["repeated_vertex_faces"]
        or len(repeated) + len(bridges) != before["zero_area_faces"]
    ):
        raise ValueError(
            "The edit manifest must account for every degenerate source record."
        )
    output = unchanged = 0
    for index in range(n):
        if index in bridges or index in repeated:
            continue
        parent = _face(source, index)
        if index in parents:
            edit = parents[index]
            _prove_split(
                _face(source, edit["collinear_face_index"]),
                parent,
                (_face(candidate, output), _face(candidate, output + 1)),
                edit,
            )
            output += 2
        else:
            if parent != _face(candidate, output):
                raise ValueError(
                    "An unchanged face was reordered or its original bytes were modified."
                )
            unchanged += 1
            output += 1
    if output != k:
        raise ValueError("Unmapped output records.")
    original_points, verified_points = _surface(source, n, candidate, k)
    return {
        "schema": "simtrail.mesh-repair-verification/1",
        "status": "VERIFIED",
        "scope": "digital_mesh_only",
        "unassessed": [
            "self_intersections",
            "outward_orientation",
            "print_process",
            "physical_dimensions",
        ],
        "source_sha256": before["sha256"],
        "candidate_sha256": after["sha256"],
        "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
        "source_triangle_count": n,
        "candidate_triangle_count": k,
        "unchanged_records": unchanged,
        "removed_repeated_faces": len(repeated),
        "removed_collinear_faces": len(bridges),
        "split_neighbors": len(parents),
        "verified_child_faces": 2 * len(parents),
        "source_bounds": before["bounds"],
        "candidate_bounds": after["bounds"],
        "source_unique_vertices": original_points,
        "candidate_unique_vertices": verified_points,
        "new_vertices": 0,
        "exact_area_partitions": len(parents),
        "after_topology": {
            key: after[key]
            for key in (
                "edge_count",
                "boundary_edges",
                "nonmanifold_edges",
                "non_two_incident_edges",
                "orientation_imbalanced_edges",
                "zero_area_faces",
            )
        },
    }


def verify_repair(source_path, candidate_path, manifest_path):
    paths = [Path(p) for p in (source_path, candidate_path, manifest_path)]
    if any(os.path.samefile(a, b) for i, a in enumerate(paths) for b in paths[i + 1 :]):
        raise ValueError("Source, candidate and manifest must be distinct files.")
    return verify_repair_bytes(
        _snapshot(paths[0], MAX_STL_BYTES),
        _snapshot(paths[1], MAX_STL_BYTES),
        _snapshot(paths[2], MAX_MANIFEST_BYTES),
    )
