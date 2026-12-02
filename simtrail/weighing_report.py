"""Offline operator sheets for a registered static weighing fixture and its readings."""

import hashlib
from decimal import Decimal
from html import escape
from pathlib import Path
from string import Template

from .intake import parse_input
from .quality_evidence import _portable_ref

COLORS = {"PASS": "pass", "FAIL": "fail", "INCONCLUSIVE": "pending"}
REASONS = {
    "missing_phase_reading": (
        "有秤缺少某个阶段的读数。",
        "A scale is missing a phase reading.",
    ),
    "unverified_phase_order": (
        "请核对去皮、加载、卸载三相的原始时间。",
        "Verify the original tare, loading and post-zero timestamps.",
    ),
    "repeated_placement_agreement": (
        "登记的独立摆位判定一致。",
        "The required independent placements agree.",
    ),
    "placement_disagreement_or_missing_evidence": (
        "独立摆位结论不一致或缺证。",
        "Independent setups disagree or lack evidence.",
    ),
    "insufficient_independent_setups": (
        "独立摆位不足。",
        "Too few independent setups.",
    ),
    "issued_worksheet_unverified": (
        "请核对本次下发的空白工作单原件和采集编号。",
        "Check the original issued worksheet and acquisition ID.",
    ),
    "unverified_acquisition": (
        "采集收据或原始秤数据未通过核验。",
        "The acquisition receipt or raw scale export could not be verified.",
    ),
    "unknown_coordinate_uncertainty": (
        "秤位坐标误差待核。",
        "Verify the scale coordinate uncertainty.",
    ),
    "incomplete_unit_or_fixture_identity": (
        "设备或治具的实际身份未确认。",
        "The unit or fixture identity is incomplete.",
    ),
    "unverified_coordinates": (
        "缺少可核验的工装秤位坐标。",
        "The registered scale coordinates could not be verified.",
    ),
    "invalid_footprint": (
        "接触轮廓数据无法核验。",
        "The footprint geometry could not be verified.",
    ),
    "missing_capture": ("尚未采集实物秤读数。", "The scale capture is missing."),
    "missing_zero_recheck": (
        "缺少卸载复零，补录该次原始记录或重新摆位测量。",
        "The post-load zero is missing. Recover the original or measure a new setup.",
    ),
    "missing_or_invalid_force_reading": (
        "加载前空载或加载读数缺失/无效。",
        "The tare or loaded reading is missing or invalid.",
    ),
    "zero_recheck_out_of_range": (
        "复零偏差超过登记限值，核查量具并独立重测。",
        "Post-load drift exceeds the registered limit. Check the scale and repeat the setup.",
    ),
    "negative_net_reaction": (
        "扣皮后出现负支承读数，请检查接触、方向和零点。",
        "A net support reading is negative. Check the contact and tare.",
    ),
    "unverified_support_calibration": (
        "该秤的校准原件未核验。",
        "The scale calibration is unverified.",
    ),
    "unknown_net_force_error": (
        "缺少该秤净载误差界。",
        "The scale has no verified net-load error bound.",
    ),
    "unknown_zero_drift_limit": (
        "复零允许偏差待批准。",
        "The allowed zero drift is unknown.",
    ),
    "unknown_coordinate_error": (
        "秤点坐标误差界待核。",
        "Verify the uncertainty of the scale locations.",
    ),
    "criterion_limits_unknown": (
        "此判据的允许范围尚未确认。",
        "The approved limits are unknown.",
    ),
    "criterion_unapproved": (
        "缺少该判据的批准依据。",
        "Supply the criterion approval.",
    ),
    "outside_limits": (
        "整个不确定范围都在登记限值之外。",
        "The bounded result is outside the registered limits.",
    ),
    "uncertainty_overlaps_limit": (
        "不确定范围跨越判定限值。",
        "Measurement uncertainty overlaps a limit.",
    ),
    "measured_footprint_missing": (
        "缺当前摆位的独立实测足底接触域。",
        "Supply the independently measured foot contact boundary for this setup.",
    ),
    "cad_reference_only": (
        "当前轮廓来自 CAD，只能用于设计对照。",
        "This footprint is a CAD reference.",
    ),
    "unverified_measured_footprint": (
        "尚未核实足底接触原件。",
        "Verify the original contact evidence.",
    ),
    "footprint_frame_mismatch": (
        "接触域与秤点坐标系不符，无法叠加。",
        "Footprint and scale coordinates use different frames; overlay is unavailable.",
    ),
    "unknown_footprint_error": (
        "足底轮廓的测量误差待核。",
        "The footprint error bound is unknown.",
    ),
    "projection_unavailable": (
        "现有数据无法定位合力投影。",
        "The resultant projection cannot be located.",
    ),
    "projection_interval_unavailable": (
        "现有证据无法确定投影的保守范围。",
        "Evidence does not bound the projection.",
    ),
    "metric_interval_unavailable": (
        "此判据缺可核验的不确定范围。",
        "There is no verified interval for this criterion.",
    ),
    "unverified_rigid_platform": ("刚性支承条件待核。", "Verify the rigid platform."),
    "unverified_level": ("台板调平条件待核。", "Verify that the platform is level."),
    "unverified_static": (
        "未确认读数时处于静止状态。",
        "Verify that the unit was static during measurement.",
    ),
    "unverified_no_external_load": (
        "无法排除外部支承或牵拉。",
        "Verify the absence of other supports or external loads.",
    ),
    "unverified_phase_sequence": (
        "空载、加载、卸载复零的相序待核。",
        "Verify the sequence of tare, load and post-load zero.",
    ),
}


