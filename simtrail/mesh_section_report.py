"""Draw exported XY section lines without inferring material, fit or motion."""

import math
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from pathlib import Path
from string import Template

from .mesh_section import REPORT

SX, SY, W, H = 20, 15, 480, 290
SOURCES = ("left", "right")
RELATIONS = {
    "SEPARATED": "截线边界分离",
    "CROSSING": "截线相交",
    "TOUCHING": "截线接触",
    "OVERLAPPING": "部分截线共线重叠",
}
REASONS = {
    "exact_section": "已取得截线",
    "section_unavailable": "至少一侧没有可用于比较的完整截线。",
    "no_intersection": "该高度未截到有效三角面。",
    "coplanar_surface_on_plane": "截面与非退化三角面共面，无法用现有线段表达完整截集。",
    "uncovered_degenerate_geometry": "平面截到退化面，无法证实其截集完全包含在有效截线中。",
    "section_face_limit": "此高度候选面超过处理上限。",
    "redundancy_check_limit": "在计算预算内未完成退化几何覆盖核对。",
    "comparison_budget_exceeded": "该截面的最近点搜索超过计算预算。",
}


def _fmt(n):
    if n == 0:
        return "0"
    return format(n, ".9g")


@dataclass(frozen=True)
class View:
    cx: float
    cy: float
    width: float

    def point(self, p):
        return SX + W / 2 + (p[0] - self.cx) * W / self.width, SY + H / 2 - (
            p[1] - self.cy
        ) * W / self.width


def _extent(points):
    x0 = min(p[0] for p in points)
    x1 = max(p[0] for p in points)
    y0 = min(p[1] for p in points)
    y1 = max(p[1] for p in points)
    return (x0 + (x1 - x0) / 2, y0 + (y1 - y0) / 2, max(x1 - x0, (y1 - y0) * W / H))


def _vertices(sections):
    for side in SOURCES:
        for segment in sections[side]["segments"]:
            yield segment["a"]
            yield segment["b"]
        for point in sections[side]["points"]:
            yield point["point"]


def _clip(view, a, b):
    """Clip projected segments to the drawing rectangle before serializing SVG."""
    x, y = view.point(a)
    x2, y2 = view.point(b)
    if max(x, x2) < SX or min(x, x2) > SX + W or max(y, y2) < SY or min(y, y2) > SY + H:
        return None
    if (
        SX <= x <= SX + W
        and SX <= x2 <= SX + W
        and SY <= y <= SY + H
        and SY <= y2 <= SY + H
    ):
        return x, y, x2, y2
    dx = x2 - x
    dy = y2 - y
    low = 0.0
    high = 1.0
    for slope, dist in (
        (-dx, x - SX),
        (dx, SX + W - x),
        (-dy, y - SY),
        (dy, SY + H - y),
    ):
        if slope == 0:
            if dist < 0:
                return None
            continue
        t = dist / slope
        if slope < 0:
            low = max(low, t)
        else:
            high = min(high, t)
        if low > high:
            return None
    return (
        min(SX + W, max(SX, x + dx * low)),
        min(SY + H, max(SY, y + dy * low)),
        min(SX + W, max(SX, x + dx * high)),
        min(SY + H, max(SY, y + dy * high)),
    )


def _line(coords):
    x, y, x2, y2 = coords
    return f"M{x:.3f} {y:.3f}L{x2:.3f} {y2:.3f}"


def _geometry(view, section, side, faces):
    cuts = []
    highlights = []
    for segment in section["segments"]:
        clipped = _clip(view, segment["a"], segment["b"])
        if clipped is not None:
            path = _line(clipped)
            cuts.append(path)
            if segment["face_index"] in faces:
                highlights.append((int(segment["face_index"]), path))
    out = []
    if cuts:
        out.append(f'<path class="cut {side}" d="{"".join(cuts)}"/>')
    for face, path in highlights:
        out.append(f'<path class="cut {side} selected" data-face="{face}" d="{path}"/>')
    for point in section["points"]:
        x, y = view.point(point["point"])
        if SX <= x <= SX + W and SY <= y <= SY + H:
            out.append(
                f'<circle class="dot {side}" cx="{x:.3f}" cy="{y:.3f}" r="2.3"><title>f{int(point["face_index"])}</title></circle>'
            )
    return "".join(out)


