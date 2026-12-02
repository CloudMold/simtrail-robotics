import hashlib
import math
import struct
from fractions import Fraction

import pytest

from simtrail import mesh_section as section


def stl(path, faces):
    header = b"section geometry fixture".ljust(80, b" ")
    raw = (
        header
        + struct.pack("<I", len(faces))
        + b"".join(struct.pack("<12fH", 0, 0, 1, *a, *b, *c, 0) for a, b, c in faces)
    )
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def edge(a, b):
    return ((*a, 0), (*b, 0), (*a, 1))


def ring(lo, hi):
    points = [(lo, lo), (hi, lo), (hi, hi), (lo, hi)]
    return [edge(a, b) for a, b in zip(points, points[1:] + points[:1])]


def run(root, a, b, z="0", **kwargs):
    left, right = root / "a.stl", root / "b.stl"
    return section.compare(
        left,
        right,
        left_sha256=stl(left, a),
        right_sha256=stl(right, b),
        z=z,
        unit="mm",
        **kwargs,
    )


def test_exact_rational_height_clipping_distance_and_source_face(tmp_path):
    tris = [((0, 0, -1), (1, 0, 2), (0, 1, -1))]
    shifted = [tuple((x + 1, y, z) for x, y, z in t) for t in tris]
    off = ((0, 0, 9), (1, 0, 9), (0, 1, 9))
    r = run(tmp_path, [off, *tris], shifted, include_segments=True)
    assert (
        r["status"] == "MEASURED"
        and r["relation"] == "SEPARATED"
        and r["distance_squared_exact"] == "1"
    )
    assert r["closest"]["left"]["face_index"] == 1
    assert r["closest"]["right"]["face_index"] == 0
    assert r["closest"]["left"]["point_exact"][0] == "1/3"
    assert r["closest"]["right"]["point_exact"][0] == "4/3"
    assert r["sections"]["left"]["segments"][0]["face_index"] == 1
    assert r["left"]["triangle_count"] == 2 and r["left"]["segment_count"] == 1


@pytest.mark.parametrize(
    ("a", "b", "relation"),
    [
        ([edge((-2, 0), (2, 0))], [edge((0, -2), (0, 2))], "CROSSING"),
        (
            [edge((-2, 0), (0, 0)), edge((0, 0), (2, 0))],
            [edge((0, -2), (0, 0)), edge((0, 0), (0, 2))],
            "CROSSING",
        ),
        (
            [edge((-2, 0), (2, 0))],
            [edge((-1, 1), (0, 0)), edge((0, 0), (1, 1))],
            "TOUCHING",
        ),
        ([edge((-2, 0), (0, 0))], [edge((0, 0), (0, 2))], "TOUCHING"),
        ([edge((-2, 0), (2, 0))], [edge((-1, 0), (1, 0))], "OVERLAPPING"),
        (ring(0, 1), ring(1, 2), "TOUCHING"),
        (ring(0, 1), ring(0, 1), "OVERLAPPING"),
    ],
)
def test_zero_distance_proper_crossing_end_contact_and_collinear_overlap(
    tmp_path, a, b, relation
):
    r = run(tmp_path, a, b)
    assert r["relation"] == relation
    assert r["distance"] == 0 and r["distance_squared_exact"] == "0"
    assert r["closest"]["left"]["point"] == r["closest"]["right"]["point"]


def test_holes_and_nested_contours_can_remain_separated(tmp_path):
    inner = ring(4, 6)
    outer = run(tmp_path, ring(0, 10), inner)
    with_hole = run(tmp_path, ring(0, 10) + ring(3, 7), inner)
    assert outer["relation"] == with_hole["relation"] == "SEPARATED"
    assert outer["distance"] == 4 and with_hole["distance"] == 1
    assert with_hole["scope"] == "section_boundary_distance_only"
    assert with_hole["closest"]["left"]["face_index"] >= 4


def test_vertex_only_hits_are_real_points_and_redundant_tangent_points_are_removed(
    tmp_path,
):
    vertex = ((0, 0, 0), (1, 0, 1), (0, 1, 1))
    r = run(tmp_path, [vertex], [edge((-1, 0), (1, 0))], include_segments=True)
    assert r["relation"] == "TOUCHING" and r["left"]["point_count"] == 1
    assert r["sections"]["left"]["points"] == [{"point": [0.0, 0.0], "face_index": 0}]
    r = run(tmp_path, [vertex, edge((-1, 0), (1, 0))], [edge((2, 0), (2, 1))])
    assert r["left"]["point_count"] == 0 and r["distance"] == 1


