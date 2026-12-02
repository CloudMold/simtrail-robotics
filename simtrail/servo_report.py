"""Printable results for one received actuator or a set of planned bus assignments."""

from html import escape
from pathlib import Path
from string import Template


def _s(value):
    return "待确认" if value is None else escape(str(value))


def _table(head, rows):
    header = "".join(f'<th scope="col">{_s(h)}</th>' for h in head)
    body = "".join(
        "<tr>" + "".join(f"<td>{_s(v)}</td>" for v in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>"


ACTIONS = {
    "model_requirement_pending": "已读回型号、固件和地址。请从批准的物料清单确认具体型号，再进行选型验收。",
    "unsupported_readback_model": "仅保存了 PING 型号。该型号的控制表未验证，请核对供应商记录。",
    "identity_matches": "保存本次型号、读回地址和固件版本。把此件的登记交给装配地址检查。",
    "wrong_model": "核对实物铭牌和供货记录，把与选型不符的这只单件留待处理。",
    "no_response": "检查当前隔离支路、供电、地址、波特率和返回设置。保留原始记录后重新采集。",
    "identity_conflict": "两次读回内容矛盾，检查隔离和接线，重新采集。",
    "missing_trace": "登记后还需上传或采集该件的原始读回记录。",
    "duplicate_primary_id": "这些槽位拟接到同一段总线但地址相同。核对地址规划，处理后逐件复读，再核对实际接线。",
    "mixed_baudrates": "该段总线的读回速率不同。核对装配通信配置和线束分段。",
    "missing_bus_topology": "补齐批准的线束分段，并对照单件登记中选定的装配总线。",
    "missing_evidence": "补交该槽位对应的单件证据索引。",
    "missing_identity": "记录实物标签、批次和所属装配。",
    "missing_piece_tag": "补齐该件的独立标签证据并核对现场实际连接。",
    "reused_piece": "复查两个槽位的实物件标识，一只件只能占当前装配中的一个位置。",
    "reused_evidence": "逐件独立采集并关联到相应槽位。",
    "target_mismatch": "核对规划参数和实物读回值。",
}


def render(report):
    if report["schema"] == "simtrail.servo-roster-report/1":
        title = "装配总线规划核对"
        rows = []
        for slot in report["slots"]:
            measured = slot.get("observed") or {}
            rows.append(
                (
                    slot["slot_id"],
                    slot["piece_id"],
                    slot["bus_id"],
                    slot.get("expected_primary_id"),
                    measured.get("observed_id"),
                    measured.get("baudrate"),
                    slot["status"],
                )
            )
        content = _table(
            [
                "槽位",
                "实物标签",
                "规划总线",
                "指定地址",
                "读回地址",
                "读取速率 bps",
                "本槽结论",
            ],
            rows,
        )
        for issue in report["issues"]:
            content += f"<p><b>{_s(', '.join(issue['slots']))}</b> · {_s(issue['code'])} · {_s(ACTIONS.get(issue['code'], issue['next_action']))}</p>"
        note = "这里检查已登记的装配方案。实际接回线束后的通信、动作和机械限位仍需另外验收。"
    else:
        title = "舵机单件身份收检"
        content = _table(
            ["项目", "登记/读回"],
            [
                ("槽位 / 侧", f"{report['part_id']} / {report['side']}"),
                ("单件标签", report["piece_id"]),
                ("批次", report["lot_id"]),
                ("预期型号编号", report["expected_model_number"]),
                ("响应型号编号", report["observed_model_number"]),
                ("身份交叉核对", report.get("identity_crosscheck")),
                ("实物身份状态原因", report.get("physical_reason")),
                ("本次尝试的地址", report["target_id"]),
                ("控制表核实的地址", report["observed_id"]),
                ("舵机固件版本", report["observed_firmware_version"]),
                ("本次波特率 bps", report["baudrate"]),
                ("采集时的隔离支路", report["probe_bus_id"]),
                ("计划装回的总线", report["bus_id"]),
                ("标签照片核验", report["evidence"]["tag"]["status"]),
                ("采集时间", report["recorded_at"]),
                ("登记文件 SHA-256", report["registration_sha256"]),
            ],
        )
        content += _table(
            ["报文", "核对结果", "原因"],
            [
                (op.get("operation"), op.get("status"), op.get("reason"))
                for op in report["operations"]
            ],
        )
        content += f"<p>结果原因 · {_s(report['reason'])}</p><p>{_s(ACTIONS.get(report['reason'], '逐项核对原始报文、标签和隔离工装，再作判定。'))}</p>"
        note = "型号与地址是从通信读回的字段。位置、运动范围与机械质量需要独立测量。"
    tpl = Template(
        Path(__file__)
        .with_name("templates")
        .joinpath("servo-report.html")
        .read_text("utf-8")
    )
    return tpl.substitute(
        title=title,
        source=_s(report["source"]),
        unit=_s(report["unit_id"]),
        status=_s(report["status"]),
        physical=_s(report["physical_status"]),
        note=note,
        content=content,
    )
