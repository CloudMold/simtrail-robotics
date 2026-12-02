"""Construct an original and hand-written subdivision without invoking the repairer."""

import hashlib
import io
import json
import struct

import pytest

from simtrail.mesh_repair_verify import verify_repair, verify_repair_bytes
from simtrail.quality_mesh import audit_stream


def face(a, b, c, tag):
    return struct.pack("<12fH", 0.0, 0.0, float(tag), *a, *b, *c, tag)


def stl(faces):
    return (
        b"surface-subdivision".ljust(80, b"\x00")
        + struct.pack("<I", len(faces))
        + b"".join(faces)
    )


def claim(source, candidate):
    old = audit_stream(io.BytesIO(source))
    new = audit_stream(io.BytesIO(candidate))
    return {
        "schema": "simtrail.mesh-repair/1",
        "source_sha256": old["sha256"],
        "candidate_sha256": new["sha256"],
        "source_triangle_count": old["triangle_count"],
        "candidate_triangle_count": new["triangle_count"],
        "removed_repeated_face_indices": [6],
        "edits": [
            {
                "collinear_face_index": 3,
                "neighbor_face_index": 0,
                "middle_vertex": [1, 0, 0],
                "long_edge": [[2, 0, 0], [0, 0, 0]],
            }
        ],
        "before": old,
        "after": new,
    }


def pieces():
    a, b, c, d, m = (0, 0, 0), (2, 0, 0), (0, 2, 0), (0, 0, 2), (1, 0, 0)
    source = [
        face(a, c, b, 10),
        face(a, m, d, 11),
        face(m, b, d, 12),
        face(a, b, m, 13),
        face(a, d, c, 14),
        face(b, c, d, 15),
        face(a, a, b, 16),
    ]
    candidate = [
        face(b, m, c, 10),
        face(m, a, c, 10),
        source[1],
        source[2],
        source[4],
        source[5],
    ]
    return source, candidate


def encoded(doc):
    return (json.dumps(doc, indent=2) + "\n").encode()


def test_manual_subdivision_verified_against_original_bytes(tmp_path):
    original, child = map(stl, pieces())
    manifest = encoded(claim(original, child))
    src = tmp_path / "original.stl"
    dst = tmp_path / "repaired.stl"
    side = tmp_path / "map.json"
    for path, data in zip((src, dst, side), (original, child, manifest)):
        path.write_bytes(data)
    checked = verify_repair(src, dst, side)
    assert checked == verify_repair_bytes(original, child, manifest)
    assert checked["scope"] == "digital_mesh_only"
    assert (
        checked["exact_area_partitions"] == 1 and checked["verified_child_faces"] == 2
    )
    assert checked["unchanged_records"] == 4 and checked["new_vertices"] == 0
    assert checked["removed_repeated_faces"] == checked["removed_collinear_faces"] == 1
    assert checked["source_bounds"] == checked["candidate_bounds"]
    assert checked["after_topology"]["boundary_edges"] == 0
    assert checked["manifest_sha256"] == hashlib.sha256(manifest).hexdigest()
    assert src.read_bytes() == original and dst.read_bytes() == child


@pytest.mark.parametrize(
    "change",
    [
        "reorder",
        "attribute",
        "normal",
        "cyclic",
        "children_swapped",
        "byte_sign",
        "parent_normal",
        "header",
        "preserve_topology_move",
    ],
)
def test_reforged_digests_and_audits_cannot_hide_edit(change):
    source, child = pieces()
    if change == "reorder":
        child[-1], child[-2] = child[-2], child[-1]
    elif change == "attribute":
        child[1] = child[1][:-2] + b"\x09\x00"
    elif change == "normal":
        child[1] = struct.pack("<3f", 10, 20, 30) + child[1][12:]
    elif change == "parent_normal":
        source[0] = struct.pack("<3f", 10, 20, 30) + source[0][12:]
    elif change == "cyclic":
        f = child[1]
        child[1] = f[:12] + f[24:48] + f[12:24] + f[48:]
    elif change == "children_swapped":
        child[0], child[1] = child[1], child[0]
    elif change == "byte_sign":
        # Numerically equal binary32 negative zero changes an originally copied coordinate.
        f = child[0]
        child[0] = f[:16] + struct.pack("<f", -0.0) + f[20:]
    elif change == "preserve_topology_move":
        a, m = (2, 0, 0), (0, 2, 0)
        for i, f in enumerate(child):
            pts = [struct.unpack_from("<3f", f, j) for j in (12, 24, 36)]
            pts = [m if p == a else a if p == m else p for p in pts]
            child[i] = f[:12] + b"".join(struct.pack("<3f", *p) for p in pts) + f[48:]
    old, new = stl(source), stl(child)
    if change == "header":
        new = b"X" + new[1:]
    fake = claim(old, new)
    with pytest.raises(ValueError):
        verify_repair_bytes(old, new, encoded(fake))


