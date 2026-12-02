"""Remove exact binary STL degeneracies by a local, surface-preserving subdivision."""

import hashlib
import io
import os
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .quality_evidence import _pinned_attachment
from .quality_mesh import COUNT, TRIANGLE, _collinear, _lattice, audit_stream

MAX_FACES = 250_000
POINT = struct.Struct("<3f")


def _records(raw):
    view = memoryview(raw)
    for position in range(84, len(raw), TRIANGLE.size):
        yield view[position : position + TRIANGLE.size]


def _points(record):
    return tuple(POINT.unpack_from(record, offset) for offset in (12, 24, 36))


def _vertex_bytes(record, slot):
    offset = 12 + slot * POINT.size
    return bytes(record[offset : offset + POINT.size])


@dataclass(frozen=True)
class Seam:
    face: int
    start: tuple
    end: tuple
    middle: tuple
    middle_bytes: bytes


def _locate(raw):
    repeated, seams, skipped = [], {}, set()
    exact = {}
    for index, record in enumerate(_records(raw)):
        points = _points(record)
        if len(set(points)) != 3:
            repeated.append(index)
            skipped.add(index)
            continue
        for p in points:
            if p not in exact:
                exact[p] = tuple(_lattice(value) for value in p)
        if not _collinear(*(exact[p] for p in points)):
            continue
        # Along a non-constant line numeric lexicographic order gives the two
        # endpoints and the unique strict interior point, without a tolerance.
        middle = sorted(points)[1]
        m = points.index(middle)
        # The degenerate face's long traversal is reversed on its neighbor.
        start, end = points[(m + 1) % 3], points[(m - 1) % 3]
        # Face order (..., middle, start, end) traverses start -> end.
        key = (end, start)
        if key in seams:
            raise ValueError(
                "Ambiguous collinear faces use the same directed long edge."
            )
        seams[key] = Seam(index, key[0], key[1], middle, _vertex_bytes(record, m))
        skipped.add(index)

    if not skipped:
        raise ValueError("No repeated-vertex or strictly collinear faces to repair.")
    replacements, found = {}, set()
    for index, record in enumerate(_records(raw)):
        if index in skipped:
            continue
        points = _points(record)
        for slot in range(3):
            key = (points[slot], points[(slot + 1) % 3])
            if key not in seams:
                continue
            if key in found or index in replacements:
                raise ValueError(
                    "Conflicting subdivisions or multiple candidate neighbors."
                )
            replacements[index] = (seams[key], slot)
            found.add(key)
    if len(found) != len(seams):
        raise ValueError(
            "A collinear face lacks a unique opposite positive-area neighbor."
        )
    return repeated, skipped, replacements


def _cross(a, b, c):
    ab = tuple(y - x for x, y in zip(a, b))
    ac = tuple(y - x for x, y in zip(a, c))
    return (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )


def _children(record, seam, slot):
    point_bytes = [_vertex_bytes(record, (slot + i) % 3) for i in range(3)]
    start, end, apex = (POINT.unpack(b) for b in point_bytes)
    middle = POINT.unpack(seam.middle_bytes)
    if (start, end, middle) != (seam.start, seam.end, seam.middle) or not min(
        start, end
    ) < middle < max(start, end):
        raise ValueError(
            "Interior point or directed long edge does not match the original facet."
        )
    a, b, c, m = [tuple(_lattice(x) for x in p) for p in (start, end, apex, middle)]
    whole, left, right = _cross(a, b, c), _cross(a, m, c), _cross(m, b, c)
    if (
        not _collinear(a, m, b)
        or tuple(x + y for x, y in zip(left, right)) != whole
        or any(sum(x * y for x, y in zip(child, whole)) <= 0 for child in (left, right))
    ):
        raise ValueError(
            "Subdivision does not preserve the oriented surface of its parent."
        )
    prefix, tail = bytes(record[:12]), bytes(record[48:])
    p, q, r = point_bytes
    return (
        prefix + p + seam.middle_bytes + r + tail,
        prefix + seam.middle_bytes + q + r + tail,
    )