def _witness(view, closest):
    p, q = (view.point(closest[s]["point"]) for s in SOURCES)
    out = [f'<path class="distance" d="{_line((*p, *q))}"/>']
    for i, (x, y) in enumerate((p, q)):
        side = SOURCES[i]
        if side == "left":
            out.append(
                f'<circle class="marker left" cx="{x:.3f}" cy="{y:.3f}" r="5.5"/>'
            )
        else:
            out.append(
                f'<rect class="marker right" x="{x - 3:.3f}" y="{y - 3:.3f}" width="6" height="6"/>'
            )
        label = ("A", "B")[i] + f" · f{int(closest[side]['face_index'])}"
        tx = min(SX + W - 36, max(SX + 36, x + (16 if i else -16)))
        ty = min(SY + H - 8, max(SY + 12, y + (23 if i else -15)))
        out.append(
            f'<path class="leader" d="{_line((x, y, tx, ty))}"/><text class="tag" x="{tx:.3f}" y="{ty:.3f}">{label}</text>'
        )
    return "".join(out)


def _scale_bar(view, unit):
    target = view.width * 0.23
    power = 10 ** math.floor(math.log10(target))
    if power > target:
        power /= 10
    length = max(v for v in (power, 2 * power, 5 * power, 10 * power) if v <= target)
    end = SX + length * W / view.width
    return f'<path class="axis" d="M{SX} 324H{end:.3f}M{SX} 321v6M{end:.3f} 321v6"/><text x="{end + 5:.3f}" y="328">{_fmt(length)} {escape(unit)}</text>'


def _figure(report, view, title, unit, closest, panel):
    cuts = "".join(
        _geometry(
            view,
            report["sections"][s],
            s,
            set(closest[s].get("support_face_indices", [closest[s]["face_index"]]))
            if closest
            else set(),
        )
        for s in SOURCES
    )
    witnesses = _witness(view, closest) if closest else ""
    return f'''<figure><figcaption><strong>{title}</strong></figcaption>
<svg viewBox="0 0 520 342" role="img" aria-label="{title}，+X 向右，+Y 向上，XY 等比例">
<defs><clipPath id="clip-{panel}"><rect x="{SX}" y="{SY}" width="{W}" height="{H}"/></clipPath></defs>
<rect class="frame" x="{SX}" y="{SY}" width="{W}" height="{H}"/>
<g clip-path="url(#clip-{panel})">{cuts}{witnesses}</g>
{_scale_bar(view, unit)}
<path class="axis" d="M443 328h34m-5 -3l5 3 -5 3M443 328v-15m-3 5l3 -5 3 5"/>
<text x="480" y="332">+X</text><text x="423" y="317">+Y</text>
</svg><p class="note">视窗中心 (X, Y) = ({_fmt(view.cx)}, {_fmt(view.cy)})，横向跨度 {_fmt(view.width)} {escape(unit)}。</p></figure>'''


def _pictures(report, unit, measured):
    if "sections" not in report:
        return "<p>本报告没有截线坐标。生成对照图时请包含切段数据。</p>"
    points = list(_vertices(report["sections"]))
    if not points:
        return "<p>该高度没有可绘制的有效截线或点。</p>"
    closest = report.get("closest") if measured else None
    if closest:
        ends = [closest[s]["point"] for s in SOURCES]
        points.extend(ends)
    cx, cy, extent = _extent(points)
    full = View(
        cx,
        cy,
        extent * 1.10 if extent else max(1.0, math.ulp(cx) * 64, math.ulp(cy) * 64),
    )
    html = _figure(
        report,
        full,
        "完整截面视图" if measured else "可用截线预览（待证）",
        unit,
        closest,
        "full",
    )
    if not closest:
        return '<div class="plots single">' + html + "</div>"
    x, y, span = _extent(ends)
    minimum = max(math.ulp(x), math.ulp(y)) * 8
    wanted = span * 2.4 if span else full.width / 8
    zoom = View(x, y, min(full.width, max(wanted, minimum)))
    zoom_title = f"最近点局部视图 · 相对全图 {full.width / zoom.width:.3g}×"
    html += _figure(report, zoom, zoom_title, unit, closest, "zoom")
    if span == 0 and report["distance"] != 0:
        html += "<p>两点在绘图坐标精度下不可区分，距离以数值和精确见证坐标为准。</p>"
    return '<div class="plots">' + html + "</div>"


