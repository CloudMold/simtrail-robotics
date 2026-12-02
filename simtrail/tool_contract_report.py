"""A printable, offline report of a fixed-denominator tool-call structure check."""

from collections import defaultdict
from html import escape
from pathlib import Path
from string import Template

from .quality_evidence import _portable_ref

STATES = {
    "PASS": ("达到门槛", "Meets threshold", "pass"),
    "FAIL": ("未达门槛", "Below threshold", "fail"),
    "INCONCLUSIVE": ("待证", "Inconclusive", "pending"),
    "VALID": ("结构合格", "Valid", "pass"),
    "INVALID": ("结构不合格", "Invalid", "fail"),
}
MESSAGES = {
    "provider_refusal": (
        "提供方拒绝响应，缺少本题可评价的调用记录。",
        "The provider refused the request; no assessable calls are available.",
    ),
    "api_error": (
        "提供方返回错误，需核对原请求与错误响应。",
        "The provider returned an error. Inspect the original request and response.",
    ),
    "unrecognized_response": (
        "响应不是可核验的完整记录。",
        "The saved response could not be recognized.",
    ),
    "unreadable_response": (
        "响应原件缺失或摘要校验失败。",
        "The response original is missing or its digest could not be verified.",
    ),
    "response_model_mismatch": (
        "响应声明的模型与冻结配置不符。",
        "The model in the response differs from the frozen configuration.",
    ),
    "ambiguous_or_missing_choice": (
        "原响应缺少唯一可判读的候选项。",
        "The response lacks one unambiguous choice.",
    ),
    "empty_assistant_message": (
        "助手消息没有可核验的内容。",
        "The returned assistant message is empty.",
    ),
    "unregistered_tool": (
        "名称不在冻结工具目录中。请核对拼写。",
        "The tool name is not in the frozen catalogue. Check its spelling.",
    ),
    "tool_not_offered_for_case": (
        "该工具未列入本题的允许清单。",
        "The tool is not permitted for this case.",
    ),
    "structurally_valid": (
        "已记录的所有调用均满足本题的工具、参数和数量约束。",
        "All recorded calls meet this case's name, argument and count constraints.",
    ),
    "invalid_tool_response": (
        "本题存在结构错误。请按下方字段复核原始响应。",
        "This case has a structural error. Review the fields below in the original response.",
    ),
    "schema_or_input_unsupported": (
        "当前校验器不能可靠评价这份参数或工具定义。",
        "The validator cannot establish a result for this argument or tool definition.",
    ),
    "case_catalogue_mismatch": (
        "此题允许的工具与冻结目录不一致。",
        "The allowed tools for this case conflict with the frozen catalogue.",
    ),
    "duplicate_case_response": (
        "同一题出现多份响应，无法确认唯一作答。",
        "Multiple responses compete for the same case.",
    ),
    "response_identity_mismatch": (
        "响应与登记的题目、模型修订或配置不一致。",
        "The response does not match the registered prompt, revision or configuration.",
    ),
    "missing_or_reused_response_id": (
        "响应编号缺失或被重复使用。",
        "The response ID is missing or reused.",
    ),
    "incomplete_response": (
        "响应未完整结束，缺少可核验的原始调用记录。",
        "The response is incomplete; verify the original call records.",
    ),
    "arguments_not_json_text": (
        "缺少原始 JSON 参数字符串。",
        "The original JSON argument string is missing.",
    ),
    "duplicate_json_key": (
        "参数含重复键，无法确定唯一取值。",
        "The argument text contains a duplicate key.",
    ),
    "nonfinite_json_number": (
        "参数中出现非法非有限数值。",
        "The JSON contains a nonfinite numeric value.",
    ),
    "malformed_call": (
        "缺少必需的调用元数据。",
        "The call record lacks required metadata.",
    ),
    "invalid_tool_name": ("工具名格式无效。", "The tool name has an invalid format."),
    "missing_attempt": (
        "缺少该登记题的请求与响应记录。",
        "No saved attempt is available for this registered case.",
    ),
    "missing_response": (
        "已有请求，缺少对应的原始响应。请补回原件。",
        "The request is present. Supply its original response.",
    ),
    "multiple_attempts": (
        "同一道题对应多份尝试，需核对唯一有效记录。",
        "Resolve multiple attempts bound to this case.",
    ),
    "unknown_tool": (
        "工具名称未在冻结目录中登记。请核对名称和拼写。",
        "The tool name is absent from the frozen catalogue. Check the spelling.",
    ),
    "tool_not_allowed": (
        "该题未登记使用此工具。",
        "This tool is not permitted for this case.",
    ),
    "invalid_arguments_json": (
        "参数字符串不能解析为有效 JSON。",
        "The original argument string is not valid JSON.",
    ),
    "schema_violation": (
        "该参数不符合登记的格式。",
        "The field violates the declared parameter schema.",
    ),
    "call_count_out_of_range": (
        "调用条数超出该题登记的范围。",
        "The number of calls is outside the registered range.",
    ),
    "missing_case": ("缺少该题的响应原件。", "The case has no original response."),
}