def _check_vertex_links(points_by_record):
    # In a closed oriented surface each neighbor at a vertex must occur in one
    # cyclic fan. Two shells meeting only at a vertex can pass all edge counts.
    ids, links, triangles = {}, [], set()
    for points in points_by_record:
        indices = []
        for p in points:
            if p not in ids:
                ids[p] = len(links)
                links.append({})
            indices.append(ids[p])
        key = tuple(sorted(indices))
        if key in triangles:
            raise ValueError("Candidate contains duplicate triangle geometry.")
        triangles.add(key)
        a, b, c = indices
        for center, left, right in ((a, b, c), (b, c, a), (c, a, b)):
            fan = links[center]
            if left in fan:
                raise ValueError("Candidate vertex link has a repeated directed edge.")
            fan[left] = right
    for fan in links:
        start = next(iter(fan))
        cursor = start
        for step in range(1, len(fan) + 1):
            cursor = fan.get(cursor)
            if cursor is None or cursor == start:
                break
        if cursor != start or step != len(fan):
            raise ValueError("Candidate vertex has an open or disconnected link.")


def repair(source, destination):
    """Write a verified derivative to a new path. Return the exact source-to-copy edit map."""
    path = Path(source).resolve(strict=True)
    target = Path(destination)
    if os.path.lexists(target):
        raise FileExistsError(f"Destination already exists: {target}")
    with _pinned_attachment(path.parent, path.name) as (stream, size):
        if not 84 + TRIANGLE.size <= size <= 84 + MAX_FACES * TRIANGLE.size:
            raise ValueError("Repair requires 1 to 250000 binary STL triangle records.")
        raw = stream.read(size + 1)
    if len(raw) != size or 84 + COUNT.unpack_from(raw, 80)[0] * TRIANGLE.size != size:
        raise ValueError("Invalid binary STL face count or length.")
    before = audit_stream(io.BytesIO(raw))
    if before["non_two_incident_edges"] or before["orientation_imbalanced_edges"]:
        raise ValueError(
            "Source after excluding repeated-vertex faces must be closed and consistently oriented."
        )
    repeated, skip, replacements = _locate(raw)
    count = before["triangle_count"] - len(skip) + len(replacements)
    if count == 0:
        raise ValueError("Repair would leave no positive-area surface.")
    header = raw[:80] + COUNT.pack(count)
    edits = []
    with tempfile.NamedTemporaryFile(dir=target.parent) as staged:
        staged.write(header)
        expected_hash = hashlib.sha256(header)
        for index, record in enumerate(_records(raw)):
            if index in skip:
                continue
            if index in replacements:
                seam, slot = replacements[index]
                output = _children(record, seam, slot)
                edits.append(
                    {
                        "collinear_face_index": seam.face,
                        "neighbor_face_index": index,
                        "middle_vertex": list(seam.middle),
                        "long_edge": [list(seam.start), list(seam.end)],
                    }
                )
            else:
                output = (record,)
            for triangle in output:
                staged.write(triangle)
                expected_hash.update(triangle)
        staged.flush()
        staged.seek(0)
        after = audit_stream(staged)
        if (
            after["triangle_count"] != count
            or after["sha256"] != expected_hash.hexdigest()
            or after["zero_area_faces"]
            or after["raw_edges"]["non_two_incident_edges"]
            or after["raw_edges"]["orientation_imbalanced_edges"]
            or after["bounds"] != before["bounds"]
        ):
            raise ValueError(
                "Candidate failed size, zero-area, edge, orientation or bounds verification."
            )
        staged.seek(84)
        _check_vertex_links(_points(staged.read(TRIANGLE.size)) for _ in range(count))
        os.link(staged.name, target)
    return {
        "schema": "simtrail.mesh-repair/1",
        "source_sha256": before["sha256"],
        "candidate_sha256": after["sha256"],
        "source_triangle_count": before["triangle_count"],
        "candidate_triangle_count": count,
        "removed_repeated_face_indices": repeated,
        "edits": sorted(edits, key=lambda row: row["collinear_face_index"]),
        "before": before,
        "after": after,
    }
