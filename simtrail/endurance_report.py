"""Offline report of bounded evidence from one registered operating run."""

from decimal import Decimal
from html import escape
from pathlib import Path
from string import Template

from .quality_evidence import _portable_ref

STATES = {
    "PASS": ("符合", "Pass", "pass"),
    "FAIL": ("异常", "Fail", "fail"),
    "INCONCLUSIVE": ("证据不足", "Inconclusive", "pending"),
}


def _seconds(ns):
    if type(ns) is not int:
        return "—"
    return format(Decimal(ns).scaleb(-9).normalize(), "f")


def _value(value):
    return "—" if value is None else str(value)


def _facts(rows):
    return (
        '<dl class="facts">'
        + "".join(
            f"<dt>{escape(label)}</dt><dd>{escape(_value(v))}</dd>" for label, v in rows
        )
        + "</dl>"
    )


class Report:
    def __init__(self, data, language):
        self.data = data
        self.start = data.get("start_ns")
        if language not in ("en", "zh"):
            raise ValueError("Endurance report language must be zh or en.")
        self.language = language

    def tr(self, zh, en):
        return en if self.language == "en" else zh

    def outcome(self, status):
        zh, en, cls = STATES.get(status, ("待确认", "Pending", "pending"))
        return f'<strong class="{cls}">{self.tr(zh, en)}</strong>'

    def when(self, ns):
        if type(ns) is not int or type(self.start) is not int:
            return "—"
        return _seconds(ns - self.start)

    def span(self, a, b):
        if self.start is None or a is None or b is None:
            return self.tr("未取得完整时间界", "Time bounds unavailable")
        return f"{self.when(a)} – {self.when(b)} s"

    def coverage(self):
        tr = self.tr
        data = self.data
        cov = data["coverage"]
        facts = _facts(
            [
                (
                    tr("登记的观察时窗", "Registered window"),
                    self.span(self.start, data.get("planned_end_ns")),
                ),
                (
                    tr("结束收据时间", "End receipt time"),
                    self.when(data.get("end_ns")) + " s",
                ),
                (
                    tr("原始首末采样", "First and last raw samples"),
                    self.span(
                        data.get("raw_first_sample_ns"), data.get("raw_last_sample_ns")
                    ),
                ),
                (
                    tr("最长未覆盖区间", "Longest uncovered span"),
                    _seconds(cov.get("longest_gap_ns")) + " s",
                ),
                (
                    tr("允许的相邻采样间隔", "Allowed interval between samples"),
                    _seconds(data.get("max_gap_ns")) + " s",
                ),
                (tr("原始样本数", "Raw sample count"), data.get("sample_count")),
            ]
        )
        intervals = cov.get("intervals") or []
        duration = data.get("duration_ns")
        drawing = ""
        if (
            self.start is not None
            and type(duration) is int
            and duration > 0
            and not cov.get("details_truncated")
        ):
            rectangles = []
            for a, b in intervals:
                x = max(0, min(100, 100 * (a - self.start) / duration))
                right = max(x, min(100, 100 * (b - self.start) / duration))
                rectangles.append(
                    f'<rect x="{x:.8f}" y="0" width="{right - x:.8f}" height="8" fill="#367456"/>'
                )
            drawing = (
                '<svg viewBox="0 0 100 8" preserveAspectRatio="none" role="img" height="15" width="100%" aria-label="'
                + tr(
                    "时窗覆盖；深色为已覆盖区间",
                    "Time window coverage, dark segments are covered",
                )
                + '"><rect width="100" height="8" fill="#dddcd2"/>'
                + "".join(rectangles)
                + "</svg>"
            )
        gaps = cov.get("gaps") or []
        if gaps:
            missing = (
                "<p><strong>"
                + tr("未覆盖区间", "Uncovered intervals")
                + "</strong></p><ul>"
                + "".join(f"<li>{self.span(a, b)}</li>" for a, b in gaps)
                + "</ul>"
            )
        else:
            missing = (
                "<p>"
                + tr(
                    "已列出的未覆盖区间为 0。各通道仍需核对其有效记录和采集方法。",
                    "No uncovered intervals are listed. Each channel still depends on valid readings and its measurement method.",
                )
                + "</p>"
            )
        if not gaps and not cov.get("complete"):
            missing = (
                "<p>"
                + tr(
                    "无法仅凭当前时段列表确认完整覆盖，请核对首末收据和原始样本。",
                    "The intervals alone do not establish complete coverage. Check both receipts and the original samples.",
                )
                + "</p>"
            )
        if cov.get("details_truncated"):
            missing += f"<p>{tr('间隔明细已截取，未覆盖区间总数', 'Interval details are limited. Total uncovered intervals')} · {cov['gap_count']}</p>"
        return (
            drawing
            + '<p class="muted">'
            + tr(
                "深色表示可计入的覆盖，浅色表示其余时间。横轴从此时窗起点开始，以秒计。",
                "Dark segments are covered. The remaining window is light. Times are seconds from the start receipt.",
            )
            + "</p>"
            + facts
            + missing
        )

    def issue(self, code):
        if code in ISSUES:
            return self.tr(*ISSUES[code])
        return str(code).replace("_", " ")

    def channel(self, c):
        tr = self.tr
        is_counter = c["kind"] == "counter"
        title = f"<h3>{escape(c['id'])} · {self.outcome(c['status'])}</h3>"
        usage = (
            tr("必检", "Required")
            if c.get("use") == "required"
            else tr("参考", "Reference")
        )
        info = [
            (tr("通道用途", "Use"), usage),
            (
                tr("测量量与单位", "Quantity and unit"),
                c["quantity"] + " · " + c["unit"],
            ),
            (
                tr("方法与定义", "Method and definition"),
                c["method"] + " · " + c["definition"],
            ),
            (
                tr("首读 / 末读", "First / last reading"),
                _value(c.get("first_value")) + " / " + _value(c.get("last_value")),
            ),
            (
                tr("本通道覆盖", "Channel coverage"),
                _seconds(c["coverage"].get("covered_ns")) + " s",
            ),
        ]
        info.append(
            (
                tr("本通道首末有效样本", "First and last valid channel samples"),
                self.span(c.get("first_sample_ns"), c.get("last_sample_ns")),
            )
        )
        if "longest_sample_spacing_ns" in c:
            info.append(
                (
                    tr(
                        "实际最长相邻采样间隔",
                        "Longest observed spacing between samples",
                    ),
                    _seconds(c.get("longest_sample_spacing_ns")) + " s",
                )
            )
        for field, label in (
            ("method_qualified", tr("测量方法依据", "Method evidence")),
            ("threshold_approved", tr("界限批准依据", "Criterion approval")),
        ):
            if field in c:
                info.append(
                    (
                        label,
                        tr("已核实", "Verified")
                        if c[field]
                        else tr("待核验", "Unverified"),
                    )
                )
        for key, label in (
            (
                "start",
                tr(
                    "起点附近样本（时间 / 读数）",
                    "Start boundary samples (time / reading)",
                ),
            ),
            (
                "end",
                tr(
                    "终点附近样本（时间 / 读数）",
                    "End boundary samples (time / reading)",
                ),
            ),
        ):
            boundary = (c.get("boundary_samples") or {}).get(key) or []
            if boundary:
                info.append(
                    (
                        label,
                        ", ".join(
                            f"{self.when(point.get('t_ns'))} s / {_value(point.get('value'))}"
                            for point in boundary
                        ),
                    )
                )
        gaps = c["coverage"].get("gaps") or []
        if gaps:
            info.append(
                (
                    tr("本通道未覆盖的区间", "Uncovered channel intervals"),
                    ", ".join(self.span(a, b) for a, b in gaps),
                )
            )
        if c["coverage"].get("details_truncated"):
            info.append(
                (
                    tr(
                        "未覆盖区间总数（上面仅列前段）",
                        "Total uncovered intervals (list limited)",
                    ),
                    c["coverage"].get("gap_count"),
                )
            )
        if is_counter:
            lo, hi = c.get("delta_lower"), c.get("delta_upper")
            increment = (
                tr("待证", "Unknown")
                if lo is None
                else tr(f"至少 {lo}；上界待证", f"At least {lo}; upper bound unknown")
                if hi is None
                else str(lo)
                if lo == hi
                else f"{lo} – {hi}"
            )
            info.extend(
                [
                    (
                        tr("可证新增范围", "Supported increment range"),
                        increment,
                    ),
                    (tr("允许新增上限", "Allowed increment"), c.get("max_delta")),
                ]
            )
            limits = tr(
                "首读是计数起点。判断依据是该窗内可证实的新增量。",
                "The initial count is the baseline. The criterion concerns supported increments during the window.",
            )
        else:
            info.extend(
                [
                    (
                        tr("已观测最小 / 最大", "Observed minimum / maximum"),
                        _value(c.get("observed_min"))
                        + " / "
                        + _value(c.get("observed_max")),
                    ),
                    (
                        tr("登记下限 / 上限", "Registered lower / upper limit"),
                        _value(c.get("lower")) + " / " + _value(c.get("upper")),
                    ),
                ]
            )
            limits = tr(
                "范围描述采样点的读数。两次采样之间仍可能出现短暂抖动或其他异常。",
                "The range describes sampled readings. Brief jitter or other excursions can occur between samples.",
            )
        events = c.get("events") or []
        evidence = ""
        if events:
            rows = []
            for event in events:
                kind = event["kind"]
                labels = {
                    "counter_increment": tr("计数新增", "Counter increment"),
                    "counter_boundary_increment": tr(
                        "跨边界计数变化", "Counter change across a boundary"
                    ),
                    "above_limit": tr("采样高于上限", "Sample above limit"),
                    "below_limit": tr("采样低于下限", "Sample below limit"),
                }
                when = (
                    self.when(event.get("start_ns")) + " s · " + tr("采样点", "sample")
                    if kind in ("below_limit", "above_limit")
                    else self.span(event.get("start_ns"), event.get("end_ns"))
                )
                rows.append(
                    f"<tr><td>{escape(labels.get(kind, self.issue(kind)))}</td><td>{when}</td><td>{escape(_value(event.get('value')))}</td></tr>"
                )
            evidence = f"<table><thead><tr><th>{tr('观测', 'Observation')}</th><th>{tr('相对时间范围', 'Relative time range')}</th><th>{tr('新增量或读数', 'Increment or reading')}</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
        if events:
            evidence += (
                '<p class="muted">'
                + tr(
                    "计数的时间范围是包围新增事件的读数区间；数值通道的时间只表示采样点，发生起点及持续时间另需证据。",
                    "A counter interval brackets an increment. A gauge timestamp identifies a sampled reading; onset and duration require separate evidence.",
                )
                + "</p>"
            )
        if c.get("events_truncated"):
            evidence += f"<p>{tr('仅显示前段明细；事件记录总数', 'Event details limited; total event records')} · {c['event_count']}</p>"
        issues = list(dict.fromkeys(c.get("issues") or []))
        note = tr("证据提示", "Evidence notes")
        if c.get("reason") and c["reason"] not in issues:
            issues.insert(0, c["reason"])
        issues_text = " · ".join(self.issue(s) for s in issues)
        review = (
            f'<p class="action"><strong>{note}</strong>　{escape(issues_text)}</p>'
            if issues_text
            else ""
        )
        return (
            '<article class="channel">'
            + title
            + _facts(info)
            + '<p class="muted">'
            + limits
            + "</p>"
            + evidence
            + review
            + "</article>"
        )

    def render(self):
        tr = self.tr
        data = self.data
        synthetic = data["source"] == "synthetic"
        result = self.outcome(data["status"] if synthetic else data["physical_status"])
        summary = (
            tr("合成运行判据", "Synthetic run criterion")
            if synthetic
            else tr("实物运行判据", "Hardware run criterion")
        )
        scope = tr(
            "本报告只判定已登记时窗内、已定义的通道。其他现象仍需相应的观测手段。",
            "The result covers the registered window and defined channels. Other phenomena require their own observations.",
        )
        if synthetic:
            scope += tr(
                " 本次输入由软件生成，实物结论为证据不足。",
                " The inputs are simulated; physical performance remains inconclusive.",
            )
        cov = data["coverage"]
        metrics = [
            (
                _seconds(data.get("duration_ns")) + " s",
                tr("登记窗长", "Registered duration"),
            ),
            (
                _seconds(cov.get("covered_ns")) + " s",
                tr("可计入的覆盖时间", "Credited coverage"),
            ),
            (
                str(cov.get("gap_count", len(cov.get("gaps") or [])))
                if self.start is not None
                else tr("未定位", "Unknown"),
                tr("未覆盖区间", "Uncovered intervals"),
            ),
        ]
        details = [
            (tr("配置", "Configuration"), data.get("configuration")),
            (
                tr("硬件 / 固件", "Hardware / firmware"),
                _value(data.get("hardware_revision"))
                + " / "
                + _value(data.get("firmware")),
            ),
            (
                tr("治具与修订", "Fixture and revision"),
                _value(data.get("fixture_id"))
                + " / "
                + _value(data.get("fixture_revision")),
            ),
            (tr("采集标识", "Acquisition ID"), data.get("acquisition_id")),
            (tr("开始记录时间", "Start receipt timestamp"), data.get("started_at")),
            (tr("结束记录时间", "End receipt timestamp"), data.get("ended_at")),
            (tr("时基", "Clock"), data.get("clock_id")),
            (tr("启动标识", "Boot identity"), data.get("boot_id")),
            (tr("登记负载工况", "Registered workload"), data.get("workload_id")),
            (tr("登记供电工况", "Registered power condition"), data.get("power_id")),
            (tr("登记环境工况", "Registered environment"), data.get("environment_id")),
        ]
        for key, label in (
            ("registration_sha256", tr("登记 SHA-256", "Registration SHA-256")),
            ("policy_sha256", tr("规则 SHA-256", "Policy SHA-256")),
        ):
            if data.get(key):
                details.append((label, data[key]))
        sources = {
            "collector_config": tr("采集器通道映射", "Collector channel mapping"),
            "registration": tr("登记原件", "Registration file"),
            "start": tr("开始收据", "Start receipt"),
            "raw": tr("原始采样", "Raw samples"),
            "acquisition": tr("结束采集收据", "Acquisition receipt"),
            "qualification": tr("方法与工况依据", "Qualification evidence"),
        }
        for name, link in (data.get("evidence") or {}).items():
            if not isinstance(link, dict):
                continue
            label = sources.get(name, name)
            if link.get("status"):
                details.append(
                    (label + " · " + tr("核验状态", "verification"), link["status"])
                )
            if _portable_ref(link.get("ref")):
                details.append((label, link["ref"]))
                if link.get("sha256"):
                    details.append((label + " SHA-256", link["sha256"]))
        global_notes = " · ".join(self.issue(code) for code in data.get("issues", []))
        template = Template(
            (Path(__file__).with_name("templates") / "endurance-report.html").read_text(
                encoding="utf-8"
            )
        )
        return template.substitute(
            lang=tr("zh-CN", "en"),
            title=tr("耐久运行证据单", "Endurance run evidence"),
            unit_label=tr("设备", "Unit"),
            unit=escape(_value(data.get("unit_id"))),
            run_label=tr("运行编号", "Run"),
            run=escape(_value(data.get("run_id"))),
            decision=summary + " · " + result,
            scope=scope,
            metrics="".join(
                f"<div><strong>{val}</strong><span>{label}</span></div>"
                for val, label in metrics
            ),
            coverage_title=tr("时间覆盖与空档", "Time coverage and gaps"),
            coverage=self.coverage()
            + (f'<p class="action">{escape(global_notes)}</p>' if global_notes else ""),
            channels_title=tr("逐通道判定", "Channel decisions"),
            channels="".join(self.channel(c) for c in data["channels"]),
            provenance_title=tr("采集与复核依据", "Acquisition and review references"),
            provenance=_facts(details),
        )