def _facts(rows):
    return (
        '<dl class="facts">'
        + "".join(
            f"<dt>{escape(label)}</dt><dd>{escape(str(value)) if value is not None else '—'}</dd>"
            for label, value in rows
        )
        + "</dl>"
    )


class Report:
    def __init__(self, report, language):
        if language not in ("en", "zh"):
            raise ValueError("Tool contract report language must be zh or en.")
        self.report = report
        self.attempts = defaultdict(list)
        for attempt in (report.get("evidence") or {}).get("attempts", []):
            self.attempts[attempt["case_id"]].append(attempt)
        self.language = language

    def tr(self, zh, en):
        return en if self.language == "en" else zh

    def state(self, value):
        zh, en, cls = STATES[value]
        return f'<strong class="{cls}">{self.tr(zh, en)}</strong>'

    def reason(self, code):
        if code in MESSAGES:
            return self.tr(*MESSAGES[code])
        return str(code).replace("_", " ") if code else self.tr("待核验", "Unverified")

    def case(self, row):
        tr = self.tr
        ident = escape(row["case_id"])
        parts = [
            f'<article class="case"><h3>{ident} · {self.state(row["status"])}</h3>'
        ]
        attempts = self.attempts.get(row["case_id"], [])
        ids = sorted({a["response_id"] for a in attempts if a.get("response_id")})
        returned = (", ".join(ids) or None) if attempts else row.get("response_id")
        details = [
            (
                tr("登记调用条数", "Registered call range"),
                f"{row.get('min_calls', '—')} – {row.get('max_calls', '—')}",
            ),
            (
                tr("记录的调用数", "Recorded calls"),
                tr("未取得", "Not observed")
                if row.get("call_count") is None
                else row["call_count"],
            ),
            (tr("响应原始编号", "Original response ID"), returned),
        ]
        if row.get("allowed_tools") is not None:
            details.append(
                (
                    tr("本题允许的工具", "Tools offered to this case"),
                    ", ".join(row["allowed_tools"]) or tr("无", "None"),
                )
            )
        parts.append(_facts(details))
        primary = row.get("capture_reason")
        if primary and primary != "completed_response":
            parts.append("<p>" + escape(self.reason(primary)) + "</p>")
        elif row.get("reason"):
            parts.append("<p>" + escape(self.reason(row["reason"])) + "</p>")
        issues = row.get("issues") or []
        if issues:
            items = []
            for issue in issues:
                index = issue.get("call_index")
                ordinal = (
                    tr(f"第 {index + 1} 次调用", f"Call {index + 1}")
                    if type(index) is int
                    else tr("整题", "Case")
                )
                itemsrc = [ordinal]
                if issue.get("tool"):
                    itemsrc.append(issue["tool"])
                pointer = issue.get("instance_path")
                if isinstance(pointer, str):
                    itemsrc.append(
                        pointer if pointer else tr("参数根对象", "Argument root")
                    )
                if issue.get("keyword"):
                    itemsrc.append(issue["keyword"])
                subject = " · ".join(escape(str(a)) for a in itemsrc)
                message = self.reason(issue.get("code"))
                keyword = issue.get("keyword")
                if keyword == "type":
                    message = tr(
                        "参数类型与工具声明不符。",
                        "The value has the wrong JSON type for this field.",
                    )
                    if issue.get("expected_type") is not None and issue.get(
                        "observed_type"
                    ):
                        expected = issue["expected_type"]
                        if isinstance(expected, list):
                            expected = " / ".join(expected)
                        message += tr(
                            f" 要求 {expected}，实际为 {issue['observed_type']}。",
                            f" Expected {expected}; observed {issue['observed_type']}.",
                        )
                elif keyword == "required":
                    message = tr(
                        "缺少已登记的必填字段。", "A required field is missing."
                    )
                elif keyword == "additionalProperties":
                    message = tr(
                        "工具声明不允许该额外字段。",
                        "The declared schema disallows this extra field.",
                    )
                items.append(
                    f'<li class="field"><code>{subject}</code> · {escape(message)}</li>'
                )
            parts.append("<ul>" + "".join(items) + "</ul>")
        originals = []
        for attempt in attempts:
            for key, label in (
                ("request", tr("请求原件", "Request original")),
                ("response", tr("响应原件", "Response original")),
            ):
                link = attempt.get(key) or {}
                if _portable_ref(link.get("ref")):
                    originals.append((label, link["ref"]))
                    if link.get("sha256"):
                        originals.append(("SHA-256", link["sha256"]))
        if originals:
            parts.append(
                "<details><summary>"
                + tr("对应的请求与响应原件", "Original request and response references")
                + "</summary>"
                + _facts(originals)
                + "</details>"
            )
        if row.get("issues_truncated"):
            parts.append(
                "<p>"
                + tr(
                    "此处只显示部分错误，完整原件可继续复核。",
                    "The issue details are limited. Consult the original response for the full record.",
                )
                + "</p>"
            )
        parts.append("</article>")
        return "".join(parts)

    def render(self):
        r = self.report
        tr = self.tr
        total = r["expected_cases"]
        v = r["valid_cases"]
        u = r["inconclusive_cases"]
        threshold = r["threshold"]
        num, den = threshold["numerator"], threshold["denominator"]
        min_needed = (total * num + den - 1) // den
        metrics = [
            (
                f"{v} / {total}",
                tr("已证结构合格题 / 固定题数", "Confirmed valid / registered cases"),
            ),
            (r["invalid_cases"], tr("已证不合格题", "Invalid cases")),
            (u, tr("待证题", "Unresolved cases")),
            (
                f"{r['minimum_valid']} – {r['maximum_valid']}",
                tr("可能合格题数范围", "Possible valid-case count"),
            ),
        ]
        observed_calls = sum(
            c["call_count"] for c in r["cases"] if isinstance(c.get("call_count"), int)
        )
        metrics.append(
            (observed_calls, tr("已读调用条数", "Calls in reviewed responses"))
        )
        source = {
            "software-release": tr("软件版本记录", "Software release"),
            "synthetic": tr("合成演练", "Synthetic example"),
            "reference": tr("参考记录", "Reference evidence"),
        }.get(r["source"], r["source"])
        release = r.get("release_status")
        release_label = (
            tr(*STATES[release][:2])
            if release in STATES
            else tr("待证", "Inconclusive")
        )
        sources = [
            (
                tr("软件版本结构判据", "Software-release structural criterion"),
                release_label,
            ),
            (tr("证据来源", "Source"), source),
            (
                tr("模型与修订", "Model and revision"),
                f"{r['model']} / {r['model_revision']}",
            ),
            (tr("软件版本", "Software version"), r["software_version"]),
            (tr("套件", "Suite"), r["suite_id"]),
            (tr("运行编号", "Run"), r["run_id"]),
            (tr("规则版本", "Rule version"), r.get("rule_version")),
            (tr("登记摘要", "Registration SHA-256"), r["registration_sha256"]),
            (tr("工具目录摘要", "Catalogue SHA-256"), r["catalogue_sha256"]),
        ]
        if r.get("configuration_sha256"):
            sources.append(
                (tr("配置 SHA-256", "Configuration SHA-256"), r["configuration_sha256"])
            )
        for name, link in (r.get("evidence") or {}).items():
            if isinstance(link, dict) and _portable_ref(link.get("ref")):
                sources.append((name, link["ref"]))
        global_issues = r.get("issues") or []
        notice = " · ".join(
            self.reason(code) for code in global_issues if isinstance(code, str)
        )
        rows = sorted(
            r["cases"],
            key=lambda c: {"INVALID": 0, "INCONCLUSIVE": 1, "VALID": 2}[c["status"]],
        )
        copy = tr(
            "每道登记题只计一次，多个调用逐个检查。结构合格仅说明记录符合工具目录与该题的调用约束。答题意图、真实返回值与执行效果需要单独核验。",
            "Each registered case counts once; all calls are checked. Structural validity covers the catalogue and per-case call constraints. Intent, actual return values and execution outcomes require separate evidence.",
        )
        if r["source"] != "software-release":
            copy += " " + tr(
                "此来源用于演练或参考，发布判据保持待证。",
                "This source is for demonstration or reference; release remains inconclusive.",
            )
        threshold_copy = tr(
            f"登记门槛为 {num}/{den}，本题单至少需要 {min_needed} 道结构合格题。",
            f"The registered threshold is {num}/{den}; at least {min_needed} valid cases are required.",
        )
        if not r.get("threshold_possible", True):
            threshold_copy += " " + tr(
                f"即使剩余待证题全部合格，最多也只有 {r['maximum_valid']} 道。",
                f"Even if all unresolved cases are valid, the maximum is {r['maximum_valid']}.",
            )
        elif u and min_needed > v:
            threshold_copy += " " + tr(
                f"还需至少 {min_needed - v} 道待证题确认为合格，才可能达到门槛。",
                f"Additional cases that must be confirmed valid to reach the threshold: {min_needed - v}.",
            )
        template = Template(
            (
                Path(__file__).with_name("templates") / "tool-contract-report.html"
            ).read_text(encoding="utf-8")
        )
        return template.substitute(
            lang=tr("zh-CN", "en"),
            title=tr("工具调用结构评估单", "Tool-call structure report"),
            suite=escape(r["suite_id"]),
            ident=escape(f"{r['model']} · {r['model_revision']} · {r['run_id']}"),
            outcome=escape(source) + " · " + self.state(r["status"]),
            metrics='<div class="metrics">'
            + "".join(
                f"<div><strong>{escape(str(n))}</strong><span>{label}</span></div>"
                for n, label in metrics
            )
            + "</div>",
            threshold=threshold_copy,
            scope=copy,
            issues=f"<p>{escape(notice)}</p>" if notice else "",
            cases_title=tr("逐题检查", "Case details"),
            case_note=tr(
                "先列出不合格和待证题。参数位置按 JSON Pointer 表示，如 /quantity 代表顶层 quantity 字段。",
                "Invalid and unresolved cases appear first. Field locations use JSON Pointer; /quantity means the top-level quantity field.",
            ),
            cases="".join(self.case(row) for row in rows),
            evidence_title=tr("复核依据", "Review evidence"),
            evidence=_facts(sources),
        )


def render(report, *, language="zh"):
    if report.get("schema") != "simtrail.tool-contract-report/1":
        raise ValueError("Expected a tool-call structure report.")
    return Report(report, language).render()
