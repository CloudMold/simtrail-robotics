"""Generate two fictional molded parts and review their neutral cross-sections."""

import argparse
import hashlib
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

from simtrail.mesh_section import compare
from simtrail.mesh_section_report import render


def write_block(path, x_at_z, y_min, y_max, width):
    vertices = []
    for z in (0, 8):
        x = x_at_z(z)
        vertices.extend(
            ((x, y_min, z), (x + width, y_min, z), (x + width, y_max, z), (x, y_max, z))
        )
    faces = (
        (0, 2, 1),
        (0, 3, 2),
        (4, 5, 6),
        (4, 6, 7),
        (0, 1, 5),
        (0, 5, 4),
        (1, 2, 6),
        (1, 6, 5),
        (2, 3, 7),
        (2, 7, 6),
        (3, 0, 4),
        (3, 4, 7),
    )
    raw = bytearray(
        b"Fictional section inspection example".ljust(80, b"\0")
        + struct.pack("<I", len(faces))
    )
    for face in faces:
        coords = [v for i in face for v in vertices[i]]
        raw.extend(struct.pack("<12fH", 0, 0, 0, *coords, 0))
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def build(root):
    a, b = root / "carrier.stl", root / "inclined-tab.stl"
    ah = write_block(a, lambda z: 0, 0, 4, 4)
    bh = write_block(b, lambda z: 5 + z / 2, 1, 3, 2)
    results = {}
    for name, height in (("near-base", "2"), ("near-top", "6"), ("on-end-face", "0")):
        r = compare(
            a,
            b,
            left_sha256=ah,
            right_sha256=bh,
            z=height,
            unit="mm",
            include_segments=True,
        )
        (root / (name + ".html")).write_text(
            render(r, left_label="Carrier", right_label="Inclined tab"),
            encoding="utf-8",
        )
        r.pop("sections")
        (root / (name + ".json")).write_text(
            json.dumps(r, indent=2) + "\n", encoding="utf-8"
        )
        results[name] = (r["status"], r["distance"])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    out = parser.parse_args().directory.absolute()
    if out.exists() or out.is_symlink():
        parser.error("Choose a new output directory.")
    with TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / "example"
        staged.mkdir()
        results = build(staged)
        staged.rename(out)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