def _value(v):
    return "—" if v is None else str(v)


def _decimal(n, places=3):
    if n is None:
        return "—"
    val = Decimal(str(n)).scaleb(-3)
    if isinstance(n, float):
        return format(val, f".{places}f").rstrip("0").rstrip(".") or "0"
    return format(val.normalize(), "f")


def _interval(bounds):
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return "—"
    return " … ".join(_decimal(v) for v in bounds)


def _facts(rows):
    return (
        '<dl class="facts">'
        + "".join(f"<dt>{escape(k)}</dt><dd>{escape(_value(v))}</dd>" for k, v in rows)
        + "</dl>"
    )


def _table(headers, rows, blank=False):
    cells = []
    for row in rows:
        entries = []
        for label, v in zip(headers, row):
            attrs = (
                f' contenteditable="plaintext-only" aria-label="{escape(label, quote=True)}"'
                if blank and v == ""
                else ""
            )
            entries.append(f"<td{attrs}>{escape(_value(v))}</td>")
        cells.append(
            "<tr"
            + (' class="sheet-row"' if blank else "")
            + ">"
            + "".join(entries)
            + "</tr>"
        )
    cells = "".join(cells)
    return (
        "<table><thead><tr>"
        + "".join(f'<th scope="col">{escape(v)}</th>' for v in headers)
        + "</tr></thead><tbody>"
        + cells
        + "</tbody></table>"
    )