@pytest.mark.parametrize(
    "change",
    [
        "endpoint",
        "wrong_mid",
        "long_edge",
        "mid_bool",
        "repeat",
        "collinear",
        "neighbor",
        "duplicate",
        "drop_repeat",
        "drop_split",
        "edited_stats",
        "mark_verified",
    ],
)
def test_forged_map_rejected(change):
    old, new = map(stl, pieces())
    doc = claim(old, new)
    edit = doc["edits"][0]
    if change == "endpoint":
        edit["middle_vertex"] = [2, 0, 0]
    elif change == "wrong_mid":
        edit["middle_vertex"] = [1, 2**-149, 0]
    elif change == "long_edge":
        edit["long_edge"].reverse()
    elif change == "mid_bool":
        edit["middle_vertex"] = [True, 0, 0]
    elif change == "repeat":
        doc["removed_repeated_face_indices"] = [0]
    elif change == "collinear":
        edit["collinear_face_index"] = 6
    elif change == "neighbor":
        edit["neighbor_face_index"] = 1
    elif change == "duplicate":
        doc["edits"].append(dict(edit))
    elif change == "drop_repeat":
        doc["removed_repeated_face_indices"] = []
    elif change == "drop_split":
        doc["edits"] = []
    elif change == "edited_stats":
        doc["after"]["boundary_edges"] = False
    elif change == "mark_verified":
        doc["verified"] = True
    with pytest.raises(ValueError):
        verify_repair_bytes(old, new, encoded(doc))


def test_pinched_vertex_with_closed_edges_is_rejected():
    source, child = pieces()
    # A second closed shell touches only one vertex of the repaired tetrahedron.
    a, b, c, d = (0, 0, 0), (-2, 0, 0), (0, -2, 0), (0, 0, -2)
    shell = [face(a, c, b, 7), face(a, b, d, 8), face(a, d, c, 9), face(b, c, d, 10)]
    old, new = stl(source + shell), stl(child + shell)
    doc = claim(old, new)
    assert (
        doc["after"]["boundary_edges"] == 0
        and doc["after"]["orientation_imbalanced_edges"] == 0
    )
    with pytest.raises(ValueError, match="disconnected"):
        verify_repair_bytes(old, new, encoded(doc))


def test_closed_but_coincident_opposing_faces_are_rejected():
    source, child = pieces()
    a, b, c = (4, 0, 0), (5, 0, 0), (6, 1, 0)
    overlap = [face(a, b, c, 2), face(c, b, a, 3)]
    old, new = stl(source + overlap), stl(child + overlap)
    doc = claim(old, new)
    assert doc["after"]["non_two_incident_edges"] == 0
    with pytest.raises(ValueError, match="Coincident"):
        verify_repair_bytes(old, new, encoded(doc))


def test_production_candidate_independently_passes(tmp_path, monkeypatch):
    from simtrail import mesh_repair

    original, _ = pieces()
    src = tmp_path / "input.stl"
    dst = tmp_path / "proposed.stl"
    src.write_bytes(stl(original))
    doc = mesh_repair.repair(src, dst)
    monkeypatch.setattr(
        mesh_repair,
        "repair",
        lambda *args: pytest.fail("verification invoked repairer"),
    )
    assert (
        verify_repair_bytes(src.read_bytes(), dst.read_bytes(), encoded(doc))["status"]
        == "VERIFIED"
    )


def test_repeating_only_repair_and_unchanged_source_noop():
    _, child = pieces()
    repeats = face((0, 0, 0), (0, 0, 0), (2, 0, 0), 8)
    old, new = stl(child + [repeats]), stl(child)
    doc = claim(old, new)
    doc["removed_repeated_face_indices"] = [len(child)]
    doc["edits"] = []
    report = verify_repair_bytes(old, new, encoded(doc))
    assert (
        report["unchanged_records"] == len(child)
        and report["exact_area_partitions"] == 0
    )
    noop = claim(new, new)
    noop.update(edits=[], removed_repeated_face_indices=[])
    with pytest.raises(ValueError, match="at least one"):
        verify_repair_bytes(new, new, encoded(noop))


def remap(faces, transform):
    out = []
    for record in faces:
        points = (struct.unpack_from("<3f", record, k) for k in (12, 24, 36))
        out.append(
            record[:12]
            + b"".join(struct.pack("<3f", *transform(p)) for p in points)
            + record[48:]
        )
    return stl(out)


def test_exact_one_third_subdivision_on_oblique_subnormal_coordinates():
    scale = 2**-145

    def transform(point):
        x, y, z = point
        x = 3 if x == 2 else x
        return ((x + y + z) * scale, (x + 2 * y + z) * scale, (2 * x + y + z) * scale)

    source, child = pieces()
    old, new = remap(source, transform), remap(child, transform)
    doc = claim(old, new)
    edit = doc["edits"][0]
    edit["long_edge"] = [list(transform(p)) for p in edit["long_edge"]]
    edit["middle_vertex"] = list(transform(edit["middle_vertex"]))
    assert verify_repair_bytes(old, new, encoded(doc))["exact_area_partitions"] == 1


def test_collinear_but_exterior_vertex_is_not_a_surface_partition():
    def transform(p):
        return (3, 0, 0) if p == (1, 0, 0) else p

    source, child = pieces()
    old, new = remap(source, transform), remap(child, transform)
    doc = claim(old, new)
    doc["edits"][0]["middle_vertex"] = [3, 0, 0]
    assert doc["after"]["boundary_edges"] == 0 and doc["after"]["zero_area_faces"] == 0
    with pytest.raises(ValueError, match="strictly inside"):
        verify_repair_bytes(old, new, encoded(doc))
