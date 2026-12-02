"""Create, repair and independently verify a small synthetic binary STL seam."""

import argparse
import json
import math
import struct
from collections import Counter
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from simtrail import quality_mesh

# Five original corners form a triangular bipyramid. Mint lies on Iris–Onyx.
POINTS = {
    "Iris": (-7, -3, 2),
    "Mint": (-1, -3, 2),
    "Onyx": (11, -3, 2),
    "Ridge": (1, 2, 12),
    "Keel": (1, 2, -5),
    "Rear": (4, 9, 2),
}
NAMES = {p: name for name, p in POINTS.items()}
SOURCE_FACES = [
    ("Iris", "Onyx", "Ridge"),
    ("Onyx", "Rear", "Ridge"),
    ("Rear", "Iris", "Ridge"),
    ("Onyx", "Mint", "Keel"),
    ("Mint", "Iris", "Keel"),
    ("Rear", "Onyx", "Keel"),
    ("Iris", "Rear", "Keel"),
    ("Iris", "Mint", "Onyx"),
]
LOCAL = set(POINTS) - {"Rear"}


def record(names):
    a, b, c = (POINTS[k] for k in names)
    u = tuple(y - x for x, y in zip(a, b))
    v = tuple(y - x for x, y in zip(a, c))
    normal = (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )
    length = math.hypot(*normal)
    normal = tuple(x / length for x in normal) if length else (0, 0, 0)
    return quality_mesh.TRIANGLE.pack(*normal, *a, *b, *c, 0)


def save_stl(path, records):
    prefix = b"SimTrail fictional bipyramid"
    path.write_bytes(
        prefix.ljust(80, b"\0") + struct.pack("<I", len(records)) + b"".join(records)
    )


def load_faces(path):
    raw = path.read_bytes()
    (count,) = struct.unpack_from("<I", raw, 80)
    if len(raw) != 84 + count * quality_mesh.TRIANGLE.size:
        raise ValueError("Fixture STL has an inconsistent triangle count.")
    faces = []
    for index in range(count):
        fields = quality_mesh.TRIANGLE.unpack_from(
            raw, 84 + index * quality_mesh.TRIANGLE.size
        )
        coords = tuple(tuple(fields[i : i + 3]) for i in (3, 6, 9))
        faces.append(tuple(NAMES[p] for p in coords))
    return faces


def projection(name):
    # Orthographic X–Z projection, with identical axis scale for all panels.
    x, _, z = POINTS[name]
    return 26 + (x + 7) * 12, 20 + (12 - z) * 12


def xy(name):
    x, z = projection(name)
    return f"{x},{z}"


def panel(path, title, caption, audit):
    faces = load_faces(path)
    local = [(i, f) for i, f in enumerate(faces) if set(f) <= LOCAL]
    edges = Counter(
        tuple(sorted((a, b))) for f in faces for a, b in zip(f, (*f[1:], f[0]))
    )
    single = sorted(edge for edge, n in edges.items() if n == 1)
    shapes = []
    labels = []
    face_rows = []
    for i, face in local:
        if set(face) == {"Iris", "Mint", "Onyx"}:
            shapes.append(
                f'<line class="zero" x1="{projection("Iris")[0]}" y1="{projection("Iris")[1]}" x2="{projection("Onyx")[0]}" y2="{projection("Onyx")[1]}"/>'
            )
        else:
            color = "upper" if "Ridge" in face else "lower"
            shapes.append(
                f'<polygon class="{color}" points="{" ".join(xy(n) for n in face)}"/>'
            )
            x = sum(projection(p)[0] for p in face) / 3
            y = sum(projection(p)[1] for p in face) / 3
            labels.append(f'<text class="face" x="{x:.1f}" y="{y:.1f}">f{i}</text>')
        face_rows.append(f"<li><code>f{i}</code> {' → '.join(face)}</li>")
    for a, b in single:
        x1, y1 = projection(a)
        x2, y2 = projection(b)
        shapes.append(f'<line class="open" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}"/>')
    for name in ("Iris", "Mint", "Onyx", "Ridge", "Keel"):
        x, y = projection(name)
        dy = {"Ridge": -7, "Keel": 16, "Iris": 16, "Onyx": 16, "Mint": 16}[name]
        labels.append(
            f'<circle cx="{x}" cy="{y}" r="3"/><text x="{x}" y="{y + dy}">{name}</text>'
        )
    summary = f"{audit['triangle_count']} faces · {audit['zero_area_faces']} zero-area · {audit['boundary_edges']} boundary"
    boundary = ", ".join("–".join(edge) for edge in single) or "∅"
    return f"""<section><h2>{title}</h2><p class="counts">{summary}</p>
<svg viewBox="0 0 270 251" role="img" aria-label="{escape(title)}: X–Z projection of the seam">{"".join(shapes + labels)}</svg>
<p>{caption}</p><p>边界边 / Boundary edges: <code>{boundary}</code></p>
<details><summary>局部三角面顶点 / Local face vertices</summary><ol>{"".join(face_rows)}</ol></details></section>"""


def as_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def build(directory):
    from simtrail.mesh_repair import repair
    from simtrail.mesh_repair_verify import verify_repair

    source = directory / "source.stl"
    naive = directory / "delete-only.stl"
    fixed = directory / "repaired.stl"
    manifest_path = directory / "repair.json"
    records = [record(f) for f in SOURCE_FACES]
    save_stl(source, records)
    save_stl(naive, records[:-1])
    manifest = repair(source, fixed)
    as_json(manifest_path, manifest)
    verified = verify_repair(source, fixed, manifest_path)
    as_json(directory / "verification.json", verified)
    audits = {p.name: quality_mesh.audit(p) for p in (source, naive, fixed)}
    as_json(directory / "audits.json", audits)
    panels = [
        panel(
            source,
            "原始 / Original",
            "上面使用整条长边；下面使用两段短边。三点共线的面沿接缝连接这两种划分。 / A flat, zero-area face joins the full edge above to two shorter edges below.",
            audits[source.name],
        ),
        panel(
            naive,
            "直接删除 / Delete only",
            "删掉共线面后，一条长边与两条短边各只被一个面使用。它们在画面上重叠。 / Removing the zero-area face leaves three singly incident edges along the same line.",
            audits[naive.name],
        ),
        panel(
            fixed,
            "局部重剖分 / Retriangulate",
            "在上面的三角面加入同一中间点。上下两侧现在共享同样的两段边。 / Splitting the upper triangle at Mint gives both sides identical edge segments.",
            audits[fixed.name],
        ),
    ]
    coords = "".join(
        f"<tr><th scope='row'>{name}</th><td>{', '.join(map(str, p))}</td></tr>"
        for name, p in POINTS.items()
    )
    layout = Template(
        Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    )
    html = layout.substitute(
        panels="".join(panels),
        coords=coords,
        status=escape(verified["status"]),
        unchanged=verified["unchanged_records"],
        children=verified["verified_child_faces"],
        source=escape(verified["source_sha256"]),
        candidate=escape(verified["candidate_sha256"]),
    )
    (directory / "example.html").write_text(html, encoding="utf-8")
    return {
        "status": verified["status"],
        "scope": verified["scope"],
        "output": "example.html",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="New or empty directory for the STL, reports and HTML diagram.",
    )
    output = parser.parse_args().directory.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=output.parent) as tmp:
        working = Path(tmp) / "mesh"
        working.mkdir()
        result = build(working)
        working.replace(output)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