ISSUES = {
    "missing_acquisition": (
        "缺少本次采集与结束收据。请保留原始开始收据、样本和结束状态。",
        "The acquisition is missing. Supply the start receipt, samples and closing record.",
    ),
    "missing_window": (
        "未能取得登记时窗的有效收据。",
        "The registered window has no verified receipt.",
    ),
    "missing_start_receipt": (
        "请核对原始开始收据。",
        "Check the original start receipt.",
    ),
    "invalid_closing_receipt": (
        "结束收据缺失或与本次采集不一致。",
        "The closing receipt is missing or inconsistent.",
    ),
    "duplicate_evidence_ref": (
        "同一路径被多个独立原件复用。",
        "Separate the registration, receipts and raw sample files.",
    ),
    "raw_hash_mismatch": (
        "采样文件与已冻结的字节摘要不符。",
        "The raw sample file no longer matches its frozen digest.",
    ),
    "registered_criterion_met": (
        "该通道在登记窗口内满足已批准判据。",
        "This channel meets its registered criterion.",
    ),
    "observed_limit_violation": (
        "观测结果超过已批准界限。请复核下列事件附近的原始样本。",
        "The evidence violates the approved limit. Review the raw samples bracketing the listed events.",
    ),
    "insufficient_evidence": (
        "现有证据不足以评价整个登记窗口。",
        "Evidence is insufficient for a full-window decision.",
    ),
    "coverage_incomplete": (
        "补采覆盖完整窗口的运行，并保留发生断档的原件。",
        "Retain the interrupted original and collect a run covering the complete window.",
    ),
    "sampling_gap_exceeded": (
        "相邻采样间隔超过登记上限。请检查采集周期和记录器。",
        "The interval between samples exceeds the registered limit. Check the logger and sampling cadence.",
    ),
    "sequence_gap": (
        "采样序号不连续。请核对缺失样本与记录器。",
        "Sample sequence numbers are discontinuous. Check missing records.",
    ),
    "sample_order_invalid": (
        "时间或序号不按顺序。请核对原始采集时钟。",
        "Check sample ordering and the monotonic clock.",
    ),
    "drop_counter_unknown": (
        "缺少丢样计数，需核对记录器状态。",
        "The dropped-sample counter is unavailable.",
    ),
    "drop_counter_unknown_or_changed": (
        "丢样计数缺失或有变化。请核对记录器丢样。",
        "Dropped-sample count is missing or changed. Check the logger.",
    ),
    "counter_reset_or_epoch_changed": (
        "计数回退或代次发生改变，两侧计数无法直接相减。",
        "The counter reset or changed epochs. Its readings cannot be subtracted across that boundary.",
    ),
    "boundary_increment_ambiguous": (
        "计数变化跨过登记窗口边界。请补齐边界读数。",
        "A counter change straddles the window boundary. Capture its boundary readings.",
    ),
    "channel_invalid": (
        "本通道存在无效、缺失或语义不明的样本。",
        "This channel has missing or invalid readings.",
    ),
    "boot_changed_or_unknown": (
        "启动标识未知或变化，无法确认同一次连续运行。",
        "Boot identity changed or is unknown; continuity is unverified.",
    ),
    "boot_identity_unknown": ("缺少可信的启动标识。", "Verify the boot identity."),
    "operating_conditions_unconfirmed": (
        "负载、供电或环境与登记工况不符或未核实。",
        "Verify the workload, power supply and environment against registration.",
    ),
    "channel_method_unqualified": (
        "缺少已核验的测量方法依据。",
        "Provide the verified method evidence for this channel.",
    ),
    "threshold_unapproved": (
        "补齐此通道判据的批准原件。",
        "Supply the original approval for this criterion.",
    ),
    "threshold_unspecified": (
        "通道的允许界限尚未登记。",
        "Register the approved limit for this channel.",
    ),
    "incomplete_end_receipt": (
        "结束收据缺失、时间不足或未完成。请核对原始收据。",
        "Check the end receipt, duration and completion declaration.",
    ),
    "start_sequence_missing": (
        "首个采样序号与开始收据不符。",
        "The first sequence does not match the start receipt.",
    ),
    "end_sequence_missing": (
        "末个采样序号与结束收据不符。",
        "The last sequence does not match the end receipt.",
    ),
    "start_sample_missing": (
        "缺少登记窗口起点的覆盖。",
        "The samples do not establish coverage at the start.",
    ),
    "end_sample_missing": (
        "缺少登记窗口终点的覆盖。",
        "The samples do not establish coverage at the end.",
    ),
    "incomplete_unit_identity": (
        "补齐设备、修订、固件或治具的实际标识。",
        "Complete the unit, revision, firmware and fixture identity.",
    ),
    "unverified_raw_source": (
        "原始数据未通过校验。请核对文件与摘要。",
        "The raw data could not be verified. Check the files and digests.",
    ),
    "no_required_criterion": (
        "登记表没有必检通道。",
        "Register at least one required measurement.",
    ),
    "invalid_sample_record": (
        "采样记录格式不完整。",
        "Check the original sample record format.",
    ),
    "undeclared_or_invalid_channels": (
        "存在未登记或不合规的通道。",
        "Check channel names and formats against the registration.",
    ),
    "samples_after_receipt": (
        "部分记录时间晚于结束收据。",
        "Some samples are later than the end receipt.",
    ),
}


def render(report, *, language="zh"):
    if report.get("schema") != "simtrail.endurance-report/1":
        raise ValueError("Expected an endurance evidence report.")
    return Report(report, language).render()
