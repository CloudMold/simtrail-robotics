import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

from simtrail import quality_mesh
from simtrail.mesh_repair_verify import verify_repair

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mesh-repair"


class Figure(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.closed_shapes = []
        self.text = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "polygon":
            self.closed_shapes.append(dict(attrs)["points"])

    def handle_data(self, data):
        self.text.append(data)


def test_public_example_repairs_artificial_seam_and_draws_actual_faces(tmp_path):
    folder = tmp_path / "artifacts"
    cmd = [sys.executable, str(EXAMPLE / "generate.py"), str(folder)]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout)["status"] == "VERIFIED"
    manifest = json.loads((folder / "repair.json").read_text())
    assert len(manifest["edits"]) == 1
    edit = manifest["edits"][0]
    assert edit["neighbor_face_index"] == 0 and edit["collinear_face_index"] == 7
    assert edit["middle_vertex"] == [-1, -3, 2]
    naive = quality_mesh.audit(folder / "delete-only.stl")
    assert (
        naive["zero_area_faces"],
        naive["boundary_edges"],
        naive["orientation_imbalanced_edges"],
    ) == (0, 3, 3)
    proof = verify_repair(
        folder / "source.stl", folder / "repaired.stl", folder / "repair.json"
    )
    assert proof == json.loads((folder / "verification.json").read_text())
    assert proof["verified_child_faces"] == 2 and proof["unchanged_records"] == 6
    output = (folder / "example.html").read_text()
    assert output == (EXAMPLE / "example.html").read_text()
    figure = Figure(output)
    assert figure.tags.count("svg") == 3 and len(figure.closed_shapes) == 10
    assert not set(figure.tags).intersection({"script", "iframe", "img", "link"})
    text = "".join(figure.text)
    assert all(edge in text for edge in ("Iris–Mint", "Mint–Onyx", "Iris–Onyx"))
    assert "Iris → Mint → Onyx" in text
    assert "7 faces · 0 zero-area · 3 boundary" in text
    assert "8 faces · 0 zero-area · 0 boundary" in text
    assert proof["source_sha256"] in text and proof["candidate_sha256"] in text

    before = (folder / "source.stl").read_bytes()
    rerun = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert rerun.returncode != 0 and "new or empty" in rerun.stderr
    assert (folder / "source.stl").read_bytes() == before
