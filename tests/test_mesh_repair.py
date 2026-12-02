import hashlib
import struct

import pytest

from simtrail.mesh_repair import repair
from simtrail.quality_mesh import audit

A = (0.0, 0.0, 0.0)
B = (4.0, 0.0, 0.0)
M = (1.0, -0.0, 0.0)
C = (0.0, 3.0, 0.0)
D = (0.0, 0.0, 2.0)
TETRA = [(A, B, D), (B, A, C), (A, D, C), (B, C, D)]
SEAM = [(D, A, B), (B, M, C), (M, A, C), (A, M, B), (A, D, C), (B, C, D)]


def write(path, faces):
    header = b"synthetic topology only".ljust(80, b".")
    records = []
    for i, (a, b, c) in enumerate(faces):
        # Even an unusual stored normal payload and nonzero attribute must survive byte for byte.
        normal = struct.pack("<3I", 0x7FC03210 + i, 0x80000000, i)
        records.append(normal + struct.pack("<9fH", *a, *b, *c, i + 1))
    raw = header + struct.pack("<I", len(records)) + b"".join(records)
    path.write_bytes(raw)
    return records


def test_exact_local_split_preserves_unaffected_bytes_and_surface(tmp_path):
    path, target = tmp_path / "input", tmp_path / "new"
    faces = [SEAM[0], (A, A, M), *SEAM[1:]]
    records = write(path, faces)
    original = path.read_bytes()
    report = repair(path, target)
    candidate = target.read_bytes()
    assert path.read_bytes() == original and original[:80] == candidate[:80]
    assert report["before"] == audit(path) and report["after"] == audit(target)
    assert report["source_sha256"] == hashlib.sha256(original).hexdigest()
    assert report["candidate_sha256"] == hashlib.sha256(candidate).hexdigest()
    assert report["removed_repeated_face_indices"] == [1]
    assert report["edits"] == [
        {
            "collinear_face_index": 4,
            "neighbor_face_index": 0,
            "middle_vertex": list(M),
            "long_edge": [list(A), list(B)],
        }
    ]
    recs = [candidate[i : i + 50] for i in range(84, len(candidate), 50)]
    assert recs[2:] == [records[2], records[3], records[5], records[6]]
    assert all(
        r[:12] == records[0][:12] and r[48:] == records[0][48:] for r in recs[:2]
    )

    def body(a, b, c):
        return struct.pack("<9f", *a, *b, *c)

    assert recs[0][12:48] == body(A, M, D)
    assert recs[1][12:48] == body(M, B, D)
    assert (
        report["source_triangle_count"] == 7 and report["candidate_triangle_count"] == 6
    )
    assert (
        report["after"]["zero_area_faces"]
        == report["after"]["non_two_incident_edges"]
        == report["after"]["orientation_imbalanced_edges"]
        == 0
    )


def test_duplicate_vertex_faces_only_and_no_overwrite(tmp_path):
    source, target = tmp_path / "in", tmp_path / "out"
    write(source, [*TETRA, (D, D, A)])
    report = repair(source, target)
    assert report["edits"] == [] and report["candidate_triangle_count"] == 4
    assert report["removed_repeated_face_indices"] == [4]
    old = target.read_bytes()
    for existing in (target, source):
        with pytest.raises(FileExistsError):
            repair(source, existing)
    assert target.read_bytes() == old
    with pytest.raises(ValueError, match="No repeated"):
        repair(target, tmp_path / "nothing")


def test_disconnected_independent_subdivisions_preserve_both_shells(tmp_path):
    shifted = [tuple(tuple(v + 10 for v in point) for point in face) for face in SEAM]
    src, dst = tmp_path / "both", tmp_path / "result"
    write(src, [*SEAM, *shifted])
    report = repair(src, dst)
    assert [
        (r["collinear_face_index"], r["neighbor_face_index"]) for r in report["edits"]
    ] == [(3, 0), (9, 6)]
    assert report["source_triangle_count"] == report["candidate_triangle_count"] == 12


@pytest.mark.parametrize(
    "mode",
    [
        "hole",
        "inverted",
        "multiple_splits",
        "new_duplicate",
        "touching",
        "bounds",
        "truncated",
        "only_repeated",
    ],
)
def test_regenerating_an_unsafe_or_ambiguous_surface_never_publishes(tmp_path, mode):
    src, dst = tmp_path / "original", tmp_path / "result"
    faces = list(SEAM)
    if mode == "hole":
        faces.pop()
    elif mode == "inverted":
        faces[-1] = tuple(reversed(faces[-1]))
    elif mode == "multiple_splits":
        n = (2, 0, 1)
        faces[-1:] = [(D, n, C), (n, B, C), (B, n, D)]
    elif mode == "new_duplicate":
        faces = [(A, B, C), (B, M, C), (M, A, C), (A, M, B)]
    elif mode == "touching":
        mirrored = [tuple(tuple(-v for v in pt) for pt in face) for face in TETRA]
        faces.extend(mirrored)
    elif mode == "bounds":
        faces.append((A, A, (9, 9, 9)))
    elif mode == "only_repeated":
        faces = [(A, A, A)]
    write(src, faces)
    if mode == "truncated":
        src.write_bytes(src.read_bytes()[:-1])
    before = src.read_bytes()
    with pytest.raises(ValueError):
        repair(src, dst)
    assert src.read_bytes() == before and not dst.exists()


def test_near_but_not_collinear_faces_are_preserved(tmp_path):
    src, dst = tmp_path / "source", tmp_path / "copy"
    # Smallest positive binary32 remains distinct on the exact integer lattice.
    off = (M[0], 2.0**-149, 0)
    faces = [tuple(off if p == M else p for p in triangle) for triangle in SEAM]
    records = write(src, [*faces, (A, A, A)])
    report = repair(src, dst)
    assert report["edits"] == []
    assert dst.read_bytes()[84:] == b"".join(records[:-1])
