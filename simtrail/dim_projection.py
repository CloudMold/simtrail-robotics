"""Print three orthographic silhouettes of the exact STL named by a dimensional plan."""

import base64
import hashlib
import html
import math
import struct
import zlib
from fractions import Fraction
from pathlib import Path

from . import dimensional
from .quality_evidence import _pinned_attachment
from .quality_mesh import COUNT, TRIANGLE

SIZE = 224
PAD = 14
MAX_FACES = 1_000_000
MAX_SCAN_ROWS = 8_000_000
# Camera on positive axis, screen-right axis and sign, screen-up axis.
VIEWS = (("X", 1, 1, 2), ("Y", 0, -1, 2), ("Z", 0, 1, 1))
NAMES = "XYZ"


def _records(raw):
    return TRIANGLE.iter_unpack(memoryview(raw)[84:])


def _load(plan, root):
    with _pinned_attachment(root, plan["cad"]["ref"]) as (stream, size):
        if not 84 + TRIANGLE.size <= size <= 84 + MAX_FACES * TRIANGLE.size:
            raise ValueError(
                "Guide requires a nonempty binary STL of at most one million faces."
            )
        raw = stream.read(size + 1)
    if len(raw) != size or 84 + COUNT.unpack_from(raw, 80)[0] * TRIANGLE.size != size:
        raise ValueError("Invalid binary STL face count or length.")
    if hashlib.sha256(raw).hexdigest() != plan["cad"]["sha256"]:
        raise ValueError("STL does not match the selected design revision.")
    low, high = [math.inf] * 3, [-math.inf] * 3
    for record in _records(raw):
        for axis in range(3):
            column = record[3 + axis : 12 : 3]
            if not all(map(math.isfinite, column)):
                raise ValueError("Invalid nonfinite STL vertex.")
            low[axis] = min(low[axis], *column)
            high[axis] = max(high[axis], *column)
    return raw, low, high


def _project(raw, low, high):
    spans = [b - a for a, b in zip(low, high)]
    longest = max(spans)
    if not longest:
        raise ValueError(
            "All STL vertices coincide. A part orientation cannot be identified."
        )
    scale = (SIZE - 2 * PAD - 1) / longest
    centers = [(a + b) / 2 for a, b in zip(low, high)]
    mid = (SIZE - 1) / 2
    # Integer bitsets merge the rasterized triangle rows without storing individual faces.
    masks = [[0] * SIZE for _ in VIEWS]
    budget = MAX_SCAN_ROWS
    for record in _records(raw):
        pixel = [
            tuple((record[start + i] - centers[i]) * scale for i in range(3))
            for start in (3, 6, 9)
        ]
        for image, (_, right, sign, up) in zip(masks, VIEWS):
            points = [(mid + p[right] * sign, mid - p[up]) for p in pixel]
            first = math.floor(min(v for _, v in points))
            last = math.floor(max(v for _, v in points))
            budget -= last - first + 1
            if budget < 0:
                raise ValueError("Projection exceeds the triangle scanline work limit.")
            edges = []
            for (x0, y0), (x1, y1) in zip(points, (points[1], points[2], points[0])):
                if y0 > y1:
                    x0, y0, x1, y1 = x1, y1, x0, y0
                slope = (x1 - x0) / (y1 - y0) if y1 != y0 else None
                edges.append((x0, y0, x1, y1, slope))
            for y in range(first, last + 1):
                # The x extremes of the triangle clipped to this pixel-high strip
                # lie at its vertices or intersections with the strip's horizontal edges.
                xs = []
                for x0, y0, x1, y1, slope in edges:
                    if y1 < y or y0 > y + 1:
                        continue
                    if slope is None:
                        xs.extend((x0, x1))
                    else:
                        xs.extend(
                            (
                                x0 + (max(y, y0) - y0) * slope,
                                x0 + (min(y + 1, y1) - y0) * slope,
                            )
                        )
                if xs:
                    left = max(0, math.floor(min(xs)))
                    rightmost = min(SIZE - 1, math.floor(max(xs)))
                    image[y] |= ((1 << (rightmost - left + 1)) - 1) << left
    return masks


def _chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def _png(mask):
    # Palette entries: nearly white paper, dark contour, and a light bounding guide.
    left = min((row & -row).bit_length() - 1 for row in mask if row)
    right = max(row.bit_length() - 1 for row in mask)
    top = next(i for i, row in enumerate(mask) if row)
    bottom = SIZE - 1 - next(i for i, row in enumerate(reversed(mask)) if row)
    raster = bytearray()
    for y, row in enumerate(mask):
        raster.append(0)
        for x in range(SIZE):
            guide = (
                x in (left, right)
                and top <= y <= bottom
                and y % 4 < 2
                or y in (top, bottom)
                and left <= x <= right
                and x % 4 < 2
            )
            raster.append(1 if row & (1 << x) else 2 if guide else 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">2I5B", SIZE, SIZE, 8, 3, 0, 0, 0))
        + _chunk(b"PLTE", bytes.fromhex("fafbfc 253847 9aabb4"))
        + _chunk(b"IDAT", zlib.compress(raster))
        + _chunk(b"IEND", b"")
    )