class Page:
    def __init__(self, language):
        if language not in ("zh", "en"):
            raise ValueError("Weighing report language must be zh or en.")
        self.language = language

    def tr(self, zh, en):
        return en if self.language == "en" else zh

    def status(self, status):
        labels = {
            "PASS": self.tr("符合", "Pass"),
            "FAIL": self.tr("异常", "Fail"),
            "INCONCLUSIVE": self.tr("待证", "Inconclusive"),
        }
        return f'<strong class="{COLORS.get(status, "pending")}">{labels.get(status, self.tr("待证", "Inconclusive"))}</strong>'

    def document(self, title, reg, body):
        t = self.tr
        identity = " · ".join(
            escape(self.tr(label, english) + " " + _value(reg.get(k)))
            for k, label, english in (
                ("unit_id", "设备", "Unit"),
                ("run_id", "运行", "Run"),
                ("fixture_id", "治具", "Fixture"),
                ("frame_id", "坐标系", "Frame"),
            )
        )
        layout = Template(
            (Path(__file__).with_name("templates") / "weighing.html").read_text(
                encoding="utf-8"
            )
        )
        return layout.substitute(
            lang=t("zh-CN", "en"),
            title=title,
            unit=escape(_value(reg.get("unit_id"))),
            identity=identity,
            body=body,
        )

    def plot(self, supports, projection=None, footprint=None):
        t = self.tr
        known = [
            (n, s["x_um"], s["y_um"])
            for n, s in enumerate(supports, 1)
            if s.get("x_um") is not None and s.get("y_um") is not None
        ]
        fp = footprint or {}
        vertices = fp.get("vertices_um") or []
        result = projection or {}
        x = result.get("x_um")
        y = result.get("y_um")
        ix = result.get("x_interval_um")
        iy = result.get("y_interval_um")
        pts = [(x, y) for _, x, y in known] + list(vertices)
        if x is not None and y is not None:
            pts.append((x, y))
        if ix and iy:
            pts.extend(((ix[0], iy[0]), (ix[1], iy[1])))
        if not pts:
            return (
                '<p class="note">'
                + t("暂无可画的坐标。", "No registered coordinates to draw.")
                + "</p>"
            )
        xmin = min(p[0] for p in pts)
        xmax = max(p[0] for p in pts)
        ymin = min(p[1] for p in pts)
        ymax = max(p[1] for p in pts)
        scale = min(290 / (xmax - xmin or 1), 166 / (ymax - ymin or 1))

        def xy(p):
            return 180 + ((p[0] - xmin) - (xmax - xmin) / 2) * scale, 103 - (
                (p[1] - ymin) - (ymax - ymin) / 2
            ) * scale

        body = ['<rect x="8" y="6" width="344" height="205" fill="#f4f4e9"/>']
        if vertices:
            shape = " ".join(f"{a:.3f},{b:.3f}" for a, b in map(xy, vertices))
            klass = (
                "foot"
                if fp.get("kind") == "measured"
                and fp.get("observation_verified", fp.get("verified"))
                else "foot reference"
            )
            body.append(f'<polygon class="{klass}" points="{shape}"/>')
        if ix and iy:
            left, top = xy((ix[0], iy[1]))
            right, bottom = xy((ix[1], iy[0]))
            body.append(
                f'<rect class="range" x="{left:.3f}" y="{top:.3f}" width="{right - left:.3f}" height="{bottom - top:.3f}"/>'
            )
        for index, sx, sy in known:
            a, b = xy((sx, sy))
            body.append(
                f'<rect class="sensor" x="{a - 3.5:.3f}" y="{b - 3.5:.3f}" width="7" height="7"/><text class="sensor-label" x="{a + 5:.3f}" y="{b - 4:.3f}">{index}</text>'
            )
        if x is not None and y is not None:
            a, b = xy((x, y))
            body.append(
                f'<path class="cop" d="M{a - 6:.3f} {b:.3f}h12M{a:.3f} {b - 6:.3f}v12"/>'
            )
        body.append(
            '<path stroke="#46594b" fill="none" d="M280 235h30l-4 -3m4 3l-4 3M280 235v-18l-3 4m3 -4l3 4"/><text x="311" y="238">+X</text><text x="260" y="218">+Y</text>'
        )
        legend = [t("■ 编号为秤点", "■ Numbered scale locations")]
        if vertices:
            if fp.get("kind") == "cad-reference":
                legend.append(
                    t("虚线为 CAD 参考轮廓", "Dashed: CAD reference footprint")
                )
            elif fp.get("observation_verified", fp.get("verified")):
                legend.append(
                    t(
                        "绿色边界为独立实测接触域",
                        "Green: independently measured foot contact boundary",
                    )
                )
            else:
                legend.append(
                    t(
                        "虚线为待核实测轮廓",
                        "Dashed: measured outline pending verification",
                    )
                )
        else:
            legend.append(t("足底接触边界待采集", "Foot contact boundary pending"))
        if x is not None and y is not None:
            legend.append(t("＋ 竖向合力投影", "＋ Vertical resultant projection"))
        if ix and iy:
            legend.append(t("色框为 X/Y 保守界", "Shaded box: conservative X/Y bounds"))
        return (
            '<figure><svg viewBox="0 0 360 244" role="img" aria-label="'
            + t(
                "俯视图，横纵同尺，X向右Y向上",
                "Plan view, equal axis scales, X right and Y up",
            )
            + '">'
            + "".join(body)
            + '</svg><figcaption class="caption">'
            + " · ".join(legend)
            + "</figcaption></figure>"
        )

    def worksheet(self, reg, pin=None):
        t = self.tr
        supports = reg["supports"]
        meta = [
            (
                t("机型与修订", "Model / revision"),
                _value(reg.get("model")) + " / " + _value(reg.get("hardware_revision")),
            ),
            (
                t("姿态 / 载荷 / 电池", "Pose / payload / battery"),
                " / ".join(
                    _value(reg.get(k)) for k in ("pose_id", "payload_id", "battery_id")
                ),
            ),
        ]
        if pin:
            meta.append((t("登记文件 SHA-256", "Registration SHA-256"), pin))
        body = (
            '<section class="card">'
            + self.plot(supports)
            + "<div>"
            + _facts(meta)
            + '<p class="note">'
            + t(
                "可直接在空栏键入后打印。固定姿态、载荷和电池，确认全部支承经过批准秤点。接触边界另取同坐标系下的足底原件。",
                "Fill the blank fields locally and print. Confirm the registered pose, payload, battery and load path. Obtain foot contact evidence independently in this coordinate frame.",
            )
            + "</p></div></section>"
        )
        for n in range(1, reg.get("min_setups", 1) + 1):
            labels = [
                t("摆位编号", "Setup ID"),
                t("操作员", "Operator"),
                t("采集时间（含时区）", "Capture time and zone"),
                t("原始秤导出文件", "Original scale export"),
                t("摆位照片", "Setup photo"),
                t("工况原件", "Condition record"),
                t("足底接触原件", "Footprint record"),
            ]
            meta = (
                '<div class="sheet-meta">'
                + "".join(
                    f'<p>{l} <span class="blank" contenteditable="plaintext-only" aria-label="{escape(l, quote=True)}"></span></p>'
                    for l in labels
                )
                + "</div>"
            )
            rows = [
                (
                    f"{i}. {s['id']}",
                    _value((reg.get("instruments") or {}).get(s["id"])),
                    f"{_decimal(s.get('x_um'))}, {_decimal(s.get('y_um'))}",
                    "",
                    "",
                    "",
                )
                for i, s in enumerate(supports, 1)
            ]
            body += (
                f'<section class="sheet-setup"><h2>{t("独立摆位", "Independent setup")} {n}</h2>'
                + meta
                + _table(
                    [
                        t("秤点", "Scale"),
                        t("仪器编号", "Instrument"),
                        "X, Y (mm)",
                        t("加载前空载", "Pre-load tare"),
                        t("加载稳定读数", "Loaded reading"),
                        t("卸载复零", "Post-load zero"),
                    ],
                    rows,
                    True,
                )
                + '<p class="note">'
                + t(
                    "每栏按仪器原样记录数字及单位，保留对应的采样时钟或导出行号。下一摆位须卸载后重新就位、独立采集。空栏代表尚无读数。",
                    "Copy each reading and unit as displayed and retain its sampled clock or original export row. Unload and reposition for each new setup. Leave unmeasured entries blank.",
                )
                + "</p></section>"
            )
        return self.document(
            t("静止称重采集工作单", "Static weighing worksheet"), reg, body
        )


