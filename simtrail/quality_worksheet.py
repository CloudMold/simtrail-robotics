"""Render a blank, printable field worksheet from a selected quality plan."""

from html import escape
from pathlib import Path
from string import Template

from .quality import _expected, plan_digest, validate_plan

SOURCE_LABELS = {
    "hardware": "实物测量 / Hardware",
    "digital-design": "数字设计文件 / Digital design",
    "synthetic": "合成示例 / Synthetic",
    "software-release": "软件发布版本 / Software release",
}
STAT_LABELS = {
    "all": "每个样本 / every sample",
    "min": "最小值 / minimum",
    "max": "最大值 / maximum",
    "mean": "算术平均值 / arithmetic mean",
    "p90": "第 90 百分位（最近秩）/ nearest-rank p90",
    "p95": "第 95 百分位（最近秩）/ nearest-rank p95",
}


def _check(rule, number, trace):
    title = f"<h2>{number}. {escape(rule['label'])}</h2>"
    parts = [
        "<article>",
        title,
        f"<p class='trace'><code>{escape(rule['id'])}</code> · {trace}</p>",
        f"<p>依据 Basis · {escape(rule['basis'])}</p>",
    ]
    if rule["kind"] == "unresolved":
        parts += [
            "<p><strong>判据待定 / Unresolved criterion</strong> · INCONCLUSIVE</p>",
            "<p>先明确判据，再由负责人修订计划。Record the open decision and issue a revised plan.</p>",
            "<span class='write'>待确认事项与负责人 · Open question / owner<i class='line'></i></span>",
        ]
    elif rule["kind"] == "tool_contract":
        parts += [
            f"<p>冻结的工具目录与完整题集 / Release contract policy · <code>{rule['tool_contract_policy_sha256']}</code></p>",
            "<span class='write'>发布身份摘要 / Release identity digest<i class='line'></i></span>",
            "<span class='write'>原始答卷和工具契约索引 / Tool contract evidence index<i class='line'></i></span>",
        ]
    elif rule["kind"] == "static_weighing":
        parts += [
            f"<p>静态测量 / Static quantity · <code>{escape(rule['criterion'])}</code></p>",
            f"<p>批准的秤位和判据 / Weighing policy · <code>{rule['weighing_policy_sha256']}</code></p>",
            "<span class='write'>同一次称重、原始秤表和摆位照片 / Shared run, original readings and setup images<i class='line'></i></span>",
        ]
    elif rule["kind"] == "endurance":
        parts += [
            f"<p>冻结的连续运行策略 / Endurance policy · <code>{rule['endurance_policy_sha256']}</code></p>",
            "<span class='write'>配置、工作负载和供电 / Configuration, workload and power<i class='line'></i></span>",
            "<span class='write'>原始日志、采集起止和设备重启 / Raw trace, acquisition window and reboots<i class='line'></i></span>",
        ]
    elif rule["kind"] == "servo_identity":
        parts += [
            f"<p>单件舵机身份 / Isolated servo identity · {escape(rule['part_id'])} · {escape(rule['side'])}</p>",
            f"<p>冻结策略 / Station policy · <code>{rule['servo_policy_sha256']}</code></p>",
            "<span class='write'>实物标签编号与批号 / Specimen label and lot<i class='line'></i></span>",
            "<span class='write'>隔离读取记录索引 / Isolated query receipt index<i class='line'></i></span>",
            "<p>观察到的通信地址属于总线配置。用实物标签记录该件，用单独的总线清单检查地址冲突。<br>Identify the specimen by its label. Review address conflicts in a separate bus roster.</p>",
        ]
    elif rule["kind"] == "dimensional":
        parts += [
            f"<p>部件与侧别 Part / side · {escape(rule['part_id'])} · {escape(rule['side'])}</p>",
            f"<p>冻结的尺寸验收策略 / Station dimension policy · <code>{rule['dimensional_policy_sha256']}</code></p>",
            "<span class='write'>实物件编号 / Piece ID · 批号 / Lot<i class='line'></i></span>",
            "<span class='write'>原始尺寸记录索引 / Dimensional acquisition index<i class='line'></i></span>",
        ]
    elif rule["kind"] == "reader_batch":
        parts += [
            f"<p>登记策略 SHA-256 / Batch policy · <code>{rule['batch_policy_sha256']}</code></p>",
            "<p>从已登记批次的原始画面与判读单复算。Replay the registered trials and independent readings.</p>",
            "<span class='write'>批次索引文件 / Batch index reference<i class='line'></i></span>",
            "<span class='write'>现场记录 / Operator notes<i class='line'></i></span>",
        ]
    else:
        statistic = (
            STAT_LABELS[rule["stat"]]
            if rule["kind"] == "numeric"
            else "所有样本均符合期望 / every sample equals the expected value"
        )
        parts += [
            f"<p>判据 Criterion · <strong>{escape(_expected(rule))}</strong></p>",
            f"<p>统计 Statistic · {statistic}　最少样本 Minimum samples · {rule.get('min_samples', 1)}</p>",
        ]
        if "evidence_pointer" in rule:
            parts.append(
                f"<p>附件字段 JSON pointer · <code>{escape(rule['evidence_pointer'])}</code></p>"
            )
        if "evidence_schema" in rule:
            parts.append(
                f"<p>附件格式 Schema · <code>{escape(rule['evidence_schema'])}</code></p>"
            )
        if "observation_ms" in rule:
            parts.append(
                f"<p>观察窗口 Observation window · {rule['observation_ms']} ms</p>"
            )
        parts += [
            "<span class='write'>原始读数（按采集顺序，可另附表）· Raw readings in acquisition order<i class='line'></i></span>",
            "<span class='write'>原始附件相对路径 / 标识 · Attachment path or reference<i class='line'></i></span>",
            "<span class='write'>操作员记录（含异常）· Operator notes<i class='line'></i></span>",
        ]
    parts.append("</article>")
    return "\n".join(parts)


def render(plan):
    plan = validate_plan(plan)
    digest = plan_digest(plan)
    source = SOURCE_LABELS[plan["checks"][0]["source"]]
    trace = f"{source} · {escape(plan['stage'])} · <code>{digest[:12]}</code>"
    checks = "\n".join(
        _check(rule, i, trace) for i, rule in enumerate(plan["checks"], 1)
    )
    layout = Path(__file__).with_name("templates") / "worksheet.html"
    return Template(layout.read_text(encoding="utf-8")).substitute(
        **{
            k: escape(plan[k])
            for k in (
                "profile",
                "stage",
                "hardware_revision",
                "fixture_id",
                "fixture_revision",
            )
        },
        checks=checks,
        source=source,
        digest=digest,
    )
