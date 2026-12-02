import base64
import hashlib
import re
import struct
import zlib

import pytest

from simtrail import dim_projection as projection
from simtrail import dimensional


def fixture(root, *, mirror=False):
    # Intentionally asymmetric right triangle, 4×2×1 in source coordinates.
    sign = -1 if mirror else 1
    vertices = (0, 0, 0, 4 * sign, 0, 0, 0, 2, 1)
    raw = b"projection fixture".ljust(80, b".") + struct.pack(
        "<I12fH", 1, 0, 0, 1, *vertices, 0
    )
    name = "mirrored.stl" if mirror else "original.stl"
    (root / name).write_bytes(raw)
    return {
        "schema": dimensional.PLAN,
        "profile": "test",
        "hardware_revision": "rev",
        "part_id": "bracket <A>",
        "side": "right" if mirror else "left",
        "source": "synthetic",
        "fixture_id": None,
        "fixture_revision": None,
        "instrument_id": None,
        "uncertainty_nm": None,
        "cad": {
            "ref": name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "unit": "mm",
            "axis_scale": None,
        },
        "axes": [
            {
                "axis": "x",
                "basis": "Await approval",
                "lower_nm": None,
                "upper_nm": None,
                "min_setups": 2,
                "measurement_instruction": "Align <datum> to the X face.",
            }
        ],
    }


def masks(page):
    # Decode the actual displayed PNGs without a graphics dependency.
    out = []
    for encoded in re.findall(r'src="data:image/png;base64,([^"]+)"', page):
        data = base64.b64decode(encoded, validate=True)
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        cursor = 8
        payload = b""
        while cursor < len(data):
            size, kind = struct.unpack_from(">I4s", data, cursor)
            block = data[cursor + 8 : cursor + 8 + size]
            assert struct.unpack_from(">I", data, cursor + 8 + size)[0] == zlib.crc32(
                kind + block
            )
            if kind == b"IHDR":
                width, height, depth, fmt, _, _, _ = struct.unpack(">II5B", block)
                assert depth == 8 and fmt == 3
            elif kind == b"IDAT":
                payload += block
            cursor += 12 + size
        raw = zlib.decompress(payload)
        assert len(raw) == height * (width + 1)
        out.append(
            [raw[y * (width + 1) + 1 : (y + 1) * (width + 1)] for y in range(height)]
        )
    assert len(out) == 3
    return out


def extent(image):
    points = [
        (x, y) for y, row in enumerate(image) for x, v in enumerate(row) if v == 1
    ]
    return (
        max(x for x, _ in points) - min(x for x, _ in points),
        max(y for _, y in points) - min(y for _, y in points),
    )


def test_asymmetric_real_triangle_mirrors_and_preserves_scale(tmp_path):
    plan = fixture(tmp_path)
    before = (tmp_path / plan["cad"]["ref"]).read_bytes()
    original = projection.render(plan, evidence_root=tmp_path)
    flipped = projection.render(fixture(tmp_path, mirror=True), evidence_root=tmp_path)
    x, y, z = masks(original)
    mirror_x, mirror_y, mirror_z = masks(flipped)
    assert x == mirror_x and y != mirror_y and z != mirror_z
    assert z[85][38] == 1 and z[85][180] != 1
    assert mirror_z[85][38] != 1 and mirror_z[85][180] == 1
    w, h = extent(z)
    assert abs(w - 2 * h) <= 3
    assert extent(x)[1] == extent(y)[1] and extent(y)[0] == w
    assert (
        len(re.findall(r"<img ", original)) == 3
        and "4 mm" in original
        and "2 mm" in original
    )
    assert "向右 −X" in original and "向上 +Z" in original
    assert plan["cad"]["sha256"] in original and "bracket &lt;A&gt;" in original
    assert "Align &lt;datum&gt;" in original and "<script" not in original
    assert (tmp_path / plan["cad"]["ref"]).read_bytes() == before


def test_declared_units_and_unconfirmed_units(tmp_path):
    plan = fixture(tmp_path)
    plan["cad"]["unit"] = "in"
    assert "101.6 mm" in projection.render(plan, evidence_root=tmp_path)
    plan["cad"]["unit"] = None
    assert "单位待确认" in projection.render(plan, evidence_root=tmp_path)


@pytest.mark.parametrize(
    "error",
    [
        "wrong_sha",
        "outside",
        "truncated",
        "not_finite",
        "too_much_work",
        "zero_size",
        "missing",
    ],
)
def test_invalid_inputs_and_resource_budget(tmp_path, monkeypatch, error):
    plan = fixture(tmp_path)
    cad = plan["cad"]
    source = tmp_path / cad["ref"]
    if error == "wrong_sha":
        cad["sha256"] = "1" * 64
    elif error == "outside":
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "outside.stl").symlink_to(source)
        cad["ref"] = "outside.stl"
        tmp_path = sub
    elif error == "truncated":
        raw = source.read_bytes()[:-1]
        source.write_bytes(raw)
        cad["sha256"] = hashlib.sha256(raw).hexdigest()
    elif error == "missing":
        source.unlink()
    elif error == "too_much_work":
        monkeypatch.setattr(projection, "MAX_SCAN_ROWS", 1)
    else:
        points = [0.0] * 9
        points[4] = float("nan") if error == "not_finite" else 0.0
        raw = source.read_bytes()[:84] + struct.pack("<12fH", 0, 0, 1, *points, 0)
        source.write_bytes(raw)
        cad["sha256"] = hashlib.sha256(raw).hexdigest()
    with pytest.raises((ValueError, OSError)):
        projection.render(plan, evidence_root=tmp_path)