def worksheet(registration, *, language="zh"):
    """Return a blank, local printable field sheet for a validated registration."""
    from . import weighing_evidence

    pin = None
    if isinstance(registration, bytes):
        pin = hashlib.sha256(registration).hexdigest()
        registration = parse_input(registration)
    reg = weighing_evidence.validate_registration(registration)
    return Page(language).worksheet(reg, pin)


def _criterion_name(key):
    return {
        "mass_mg": ("合计净载", "Total net load", "g"),
        "cop_x_um": ("投影 X", "Projection X", "mm"),
        "cop_y_um": ("投影 Y", "Projection Y", "mm"),
        "margin_um": ("接触域边界余量", "Footprint margin", "mm"),
    }[key]


def _issues(page, codes):
    terms = []
    for code in dict.fromkeys(codes):
        terms.append(
            page.tr(*REASONS[code]) if code in REASONS else str(code).replace("_", " ")
        )
    return " · ".join(terms)


def _setup(page, entry):
    t = page.tr
    rep = entry["report"]
    supports = rep.get("supports") or []
    mass = rep.get("mass") or {}
    proj = rep.get("projection") or {}
    foot = rep.get("footprint") or {}
    metrics = [
        (t("合计净载", "Total net load"), _decimal(mass.get("value_mg")) + " g"),
        (t("净载保守界", "Net load bounds"), _interval(mass.get("interval_mg")) + " g"),
        (
            t("竖向合力投影 X, Y", "Vertical resultant X, Y"),
            f"{_decimal(proj.get('x_um'))}, {_decimal(proj.get('y_um'))} mm",
        ),
        (
            t("投影 X 范围", "Projection X bounds"),
            _interval(proj.get("x_interval_um")) + " mm",
        ),
        (
            t("投影 Y 范围", "Projection Y bounds"),
            _interval(proj.get("y_interval_um")) + " mm",
        ),
        (
            t("接触域余量及范围", "Footprint margin and bounds"),
            _decimal(foot.get("margin_um"))
            + " mm · "
            + _interval(foot.get("margin_interval_um"))
            + " mm",
        ),
    ]
    rows = []
    for i, s in enumerate(supports, 1):
        rows.append(
            (
                f"{i}. {s['id']}",
                f"{_decimal(s.get('x_um'))}, {_decimal(s.get('y_um'))}",
                *(
                    _decimal(s.get(k))
                    for k in (
                        "tare_mg",
                        "loaded_mg",
                        "zero_after_mg",
                        "net_mg",
                        "zero_drift_mg",
                    )
                ),
            )
        )
    header = t("本次摆位", "Setup")
    body = (
        f'<section><h2>{header} {escape(_value(entry.get("setup_id")))} · {page.status(rep.get("status"))}</h2><div class="card">'
        + page.plot(
            supports,
            proj,
            foot if foot.get("frame_id") == rep.get("frame_id") else None,
        )
        + "<div>"
        + _facts(metrics)
        + "</div></div>"
    )
    body += _table(
        [
            t("秤点", "Scale"),
            "X, Y (mm)",
            t("加载前空载 g", "Tare g"),
            t("加载 g", "Loaded g"),
            t("卸载复零 g", "Post-zero g"),
            t("扣皮净载 g", "Net g"),
            t("零漂 g", "Zero drift g"),
        ],
        rows,
    )
    if proj.get("x_um") is not None and proj.get("x_interval_um") is None:
        body += (
            '<p class="note">'
            + t(
                "图中十字为名义投影，本次没有经核验的不确定范围。",
                "The cross marks the nominal projection. Its uncertainty bounds are unverified for this setup.",
            )
            + "</p>"
        )
    issues = [*(entry.get("issues") or []), *(rep.get("issues") or [])]
    for s in supports:
        if s.get("issues"):
            body += f'<p class="note">{escape(s["id"])} · {escape(_issues(page, s["issues"]))}</p>'
    for c in rep.get("criteria", {}).values():
        if c["status"] != "PASS" and c.get("reason"):
            issues.append(c["reason"])
    if foot.get("reason") and foot["reason"] != "measured_footprint_and_projection":
        issues.append(foot["reason"])
    if issues:
        body += f'<p class="note">{escape(_issues(page, issues))}</p>'
    attachments = []
    for key, label in (
        ("placement", t("摆位原图", "Setup photo")),
        ("conditions", t("工况记录", "Condition record")),
        ("footprint", t("独立接触原件", "Footprint record")),
    ):
        link = (entry.get("evidence") or {}).get(key) or {}
        if _portable_ref(link.get("ref")):
            attachments.append((label, link["ref"]))
    if attachments:
        body += (
            "<details><summary>"
            + t("本摆位原件", "Setup originals")
            + "</summary>"
            + _facts(attachments)
            + "</details>"
        )
    return body + "</section>"