def render(report, *, left_label="A", right_label="B"):
    """Render sections expressed in a single, common exported coordinate frame."""
    if report.get("schema") != REPORT:
        raise ValueError("Expected a mesh section report.")
    unit = {"model_units": "模型单位", "mm": "mm", "in": "in"}[report["unit"]]
    measured = report["status"] == "MEASURED"
    labels = [str(left_label), str(right_label)]
    sources = []
    witness = []
    for key, letter, label in zip(SOURCES, ("A", "B"), labels):
        data = report[key]
        reason = REASONS.get(data["reason"], data["reason"])
        examples = []
        for field, description in (
            ("coplanar_face_examples", "共面面号"),
            ("uncovered_degenerate_examples", "未覆盖退化面号"),
        ):
            if data.get(field):
                examples.append(
                    f"{description}：{', '.join(str(i) for i in data[field])}"
                )
        name = letter if label == letter else f"{letter} · {label}"
        counts = (
            f"{int(data['segment_count'])} / {int(data['point_count'])}"
            if data.get("segment_count") is not None
            and data.get("point_count") is not None
            else "未计数"
        )
        sources.append(
            f'<tr><th scope="row">{escape(name)}</th><td>{escape(data["name"])}</td><td>{counts}</td><td>{escape(reason)} {escape("；".join(examples))}</td></tr>'
        )
        if measured:
            point = report["closest"][key]
            coords = ", ".join(escape(str(x)) for x in point["point_exact"])
            source_faces = ", ".join(
                "f" + str(int(i))
                for i in point.get("support_face_indices", [point["face_index"]])
            )
            witness.append(
                f"<li><strong>{escape(name)}</strong> · 源面 <code>{source_faces}</code> · (X, Y, Z) = <code>({coords})</code></li>"
            )
    if measured and report.get("overlap_end_exact"):
        coords = ", ".join(escape(str(x)) for x in report["overlap_end_exact"])
        witness.append(f"<li>重叠区间另一端 · (X, Y, Z) = <code>({coords})</code></li>")
    precision = ""
    if measured:
        abbreviated = _fmt(report["distance"])
        prefix = (
            "约 " if Decimal(report["distance_decimal"]) != Decimal(abbreviated) else ""
        )
        decision = f"{RELATIONS[report['relation']]} · 最近边界距离 {prefix}{abbreviated} {escape(unit)}"
        basis = {
            "proper_segment_crossing": "两条线段内部相交",
            "alternating_incident_segments": "交点邻接的线段方向交替",
            "collinear_segment_overlap": "共线线段存在正长度重叠区间",
            "point_contact": "截集在一点接触",
            "closest_segment_points": "截集之间的最近点对",
        }.get(report.get("relation_basis"), "截线几何比较")
        precision = f'<p class="note">{basis}。距离平方（精确值） <code>{escape(str(report["distance_squared_exact"]))}</code> {escape(unit)}²。</p>'
    else:
        decision = "证据不足 · " + escape(
            REASONS.get(report["reason"], report["reason"])
        )
    layout = Template(
        (Path(__file__).with_name("templates") / "mesh-section-report.html").read_text(
            encoding="utf-8"
        )
    )
    return layout.substitute(
        z=escape(_fmt(report["z"])),
        z_exact=escape(report["z_exact"]),
        unit=escape(unit),
        decision=decision,
        precision=precision,
        a=escape("A" if labels[0] == "A" else "A · " + labels[0]),
        b=escape("B" if labels[1] == "B" else "B · " + labels[1]),
        pictures=_pictures(report, unit, measured),
        witness="<ul>" + "".join(witness) + "</ul>"
        if witness
        else "<p>本次没有确认最近点和距离。</p>",
        rows="".join(sources),
        left_sha=escape(report["left"]["sha256"]),
        right_sha=escape(report["right"]["sha256"]),
    )
