"""A standalone, printable reading-agreement report for an inspection technician."""

from decimal import Decimal
from html import escape
from pathlib import Path
from string import Template


def _text(value):
    return escape(str(value))


def _ms(value):
    if value is None:
        return "—"
    return format(Decimal(value).scaleb(-6).normalize(), "f")


def _row(cells):
    return "<tr>" + "".join(f"<td>{_text(c)}</td>" for c in cells) + "</tr>"


def _table(headers, rows):
    labels = "".join(f'<th scope="col">{_text(label)}</th>' for label in headers)
    return (
        f"<table><thead><tr>{labels}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _agreement(row):
    if row["decision_conflict"]:
        return "通过与超时同时出现"
    if row["decision_disagreement"]:
        return "判定不同，含临界读数"
    return "已读部分未发现冲突"


REASONS = {
    "unverified_source": "原始素材复核未通过",
    "no_visible_change_from_preceding_frame": "所选首帧与前帧像素完全相同",
    "missing_annotation": "该轮缺少判读",
    "unreadable_or_unmarked_event": "事件不可见或未标记",
    "invalid_frame_order_or_missing_preceding_frame": "帧顺序或前一帧证据不足",
    "threshold_overlap": "时间区间跨越门槛",
    "interval_decisive": "整个区间支持本次判定",
}


def _case(case, source):
    reads = _table(
        [
            "读者",
            "轮次",
            "刺激首帧",
            "响应首帧",
            "点估计 ms",
            "下界 ms",
            "上界 ms",
            "本次判读",
            "原因",
        ],
        [
            _row(
                (
                    r["reader_id"],
                    r["round_number"],
                    r.get("stimulus_frame")
                    if r.get("stimulus_frame") is not None
                    else "—",
                    r.get("response_frame")
                    if r.get("response_frame") is not None
                    else "—",
                    _ms(r["point_ns"]),
                    _ms(r["lower_ns"]),
                    _ms(r["upper_ns"]),
                    r["status"],
                    REASONS.get(r["reason"], r["reason"]),
                )
            )
            for r in case["reads"]
        ],
    )
    within = _table(
        ["读者", "可测轮次 / 预定", "同一人点估计极差 ms", "判定差异"],
        [
            _row(
                (
                    r["reader_id"],
                    f"{r['scored_reads']} / {r['expected_reads']}",
                    _ms(r["point_spread_ns"]),
                    _agreement(r) if r["scored_reads"] >= 2 else "缺少可比轮次",
                )
            )
            for r in case["within_reader"]
        ],
    )
    between = _table(
        ["读者组合", "可比较轮次 / 预定", "同轮最大差 ms", "判定差异"],
        [
            _row(
                (
                    " / ".join(r["reader_ids"]),
                    f"{r['paired_rounds']} / {r['expected_rounds']}",
                    _ms(r["max_point_difference_ns"]),
                    _agreement(r) if r["paired_rounds"] else "缺少可比轮次",
                )
            )
            for r in case["between_readers"]
        ],
    )
    return (
        f"<section><h2>{_text(case['case_id'])}</h2>"
        f"<p>原件核对 · {_text(source['status'])} · {_text(source['reason'])}</p>"
        f"<h3>同一人复读</h3>{within}<h3>换人判读</h3>{between}"
        f"<h3>每一轮的原始判读</h3>{reads}</section>"
    )


def render(report):
    template = Template(
        Path(__file__)
        .with_name("templates")
        .joinpath("reader-report.html")
        .read_text("utf-8")
    )
    return template.substitute(
        study=_text(report["study_id"]),
        source=_text(report["source"]),
        digest=_text(report["plan_sha256"]),
        status=_text(report["status"]),
        expected=report["expected_reads"],
        scored=report["scored_reads"],
        ambiguous=sum(
            r["status"] == "INCONCLUSIVE" for c in report["cases"] for r in c["reads"]
        ),
        conflict=sum(c["decision_conflict"] for c in report["cases"]),
        deadline_ms=_ms(report["deadline_ns"]),
        unit=_text(report["unit_id"]),
        hardware=_text(report["hardware_revision"]),
        firmware=_text(report["firmware"]),
        fixture=_text(report["fixture_id"]),
        revision=_text(report["fixture_revision"]),
        stimulus=_text(report["stimulus_definition"]),
        response=_text(report["response_definition"]),
        cases="".join(
            _case(case, report["sources"][case["case_id"]]) for case in report["cases"]
        ),
    )
