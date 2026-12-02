"""Standalone receiving report with the original measurement units and setup IDs."""

from decimal import Decimal
from html import escape
from pathlib import Path
from string import Template


def _s(value):
    return "—" if value is None else escape(str(value))


def _mm(nm):
    return "—" if nm is None else format(Decimal(nm).scaleb(-6).normalize(), "f")


def _table(labels, rows):
    head = "".join(f'<th scope="col">{_s(v)}</th>' for v in labels)
    body = "".join(
        "<tr>" + "".join(f"<td>{_s(v)}</td>" for v in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


ISSUES = {
    "unknown_tolerance": "工程允差待定",
    "unverified_tolerance": "批准的允差文件待核",
    "uncertainty_overlaps_limit": "测量区间跨过允差边界",
    "inconsistent_repeats": "不同摆位的结论不一致",
    "missing_capture": "尚未接收实物采集",
    "missing_readings": "缺少读数",
    "unknown_uncertainty": "量具误差上界待确认",
    "unverified_calibration": "量具校准待核",
    "unknown_print_scale": "送印缩放待确认",
    "unverified_print_job": "送印工艺原件待核",
    "unknown_cad_unit": "模型单位待确认",
    "unverified_cad": "设计文件未核实",
    "unknown_fixture": "治具或其版本待确认",
    "unknown_instrument": "量具身份待确认",
    "unverified_setup": "摆位原件待核",
    "insufficient_independent_setups": "独立摆位次数不足",
}


def _axis(row):
    readings = [
        (
            r["setup_id"],
            r["reading_id"],
            f"{r['value']} {r['unit']}",
            _mm(r.get("lower_nm")),
            _mm(r.get("upper_nm")),
            _mm(r.get("deviation_nm")),
            r["status"],
        )
        for r in row["readings"]
    ]
    specs = _table(
        [
            "设计跨度",
            "按申报倍率预计",
            "已核送印名义",
            "计划下限",
            "计划上限",
            "复摆极差",
        ],
        [
            [
                _mm(row[k])
                for k in (
                    "design_span_nm",
                    "declared_print_span_nm",
                    "nominal_nm",
                    "lower_nm",
                    "upper_nm",
                    "spread_nm",
                )
            ]
        ],
    )
    raw = (
        _table(
            [
                "摆位",
                "读数编号",
                "原始读数",
                "区间下界 mm",
                "区间上界 mm",
                "相对送印名义偏差 mm",
                "本次读数",
            ],
            readings,
        )
        if readings
        else "<p>尚无读数。</p>"
    )
    gaps = "；".join(ISSUES.get(g, g) for g in row["issues"])
    return (
        f"<section><h2>{_s(row['axis'].upper())} · {_s(row['status'])}</h2>"
        f"<p>测量基准 · {_s(row.get('measurement_instruction'))}<br>判据依据 · {_s(row['basis'])}</p>"
        f"<p>独立摆位 {_s(row['setup_count'])} / 至少 {_s(row['min_setups'])}</p>{specs}{raw}"
        + (f"<p>待复核 · {_s(gaps)}</p>" if gaps else "")
        + "</section>"
    )


def render(report):
    template = Template(
        Path(__file__)
        .with_name("templates")
        .joinpath("dimension-report.html")
        .read_text("utf-8")
    )
    evidence = []
    for name, item in report["evidence"].items():
        rows = item.items() if name == "setups" else [(name, item)]
        for key, r in rows:
            evidence.append((key, r["status"], r.get("ref"), r.get("reason")))
    return template.substitute(
        part=_s(report["part_id"]),
        side=_s(report["side"]),
        source=_s(report["source"]),
        status=_s(report["status"]),
        physical=_s(report["physical_status"]),
        cad=_s(report["cad_sha256"]),
        part_revision=_s(report["hardware_revision"]),
        parent=_s(report.get("unit_id")),
        piece=_s(report.get("piece_id")),
        lot=_s(report.get("lot_id")),
        instrument=_s(report.get("instrument_id")),
        uncertainty=_mm(report.get("uncertainty_nm")),
        run=_s(report.get("run_id")),
        time=_s(report.get("recorded_at")),
        scope=(
            "合成数据，仅用于演练。"
            if report["source"] == "synthetic"
            else "实物结论须有该件独立测量及适用的批准和校准依据。"
        ),
        axes="".join(_axis(a) for a in report["axes"]),
        evidence=_table(["证据项", "核对结果", "文件", "原因"], evidence),
    )