def _mm(nm):
    whole, remainder = divmod(nm, 1_000_000)
    return (f"{whole}.{remainder:06d}".rstrip("0").rstrip(".")) + " mm"


def render(plan, *, evidence_root):
    """Verify and read the selected part locally, then return a self-contained guide."""
    plan = dimensional.validate_plan(plan)
    root = Path(evidence_root).resolve(strict=True)
    raw, low, high = _load(plan, root)
    views = _project(raw, low, high)
    esc = html.escape
    figures = []
    for (axis, h, sign, v), mask in zip(VIEWS, views):
        haxis, vaxis = NAMES[h], NAMES[v]
        left, right = (
            (f"{haxis} min", f"{haxis} max")
            if sign > 0
            else (f"{haxis} max", f"{haxis} min")
        )
        direction = ("+" if sign > 0 else "−") + haxis
        uri = base64.b64encode(_png(mask)).decode("ascii")
        figures.append(
            f"<figure><h2>沿 {axis} 轴观察</h2><p>从 +{axis} 看向 −{axis} · 向右 {direction} · 向上 +{vaxis}</p>"
            f'<div class="view"><span>{vaxis} max ↑</span><div><b>{left}</b>'
            f'<img alt="{axis} 轴视图：左端 {left}，右端 {right}，上端 {vaxis} max" src="data:image/png;base64,{uri}">'
            f"<b>{right}</b></div><span>↓ {vaxis} min</span></div></figure>"
        )
    cad = plan["cad"]
    table = []
    for i, axis in enumerate(NAMES):
        extent = Fraction(high[i]) - Fraction(low[i])
        original = f"{float(extent):.9g}"
        converted = (
            _mm(round(extent * dimensional.UNITS[cad["unit"]]))
            if cad["unit"]
            else "单位待确认"
        )
        table.append(
            f"<tr><th>{axis}</th><td>{low[i]:.9g}</td><td>{high[i]:.9g}</td><td>{original}</td><td>{converted}</td></tr>"
        )
    instructions = []
    for rule in plan["axes"]:
        note = esc(
            rule.get(
                "measurement_instruction",
                "等待确认该轴的基准面、接触点和重新摆位方法。",
            )
        )
        instructions.append(
            f"<li><strong>{rule['axis'].upper()} 轴</strong> {note}</li>"
        )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>首件识别 · {esc(plan["part_id"])}</title><style>
*{{box-sizing:border-box}} body{{max-width:1200px;margin:2rem auto;padding:0 1.25rem;color:#172630;background:white;font:15px/1.5 system-ui,sans-serif}} h1{{font-size:1.6rem}} h2{{font-size:1.05rem}} .figures{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1rem}} figure{{margin:0;border:1px solid #9aa7ad;padding:.6rem;text-align:center;break-inside:avoid}} figure p{{font-size:.8rem}} .view span,.view b{{font:600 12px/1.3 monospace}} .view div{{display:grid;grid-template-columns:3.3em 1fr 3.3em;align-items:center}} .view img{{width:100%;height:auto}} table{{border-collapse:collapse;width:100%}} th,td{{border-bottom:1px solid #ccd3d7;text-align:left;padding:.35rem}} code{{overflow-wrap:anywhere}} @media(max-width:740px){{.figures{{grid-template-columns:1fr}}}} @media print{{@page{{size:A4 landscape;margin:8mm}}body{{margin:0;padding:0;font-size:10pt}}.figures{{grid-template-columns:repeat(3,minmax(0,1fr))}}figure img{{max-height:43mm;object-fit:contain}}h2,h1,p{{margin:.35em 0}}}}
</style><main><h1>{esc(plan["part_id"])} · {esc(plan["side"])} · 首件识别图</h1>
<p>硬件版本 {esc(plan["hardware_revision"])} · 文件 <code>{esc(cad["ref"])}</code><br>SHA-256 <code>{cad["sha256"]}</code></p>
<div class="figures">{"".join(figures)}</div><p>三张正交设计视图使用同一模型单位比例。深色表示三角面投影覆盖的区域；虚线标出该视图轮廓的最小与最大坐标。打印与屏幕缩放会改变图上长度。</p>
<h2>设计文件的外包络</h2><p>声明的 STL 坐标单位为 {esc(cad["unit"] or "待确认")}。坐标与文件跨度以最多九位有效数字显示，毫米跨度从导出顶点换算并舍入到最近纳米。</p>
<table><thead><tr><th>轴</th><th>最小端坐标</th><th>最大端坐标</th><th>文件跨度</th><th>设计跨度</th></tr></thead><tbody>{"".join(table)}</tbody></table>
<h2>现场摆位</h2><ul>{"".join(instructions)}</ul><p>请按已批准的夹持和接触规程摆放实物及量具。判定公差时使用批准的绝对上下限、量具校准和独立摆位的实测记录。图中轮廓仅供识别设计方向。</p></main></html>"""