def _instrument_import(page, imported):
    """Show the operator where the original logger data could be checked."""
    t = page.tr
    body = (
        "<section><h2>" + t("仪器导出复核", "Instrument export verification") + "</h2>"
    )
    body += _facts(
        [
            (t("仪器原始 CSV", "Original instrument CSV"), imported["source"]["ref"]),
            (t("列映射文件", "Column mapping"), imported["mapping"]["ref"]),
        ]
    )
    if imported["status"] != "VERIFIED":
        return (
            body
            + "<p>"
            + t(
                "未能用原件复算并核对归档读数。请检查原始 CSV、列映射和归档文件。",
                "The originals could not confirm the archived readings. Check the original CSV, mapping and archived file.",
            )
            + "</p></section>"
        )
    coverage = imported["coverage"]
    body += _facts(
        [
            (t("原始数据行数", "Source data rows"), coverage["source_records"]),
            (
                t("完整读数 / 应有读数", "Matched / expected readings"),
                f"{coverage['matched']} / {coverage['expected']}",
            ),
        ]
    )
    labels = {
        "missing_source_value": t("原格为空", "Empty source cell"),
        "shared_time_not_corroborated": t(
            "共用采样时刻缺少同步依据",
            "Shared timestamp lacks synchronization evidence",
        ),
        "missing_source_column": t("原表缺少指定列", "Source column missing"),
        "ambiguous_source_column": t("原表列名重复", "Ambiguous source column"),
        "unmapped_source_value": t("原值无对应映射", "Source value has no mapping"),
        "foreign_acquisition_identity": t(
            "原表与登记身份不符", "Source identity differs from registration"
        ),
        "malformed_source_record": t("原表行格式不符", "Malformed source row"),
    }
    locations = [
        (d["source_row"], d["field"], labels.get(d["code"], d["code"]))
        for d in imported["diagnostics"]
        if d["source_row"] is not None
    ]
    if locations:
        body += _table(
            [
                t("CSV 行号", "CSV line"),
                t("字段", "Field"),
                t("需复核的原因", "Reason for review"),
            ],
            locations[:20],
        )
    for group, label in (
        ("missing", t("未找到", "Missing")),
        ("duplicates", t("有重复", "Duplicate")),
        ("incomplete", t("有缺项", "Incomplete")),
    ):
        cells = coverage[group]
        if cells:
            body += "<h3>" + label + f" ({len(cells)})</h3>"
            body += _table(
                [t("摆位", "Setup"), t("阶段", "Phase"), t("秤位", "Support")],
                [(c["setup_id"], c["phase"], c["support_id"]) for c in cells[:20]],
            )
    if (
        len(locations) > 20
        or imported["diagnostics_truncated"]
        or any(len(coverage[k]) > 20 for k in ("missing", "duplicates", "incomplete"))
    ):
        body += (
            "<p>"
            + t(
                "各表最多显示 20 行。其余位置请查看导入报告和原始 CSV。",
                "Each table shows up to 20 rows. Consult the import report and original CSV for other locations.",
            )
            + "</p>"
        )
    return body + "</section>"


