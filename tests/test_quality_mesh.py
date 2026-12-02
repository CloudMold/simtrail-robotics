import hashlib
import json
import struct

import pytest

from simtrail.quality_mesh import audit, main

O = (0, 0, 0)
X = (1, 0, 0)
Y = (0, 1, 0)
Z = (0, 0, 1)
TETRA = [(O, Y, X), (O, X, Z), (O, Z, Y), (X, Y, Z)]


def stl(path, faces):
    # Distinct bytes in normals and attributes expose any record regeneration/reordering.
    records = [
        struct.pack("<12fH", i, -i, 0.25, *a, *b, *c, i + 1)
        for i, (a, b, c) in enumerate(faces)
    ]
    path.write_bytes(
        b"solid binary audit".ljust(80, b".")
        + struct.pack("<I", len(records))
        + b"".join(records)
    )
    return records


def test_closed_tetrahedron(tmp_path):
    path = tmp_path / "source.stl"
    stl(path, TETRA)
    report = audit(path)
    assert report["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["triangle_count"] == 4 and report["edge_count"] == 6
    assert report["bounds"] == {"min": [0, 0, 0], "max": [1, 1, 1]}
    for key in (
        "zero_area_faces",
        "repeated_vertex_faces",
        "non_two_incident_edges",
        "boundary_edges",
        "nonmanifold_edges",
        "orientation_imbalanced_edges",
    ):
        assert report[key] == 0


def test_winding_hole_and_multi_incidence(tmp_path):
    path = tmp_path / "source.stl"
    stl(path, [(O, X, Y), *TETRA[1:]])
    assert audit(path)["two_incident_orientation_imbalanced_edges"] == 3
    stl(path, TETRA[1:])
    report = audit(path)
    assert report["orientation_imbalanced_edges"] == report["boundary_edges"] == 3
    stl(path, [*TETRA, TETRA[0]])
    report = audit(path)
    assert report["nonmanifold_edges"] == report["non_two_incident_edges"] == 3
    assert report["boundary_edges"] == 0


def test_copy_preserves_exact_record_bytes_in_order_and_winding(tmp_path):
    path, copy = tmp_path / "source.stl", tmp_path / "new.stl"
    faces = [TETRA[0], (O, X, X), ((-0.0, 0, 0), O, Y), (O, X, (2, 0, 0)), *TETRA[1:]]
    records = stl(path, faces)
    before = path.read_bytes()
    report = audit(path, remove_repeated_vertices_to=copy)
    assert path.read_bytes() == before
    assert copy.read_bytes() == before[:80] + struct.pack("<I", 5) + b"".join(
        [records[0], *records[3:]]
    )
    assert report["repeated_vertex_faces"] == 2 and report["zero_area_faces"] == 3
    assert report["copy"]["removed_face_indices_zero_based"] == [1, 2]
    assert report["copy"]["directed_edge_incidences_verified"]
    derivative = audit(copy)
    assert derivative["zero_area_faces"] == 1
    assert derivative["sha256"] == report["copy"]["sha256"]
    for key in (
        "edge_count",
        "boundary_edges",
        "nonmanifold_edges",
        "orientation_imbalanced_edges",
        "retained_records_sha256",
    ):
        assert derivative[key] == report[key]


def test_distinct_exported_coordinates_and_exact_area(tmp_path):
    path = tmp_path / "source.stl"
    tiny, huge = 2.0**-149, 2.0**100
    # Subtracting huge from both endpoints in float64 would erase their separation.
    stl(
        path,
        [
            ((huge, huge, 0), (0, 0, 0), (tiny, 0, 0)),
            (O, (tiny, tiny, 0), (huge, huge, 0)),
        ],
    )
    report = audit(path)
    assert report["zero_area_faces"] == 1
    assert report["repeated_vertex_faces"] == 0


@pytest.mark.parametrize(
    "failure", ["empty", "short", "extra", "header", "nan", "all_removed"]
)
def test_bad_file_never_publishes_copy(tmp_path, failure):
    src, dst = tmp_path / "source", tmp_path / "new"
    stl(src, TETRA)
    if failure == "empty":
        stl(src, [])
    elif failure == "short":
        src.write_bytes(src.read_bytes()[:-1])
    elif failure == "extra":
        src.write_bytes(src.read_bytes() + b"junk")
    elif failure == "header":
        src.write_bytes(b"ascii STL")
    elif failure == "all_removed":
        stl(src, [(O, O, O)])
    else:
        stl(src, [(O, X, (float("nan"), 1, 0))])
    before = src.read_bytes()
    with pytest.raises(ValueError):
        audit(src, remove_repeated_vertices_to=dst)
    assert not dst.exists() and src.read_bytes() == before


def test_destinations_never_overwrite_and_cli_writes_json(tmp_path):
    src, dst, report = (tmp_path / name for name in ("source", "copy", "report"))
    stl(src, TETRA)
    before = src.read_bytes()
    with pytest.raises(FileExistsError):
        audit(src, remove_repeated_vertices_to=src)
    args = [str(src), "--out", str(report), "--remove-repeated-vertices-to", str(dst)]
    main(args)
    assert (
        json.loads(report.read_text())["copy"]["sha256"]
        == hashlib.sha256(before).hexdigest()
    )
    with pytest.raises(SystemExit):
        main(args)
    with pytest.raises(SystemExit):
        main(
            [
                str(src),
                "--out",
                str(tmp_path / "one"),
                "--remove-repeated-vertices-to",
                str(tmp_path / "one"),
            ]
        )
    assert src.read_bytes() == dst.read_bytes() == before


def test_unfiltered_facets_count_self_loops_and_repeated_traversals(tmp_path):
    path, copy = tmp_path / "original", tmp_path / "derivative"
    stl(path, [*TETRA, (O, X, X)])
    report = audit(path, remove_repeated_vertices_to=copy)
    raw, no_loops = report["raw_edges"], report["raw_edges_without_self_loops"]
    assert raw["self_loop_edges"] == raw["self_loop_traversals"] == 1
    assert raw["boundary_edges"] == raw["nonmanifold_edges"] == 1
    assert (
        raw["non_two_incident_edges"] == 2 and raw["orientation_imbalanced_edges"] == 1
    )
    assert (
        no_loops["non_two_incident_edges"] == 1
        and no_loops["orientation_imbalanced_edges"] == 0
    )
    assert (
        report["non_two_incident_edges"] == report["orientation_imbalanced_edges"] == 0
    )
    after = audit(copy)
    assert (
        after["raw_edges"]["non_two_incident_edges"]
        == after["raw_edges"]["self_loop_edges"]
        == 0
    )
