"""Render a local bilingual report of a preregistered batch timing criterion."""

from pathlib import Path
from string import Template

from .reader_report import _ms, _row, _table, _text

STATUSES = {
    "PASS": "通过 / Pass",
    "FAIL": "超时 / Fail",
    "INCONCLUSIVE": "证据不足 / Inconclusive",
}
REASONS = {
    "missing_trial": "缺少注册试次 / Acquisition missing",
    "unverified_source": "原始采集校验未通过 / Verify acquisition",
    "batch_binding_mismatch": "原件与注册批次不一致 / Check registration binding",
    "incomplete_readings": "读者或轮次缺失 / Complete the missing readings",
    "measured": "判读完整 / Readings complete",
}


def _status(value):
    return STATUSES.get(value, str(value))


def _interval(row):
    if row.get("lower_ns") is None or row.get("upper_ns") is None:
        return "—"
    return f"{_ms(row['lower_ns'])} – {_ms(row['upper_ns'])}"


def _review(trial, report):
    reason = trial["reason"]
    if reason != "measured":
        return REASONS.get(reason, reason)
    lo, hi = trial["lower_ns"], trial["upper_ns"]
    deadline, error = report["deadline_ns"], report["error_bound_ns"]
    if lo <= deadline < hi:
        return "画面区间跨越门槛 / Frame interval crosses the deadline"
    bound_usable = (
        report["source"] == "synthetic" or report["calibration"]["status"] == "VERIFIED"
    )
    if (
        bound_usable
        and error is not None
        and max(0, lo - error) <= deadline < hi + error
    ):
        return "加入误差后跨越门槛 / Error expansion crosses the deadline"
    if lo > deadline:
        return "整段画面区间超时 / Frame lower bound exceeds the deadline"
    return None


def render(report):
    if report.get("schema") != "simtrail.reader-batch-report/1":
        raise ValueError("Expected a reader batch report.")
    synthetic = report["source"] == "synthetic"
    physical = report["physical"]
    frame = report["frame"]
    adjusted = report["adjusted"]
    calibration = report["calibration"]
    trial_rows, review_rows = [], []
    for trial in report["trials"]:
        action = _review(trial, report)
        trial_rows.append(
            _row(
                (
                    trial["case_id"],
                    f"{trial['scored_reads']} / {trial['expected_reads']}",
                    _interval(trial),
                    _status(trial["status"]),
                    REASONS.get(trial["reason"], trial["reason"]),
                )
            )
        )
        if action:
            missing = " · ".join(
                f"{r['reader_id']} / R{r['round_number']} ({r['reason']})"
                for r in trial.get("missing_reads", [])
            )
            review_rows.append(_row((trial["case_id"], action, missing or "—")))
    review = (
        _table(
            ("试次 / Trial", "复核原因 / Why review", "待读轮次 / Missing readings"),
            review_rows,
        )
        if review_rows
        else "<p>各试次均有完整判读，可用区间均在门槛内。 / All trial readings are present and their available intervals meet the deadline.</p>"
    )
    layers = [
        ("画面边界 / Frame timing", _interval(frame), _status(frame["status"])),
        (
            "计入误差 / Error-adjusted timing",
            _interval(adjusted),
            _status(adjusted["status"]),
        ),
        (
            "实物时序判据 / Physical timing criterion",
            _interval(physical),
            _status(physical["status"]),
        ),
    ]
    if synthetic:
        headline = "合成数据演练 / Synthetic replay"
        lead = "这些画面和人工标记由脚本生成。实物时序需要实际采集与校准。 / These frames and annotations are simulated. Physical timing requires measured acquisitions and calibration."
    else:
        headline = "实物时序判据 / Physical timing criterion"
        lead = "本次仅评估注册设备与注册试次的时序判据，由验收人员结合其他检查作出放行决定。 / This report covers the registered unit and timing criterion. The responsible operator reviews all required checks before release."
    output = Template(
        (Path(__file__).with_name("templates") / "reader-batch.html").read_text(
            encoding="utf-8"
        )
    )
    trials = report["trials"]
    return output.substitute(
        headline=headline,
        lead=lead,
        result=_text(_status(adjusted["status"] if synthetic else physical["status"])),
        calibration_note=(
            "缺少可用的时间误差界，无法从画面结论确认实物达标。 / A usable timing error bound is missing; the frame result cannot establish physical timing."
            if report["error_bound_ns"] is None
            or (not synthetic and calibration["status"] != "VERIFIED")
            else "时间误差界将下界向下扩展、上界向上扩展；下界最低为零。 / The error bound widens each endpoint outward. The lower bound is floored at zero."
        ),
        stimulus=_text(report["stimulus_definition"]),
        response=_text(report["response_definition"]),
        study=_text(report["run_id"]),
        statistic=_text(report["statistic"].upper()),
        deadline=_ms(report["deadline_ns"]),
        rank=_text(report["rank"]),
        eligible=_text(report["eligible_trials"]),
        expected=_text(report["expected_trials"]),
        scored=_text(sum(t["scored_reads"] for t in trials)),
        expected_reads=_text(sum(t["expected_reads"] for t in trials)),
        readers=_text(", ".join(report["readers"])),
        rounds=_text(report["rounds"]),
        bound=_ms(report["error_bound_ns"]) + " ms"
        if report["error_bound_ns"] is not None
        else "未知 / Unknown",
        calibration=_text(calibration["status"]),
        calibration_reason=_text(calibration["reason"]),
        calibration_id=_text(calibration.get("calibration_id") or "—"),
        clock=_text(calibration.get("clock_id") or "—"),
        layers=_table(
            ("计算条件 / Basis", "区间 / Interval (ms)", "结论 / Result"),
            [_row(r) for r in layers],
        ),
        review=review,
        all_trials=_table(
            (
                "注册试次 / Registered trial",
                "可测判读 / Scheduled reads",
                "画面范围 / Frame interval (ms)",
                "画面结论 / Frame result",
                "证据 / Evidence",
            ),
            trial_rows,
        ),
        unit=_text(report["unit_id"]),
        hardware=_text(report["hardware_revision"]),
        firmware=_text(report["firmware"]),
        fixture=_text(report["fixture_id"]),
        revision=_text(report["fixture_revision"]),
        registration=_text(report["registration_sha256"]),
        plan=_text(report["plan_sha256"]),
        policy=_text(report["policy_sha256"]),
    )