def test_exact_degenerate_redundancy_is_checked_over_union(tmp_path):
    seam = [edge((0, 0), (1, 0)), edge((1, 0), (2, 0))]
    redundant = ((0, 0, 0), (1.5, 0, 0), (2, 0, 0))
    b = [edge((0, 1), (2, 1))]
    r = run(tmp_path, [*seam, redundant], b)
    assert (
        r["distance"] == 1
        and r["left"]["intersecting_degenerate_count"] == 1
        and not r["left"]["uncovered_degenerate_count"]
    )
    unresolved = run(
        tmp_path, [*seam, ((0, 0, 0), (1.5, 0, 0), (3, 0, 0))], b, include_segments=True
    )
    assert unresolved["status"] == "INCONCLUSIVE" and unresolved["closest"] is None
    assert unresolved["left"]["reason"] == "uncovered_degenerate_geometry"
    assert unresolved["left"]["uncovered_degenerate_examples"] == [2]


def test_coplanar_surface_and_absent_slice_are_not_measured(tmp_path):
    plane = [((0, 0, 0.1), (1, 0, 0.1), (0, 1, 0.1))]
    b = [edge((2, 0), (2, 1))]
    assert run(tmp_path, plane, b, z="0.1")["left"]["reason"] == "no_intersection"
    h = "0.100000001490116119384765625"
    r = run(tmp_path, plane, b, z=h)
    assert r["left"]["reason"] == "coplanar_surface_on_plane" and r["left"][
        "coplanar_face_examples"
    ] == [0]
    assert r["status"] == "INCONCLUSIVE" and r["distance"] is None


def test_no_epsilon_merges_distinct_binary32_values(tmp_path):
    dy = 2.0**-149
    r = run(tmp_path, [edge((0, 0), (1, 0))], [edge((0, dy), (1, dy))])
    assert r["relation"] == "SEPARATED" and r["distance"] == dy
    assert Fraction(r["distance_squared_exact"]) == Fraction(1, 2**298)


def test_measured_distance_matches_diagonal_nearest_endpoints(tmp_path):
    r = run(tmp_path, [edge((0, 0), (2, 0))], [edge((3, 1), (4, 1))])
    assert (
        r["distance"] == pytest.approx(math.sqrt(2))
        and r["distance_squared_exact"] == "2"
    )
    assert r["closest"]["left"]["point"] == [2.0, 0.0, 0.0] and r["closest"]["right"][
        "point"
    ] == [3.0, 1.0, 0.0]


def test_tree_prunes_parallel_spaced_segment_sets(tmp_path):
    # Many potential pairs but only the corresponding neighbors can achieve the minimum.
    n = 400
    r = run(
        tmp_path,
        [edge((4 * i, 0), (4 * i + 1, 0)) for i in range(n)],
        [edge((4 * i, 2), (4 * i + 1, 2)) for i in range(n)],
    )
    assert r["distance"] == 2 and r["tested_pairs"] < n * 8


def test_resource_limits_leave_no_unverified_numeric_answer(tmp_path, monkeypatch):
    a, b = [edge((0, 0), (2, 0))], [edge((0, 1), (2, 1))]
    monkeypatch.setattr(section, "MAX_TESTS", 0)
    r = run(tmp_path, a, b)
    assert r["reason"] == "comparison_budget_exceeded" and r["distance"] is None
    monkeypatch.setattr(section, "MAX_CUT_FACES", 0)
    r = run(tmp_path, a, b)
    assert r["left"]["reason"] == "section_face_limit" and not r["closest"]


def test_invalid_file_wrong_digest_and_invalid_plane_are_refused(tmp_path):
    src = tmp_path / "source"
    pin = stl(src, [edge((0, 0), (1, 0))])
    with pytest.raises(ValueError, match="SHA"):
        section.compare(src, src, left_sha256=pin, right_sha256="0" * 64, z=0)
    for z in ("nan", True, "1e1000"):
        with pytest.raises(ValueError, match="decimal"):
            section.compare(src, src, left_sha256=pin, right_sha256=pin, z=z)
    bad = stl(src, [((0, 0, float("nan")), (1, 0, 0), (0, 1, 0))])
    with pytest.raises(ValueError, match="Nonfinite"):
        section.compare(src, src, left_sha256=bad, right_sha256=bad, z=0)


def test_endpoint_crossing_witness_traces_back_to_all_sides_of_vertex(tmp_path):
    r = run(
        tmp_path,
        [edge((-1, 0), (0, 0)), edge((0, 0), (1, 0))],
        [edge((0, -1), (0, 0)), edge((0, 0), (0, 1)), edge((0, 0), (1, 0))],
    )
    assert (
        r["relation"] == "CROSSING"
        and r["relation_basis"] == "alternating_incident_segments"
    )
    assert r["closest"]["left"]["support_face_indices"] == [0, 1] and r["closest"][
        "right"
    ]["support_face_indices"] == [0, 1]
    overlap = run(tmp_path, [edge((0, 0), (3, 0))], [edge((1, 0), (4, 0))])
    assert overlap["overlap_end_exact"] == ["3", "0", "0"] and overlap["closest"][
        "left"
    ]["point_exact"] == ["1", "0", "0"]
