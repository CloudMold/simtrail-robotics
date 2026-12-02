import hashlib
import math
import re
import struct
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import pytest

from simtrail import mesh_section
from simtrail.mesh_section_report import render
from simtrail.quality_mesh import TRIANGLE


def prism(path, polygon):
    """Closed, off-origin convex prism, with two triangles per side wall."""
    low = [(x, y, -2) for x, y in polygon]
    high = [(x, y, 6) for x, y in polygon]
    faces = []
    for i in range(1, len(low) - 1):
        faces.extend(((low[0], low[i + 1], low[i]), (high[0], high[i], high[i + 1])))
    for i in range(len(low)):
        j = (i + 1) % len(low)
        faces.extend(((low[i], low[j], high[j]), (high[j], high[i], low[i])))
    raw = (
        b"asymmetric report fixture".ljust(80, b"\0")
        + struct.pack("<I", len(faces))
        + b"".join(TRIANGLE.pack(0, 0, 0, *a, *b, *c, 0) for a, b, c in faces)
    )
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def fixture(root, *, z="0.5", include=True):
    a = root / "left.stl"
    b = root / "right.stl"
    left = prism(a, [(-5, -2), (3, -2), (-1, 2), (-5, 3)])
    right = prism(b, [(2, 1), (6, 3), (3, 4)])
    return mesh_section.compare(
        a,
        b,
        left_sha256=left,
        right_sha256=right,
        z=z,
        unit="mm",
        include_segments=include,
    )


def figures(html):
    return [
        ET.fromstring(s) for s in re.findall(r"<svg\b[^>]*>.*?</svg>", html, re.DOTALL)
    ]


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        assert not set(dict(attrs)) & {"src", "href", "onerror"}


def test_off_origin_asymmetric_prisms_keep_upward_y_and_equal_xy_scale(tmp_path):
    report = fixture(tmp_path)
    assert report["closest"]["left"]["point"][:2] == [1.0, 0.0]
    assert report["closest"]["right"]["point"][:2] == [2.0, 1.0]
    assert report["distance"] == pytest.approx(math.sqrt(2))
    html = render(report, left_label="Cut <i> & sample", right_label="Other")
    assert "Cut &lt;i&gt; &amp; sample" in html and "Cut <i>" not in html
    assert "Z = 0.5 mm" in html and "1/2" in html and "实体净空" in html
    assert not set(Page(html).tags) & {"img", "script", "iframe", "link", "form"}
    scales = []
    for plot in figures(html):
        p = plot.find(".//circle[@class='marker left']")
        q = plot.find(".//rect[@class='marker right']")
        dx = float(q.attrib["x"]) + float(q.attrib["width"]) / 2 - float(p.attrib["cx"])
        dy = (
            float(q.attrib["y"]) + float(q.attrib["height"]) / 2 - float(p.attrib["cy"])
        )
        assert dx > 0 and dy < 0
        assert dx == pytest.approx(-dy, abs=0.002)
        scales.append(dx)
        for side in ("left", "right"):
            paths = plot.findall(f".//path[@class='cut {side} selected']")
            assert {int(n.attrib["data-face"]) for n in paths} == set(
                report["closest"][side]["support_face_indices"]
            )
        assert "+Y" in "".join(plot.itertext()) and "+X" in "".join(plot.itertext())
    assert len(scales) == 2 and scales[1] > scales[0] * 1.5


def test_inconclusive_is_explained_without_inventing_closest_points(tmp_path):
    html = render(fixture(tmp_path, z="6"))
    assert "证据不足" in html and "共面" in html
    assert "最近点与源面" in html and "没有确认最近点和距离" in html
    assert "局部视图" not in html and 'class="marker left"' not in html
    empty = render(fixture(tmp_path, z="8"))
    assert "该高度没有可绘制" in empty and not figures(empty)
    no_drawing = render(fixture(tmp_path, include=False))
    assert "没有截线坐标" in no_drawing and not figures(no_drawing)
    assert "SHA-256" in no_drawing and "@media print" in no_drawing


def test_identical_section_shows_coincident_witness_and_overlap_endpoint(tmp_path):
    path = tmp_path / "shared.stl"
    sha = prism(path, [(-4, -2), (3, -1), (1, 5)])
    report = mesh_section.compare(
        path, path, left_sha256=sha, right_sha256=sha, z="0.5", include_segments=True
    )
    assert report["relation"] == "OVERLAPPING"
    html = render(report)
    assert "重叠区间另一端" in html and ", ".join(report["overlap_end_exact"]) in html
    assert "A · A" not in html and "B · B" not in html
    for plot in figures(html):
        a = plot.find(".//circle[@class='marker left']")
        b = plot.find(".//rect[@class='marker right']")
        assert float(a.attrib["cx"]) == pytest.approx(
            float(b.attrib["x"]) + 3, abs=0.002
        )
        assert float(a.attrib["cy"]) == pytest.approx(
            float(b.attrib["y"]) + 3, abs=0.002
        )


def test_exhausted_face_budget_does_not_display_unevaluated_counts_as_zero(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(mesh_section, "MAX_CUT_FACES", 1)
    report = fixture(tmp_path)
    assert report["left"]["counts_complete"] is False
    html = render(report)
    assert "证据不足" in html and "超过处理上限" in html and "未计数" in html
    assert "0 / 0" not in html and "None" not in html