def render(report, *, language="zh"):
    """Render the replayed raw readings without pooling independent setups."""
    if report.get("schema") != "simtrail.weighing-report/1":
        raise ValueError("Expected a weighing evidence report.")
    page = Page(language)
    t = page.tr
    is_synthetic = report["source"] == "synthetic"
    heading = (
        t("合成称重判据", "Synthetic weighing criterion")
        if is_synthetic
        else t("静止称重判据", "Static weighing criterion")
    )
    body = (
        f'<section class="summary"><h2>{heading} · {page.status(report["status"])}</h2>'
    )
    body += (
        "<p>"
        + t(
            "合力投影描述秤平面上的作用位置。单个静止姿态未观测质心高度，本页也不能授权行走或动态平衡。",
            "The resultant projection is its location on the weighing plane. A single static pose does not measure centre-of-mass height or establish dynamic balance.",
        )
        + "</p>"
    )
    if "margin_um" in (report.get("criteria") or {}):
        body += (
            "<p class='note'>"
            + t(
                "余量为正表示投影在接触域内部；为负表示越过边界。按保守范围与批准限值比较。",
                "A positive margin places the projected point inside the footprint; a negative margin places it beyond a boundary. Decisions use the bounded interval and approved limits.",
            )
            + "</p>"
        )
    if is_synthetic:
        body += (
            '<p class="note">'
            + t(
                "本次为软件合成演练，实物结论待证。",
                "This software simulation leaves the physical verdict inconclusive.",
            )
            + "</p>"
        )
    criteria = report.get("criteria") or {}
    if criteria:
        summary = []
        for key, c in criteria.items():
            lo, hi = c.get("lower"), c.get("upper")
            limits = (
                _interval([lo, hi])
                if lo is not None and hi is not None
                else "≥ " + _decimal(lo)
                if lo is not None
                else "≤ " + _decimal(hi)
                if hi is not None
                else t("待批准", "Pending approval")
            )
            zh, en, unit = _criterion_name(key)
            summary.append(
                (
                    t(zh, en) + " (" + unit + ")",
                    t("必检", "Required")
                    if c.get("use") == "required"
                    else t("参考", "Reference")
                    if c.get("use") == "reference"
                    else "—",
                    limits,
                    f"{c.get('eligible_setups', 0)} / {c.get('min_setups', report.get('min_setups', '—'))}",
                    {
                        "PASS": t("符合", "Pass"),
                        "FAIL": t("异常", "Fail"),
                        "INCONCLUSIVE": t("待证", "Inconclusive"),
                    }.get(c["status"], "—"),
                )
            )
        body += _table(
            [
                t("检查项", "Criterion"),
                t("用途", "Role"),
                t("登记下限 … 上限", "Registered lower … upper"),
                t("有效摆位 / 要求", "Eligible / required setups"),
                t("结果", "Result"),
            ],
            summary,
        )
    body += "</section>"
    imported = (report.get("evidence") or {}).get("instrument_import")
    if imported:
        body += _instrument_import(page, imported)
    setups = report.get("setups") or []
    if setups:
        body += "".join(_setup(page, s) for s in setups)
    elif report.get("supports"):
        body += _setup(page, {"setup_id": None, "report": report})
    else:
        body += (
            "<section><p>"
            + t(
                "尚无可核对的摆位实测。请提供每次摆位的秤原始读数、独立照片和工况原件。",
                "No setup readings are available. Provide the original scale data, separate placement images and condition records.",
            )
            + "</p></section>"
        )
    top_issues = report.get("issues") or []
    if top_issues:
        body += '<p class="note">' + escape(_issues(page, top_issues)) + "</p>"
    refs = []
    for key, label in (
        ("registration", t("登记原件", "Registration")),
        ("acquisition", t("采集收据", "Acquisition receipt")),
        ("raw", t("原始秤读数", "Raw scale readings")),
        ("issued_worksheet", t("下发的空白工作单", "Original issued worksheet")),
        ("qualification", t("方法与批准依据", "Method and criterion evidence")),
    ):
        item = (report.get("evidence") or {}).get(key)
        if isinstance(item, dict) and _portable_ref(item.get("ref")):
            refs.append(
                (label, _value(item["ref"]) + " · " + _value(item.get("status")))
            )
    if refs:
        body += (
            "<section><h2>"
            + t("原件索引", "Original evidence")
            + "</h2>"
            + _facts(refs)
            + "</section>"
        )
    return page.document(t("静止称重证据单", "Static weighing evidence"), report, body)
