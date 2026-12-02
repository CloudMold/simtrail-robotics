"""An offline, printable review of one assembly, its stations and repair history."""

import json
from html import escape
from pathlib import Path
from string import Template

from .quality_evidence import _portable_ref

STATES = {
    "PASS": ("符合", "Pass", "pass"),
    "FAIL": ("异常", "Fail", "fail"),
    "INCONCLUSIVE": ("待证", "Inconclusive", "pending"),
}
READINESS = {
    "READY_FOR_HUMAN_REVIEW": (
        "可交人工复核",
        "Ready for human review",
        "ready",
        "现有证据满足本版交审条件。请验收负责人核对原件和处置记录，再签署现场决定。",
        "The registered evidence meets this plan's review conditions. The responsible reviewer checks the originals and repair records before deciding release.",
    ),
    "BLOCKED": (
        "暂缓交审 · 已有异常",
        "Blocked by a failed check",
        "failed",
        "先处理下方异常和工位阻断项，再录入复测并重新生成交审单。",
        "Address the failed checks and station blockers below. Capture the retest and regenerate the dossier.",
    ),
    "HOLD": (
        "暂缓交审 · 证据待补",
        "On hold for evidence",
        "",
        "按下方待证项补齐对应实物和原始记录，再重新核验。",
        "Collect the missing item identities and original records for the pending checks, then rerun the review.",
    ),
    "EVIDENCE_ONLY": (
        "旁证归档 · 尚不能交实物复核",
        "Supporting evidence only",
        "",
        "这份材料可供设计和方法复核。实物交审还需有对应设备的必检计划与采集证据。",
        "These files support design or method review. Physical review requires a registered unit and its hardware inspection evidence.",
    ),
}
REASONS = {
    "unreviewed_registered_weighing": (
        "同一称重登记仍有必检量未纳入完整复核，请检查已登记判据。",
        "Required quantities from the same weighing registration still need explicit review.",
    ),
    "unreviewed_weighing_failure": (
        "同一称重登记中，未选的必检量已实测超限。",
        "An omitted required quantity in the same weighing registration has a verified failure.",
    ),
    "weighing_assembly_mismatch": (
        "称重原件的单台、配置、固件或适用范围与整机不符。",
        "The weighing receipt belongs to a different unit, configuration, firmware or scope.",
    ),
    "software_release_unverified": (
        "发布成绩未能从原件复算。",
        "The software release score could not be verified from its originals.",
    ),
    "software_release_mismatch": (
        "成绩所属型号或软件发布身份不匹配。",
        "The result belongs to another model or software release.",
    ),
    "installed_release_mismatch": (
        "本台实装发布与所选软件成绩版本不同。",
        "The installed release differs from the selected software evidence.",
    ),
    "installed_release_unverified": (
        "缺少与本机固件、配置及发布身份一致的部署回读。",
        "Verify the deployed release for this physical unit, firmware and configuration.",
    ),
    "installed_release_not_pinned": (
        "批准的装配配置尚未固定软件发布。",
        "The approved assembly configuration has no frozen software release.",
    ),
    "installed_release_confirmed": (
        "实装软件清单与批准发布一致。",
        "The installation manifest matches the approved release.",
    ),
    "endurance_assembly_mismatch": (
        "耐久记录的设备、配置、固件或范围与此整机不符。",
        "The endurance acquisition belongs to a different unit, configuration, firmware or inspection scope.",
    ),
    "as_built_mismatch": (
        "实装记录与已选配置不符，请核对下面的槽位和零件序号。",
        "The installed configuration differs from the approved one. Review the slots and serial numbers below.",
    ),
    "installation_identity_mismatch": (
        "实装原件的设备、运行批次或版本与本计划不一致。",
        "The installation evidence belongs to a different unit, run or revision.",
    ),
    "documented_slots_match": (
        "已记录的位置、序号和批次与配置相符。",
        "The documented placements and piece identities match the configuration.",
    ),
    "missing_installation": (
        "等待整机实装记录。",
        "The installation record is missing.",
    ),
    "missing_installation_slot": (
        "缺少此装配位置的实装记录。",
        "The slot has no installation record.",
    ),
    "installed_piece_mismatch": (
        "此位置登记的料号、侧别、序号或批次与配置不符。",
        "The installed part, side, serial or lot differs from the required configuration.",
    ),
    "duplicate_slot_record": (
        "同一装配位置有多条记录。",
        "Resolve duplicate records for this slot.",
    ),
    "missing_or_changed_installation_photo": (
        "此位置的实装照片缺失或已改变。",
        "The installation image for this slot is missing or has changed.",
    ),
    "unexpected_installed_slot": (
        "记录中出现未登记的装配位置。",
        "The installation contains an unregistered slot.",
    ),
    "missing_installed_identity": (
        "尚未核实该位置的零件编号或批次。",
        "The installed piece or lot is not established.",
    ),
    "reused_installation_photo": (
        "同一实装照片被多个位置复用。",
        "The same installation image is used for more than one placement.",
    ),
    "reused_piece": (
        "同一零件序号出现在多个位置。",
        "The same serialized piece is assigned to more than one slot.",
    ),
    "installation_evidence_unverified": (
        "实装配置原件尚未核验。",
        "The installation evidence could not be verified.",
    ),
    "installation_record_unverified": (
        "实装记录尚未与本机绑定。",
        "The installation record could not be bound to this assembly.",
    ),
    "installation_record_incomplete": (
        "实装记录尚未填写完整。",
        "Complete the installation record.",
    ),
    "assembly_label_unverified": (
        "整机铭牌照片尚未核实。",
        "The assembly label photograph has not been verified.",
    ),
    "recorded_configuration_mismatch": (
        "实装记录与批准配置不符。",
        "The recorded configuration differs from the approved one.",
    ),
    "unresolved_competing_history": (
        "存在其他未解决的档案链。",
        "An unresolved competing inspection history requires review.",
    ),
    "legacy_archive_unbound": (
        "旧档案缺少与本计划对应的工位或版本信息。",
        "The legacy archive lacks the station or revision binding required by this plan.",
    ),
    "invalid_retest_chain": (
        "无法核实复测记录与前次档案的关系。",
        "The retest lineage could not be verified.",
    ),
    "conflicting_piece_lots": (
        "同一零件编号对应多个批次。请核对标签和来料记录。",
        "The same piece ID appears under different lots. Check its label and receiving records.",
    ),
    "unlinked_failure_history": (
        "仍有未关联的异常记录。请确认维修复测对应的初检记录。",
        "An unresolved inspection is outside the selected chain. Link the correct parent and retest.",
    ),
    "piece_identity_unverified": (
        "原件不足以确认本件的序号和批次。",
        "The originals do not establish this piece and lot.",
    ),
    "prior_evidence_unavailable": (
        "先前的复测链原件缺失或与归档结果不一致。",
        "Original evidence for an earlier inspection is unavailable or disagrees with the archive.",
    ),
    "archived_replay_disagreement": (
        "重新核验的结果与归档结论不同。",
        "Replay differs from the recorded inspection.",
    ),
    "station_archive_unverified": (
        "工位档案的完整性未能核验。",
        "The station archive failed its integrity check.",
    ),
    "station_replay_failed": (
        "工位未能根据当前原件复原本次判定。",
        "The station could not reconstruct the decision from its current evidence.",
    ),
    "selected_check_inconclusive": (
        "本项证据尚不足以支持明确判定。",
        "This check has insufficient evidence for a decision.",
    ),
    "configuration_check_missing": (
        "缺少对应整机的实装配置核对项。",
        "Register a check of the installed configuration for this assembly.",
    ),
    "piece_scope_required": (
        "这个工位检查的是单个零件。请按实物件号登记，并与装机记录核对。",
        "This station checks one part. Register its piece ID and match it to the installation record.",
    ),
    "configuration_unverified": (
        "实装配置和已批准配置尚未完成核对。",
        "Verify the installed configuration against the approved configuration.",
    ),
    "reused_station_result": (
        "同一工位结果重复用于多个检查项，需核对各项的独立依据。",
        "One station result was reused. Verify the independent basis of each check.",
    ),
    "required_failure": ("有必检项已发现异常。", "A required check failed."),
    "station_failure": ("关联工位仍有异常。", "A linked station has a failure."),
    "required_evidence_missing": (
        "有必检项尚未形成可核验结论。",
        "Evidence is missing from a required check.",
    ),
    "awaiting_unit": (
        "尚未登记待验整机的唯一编号。",
        "Register the identity of the physical assembly.",
    ),
    "firmware_pending": (
        "待核对实机固件版本。",
        "Confirm the firmware installed on this unit.",
    ),
    "no_hardware_requirements": (
        "当前计划尚无实物必检项。",
        "This plan has no hardware requirements.",
    ),
    "no_unit_hardware_requirement": (
        "当前计划缺少针对整机本身的实物必检项。",
        "Register a hardware check on the assembled unit.",
    ),
    "human_review_required": (
        "由验收负责人复核并签署。",
        "The responsible reviewer must review and sign.",
    ),
    "method_pending": (
        "本项的验收方法或工位绑定尚未就绪。",
        "The inspection method or station binding is pending.",
    ),
    "awaiting_piece": (
        "尚未登记此位置的实物零件序号。",
        "Register the serial number of the piece in this slot.",
    ),
    "station_evidence_missing": (
        "尚缺本项所需的工位证据。",
        "The required station evidence is missing.",
    ),
    "station_evidence_unverified": (
        "本项工位证据未能核验。",
        "Station evidence could not be verified.",
    ),
    "whole_station_not_passed": (
        "本项所在工位仍有未通过的必检项。",
        "The whole station still has an unresolved or failed requirement.",
    ),
    "current_replay_verified": (
        "已按当前原件重放核验。",
        "Replay verified the current original evidence.",
    ),
    "selected_check_failed": ("所选检查项发现异常。", "The selected check failed."),
    "station_not_passed": (
        "同一工位还有未通过的检查项。",
        "Another check at this station still blocks review.",
    ),
    "original_evidence_unavailable": (
        "当前无法取得或核验原件。",
        "Original evidence is unavailable or could not be verified.",
    ),
    "current_record_incompatible": (
        "最新记录与预定设备或计划不匹配。",
        "The latest record does not match the registered identity or plan.",
    ),
    "ambiguous_latest": (
        "存在多条末次记录，需确认本件的有效复测链。",
        "Resolve the competing latest records for this piece.",
    ),
    "no_station_record": (
        "尚无匹配的工位档案。",
        "There is no matching station record.",
    ),
    "station_unavailable": (
        "暂时无法读取已登记工位。",
        "The configured station is unavailable.",
    ),
}


class Report:
    def __init__(self, language):
        if language not in ("zh", "en"):
            raise ValueError("Dossier language must be zh or en.")
        self.language = language

    def tr(self, zh, en):
        return en if self.language == "en" else zh

    def value(self, raw):
        if raw is None or raw == "":
            return self.tr("待确认", "Pending")
        if isinstance(raw, (dict, list)):
            return json.dumps(raw, ensure_ascii=False, sort_keys=True)
        return str(raw)

    def facts(self, rows):
        return (
            '<dl class="meta">'
            + "".join(
                f"<dt>{escape(label)}</dt><dd>{escape(self.value(v))}</dd>"
                for label, v in rows
            )
            + "</dl>"
        )

    def status(self, code):
        zh, en, cls = STATES.get(code, ("待核验", "Unverified", "pending"))
        return f'<span class="result {cls}">{self.tr(zh, en)}</span>'

    def reason(self, code):
        return self.tr(*REASONS[code]) if code in REASONS else self.value(code)

    def history(self, chain):
        if not chain:
            return ""
        tr = self.tr
        history = []
        for step in chain:
            name = (
                tr("复测", "Retest")
                if step.get("kind") == "retest"
                else tr("初检", "Initial inspection")
            )
            rows = [
                (tr("采集编号", "Run"), step.get("run_id")),
                (tr("采集时间", "Captured at"), step.get("captured_at")),
                (tr("档案编号", "Record ID"), step.get("record_id")),
            ]
            if step.get("parent_id"):
                rows.append((tr("前次档案", "Previous record"), step["parent_id"]))
            if step.get("action_note"):
                rows.append((tr("处置说明", "Corrective action"), step["action_note"]))
            if step.get("replayed_status") is not None and (
                step.get("replayed_status") != step.get("status")
                or step.get("replayed_station_status") != step.get("station_status")
            ):
                rows.append(
                    (
                        tr(
                            "原件现时重放（本项 / 整站）",
                            "Current replay (check / station)",
                        ),
                        " / ".join(
                            tr(
                                *STATES.get(step.get(k), ("待核验", "Unverified", ""))[
                                    :2
                                ]
                            )
                            for k in ("replayed_status", "replayed_station_status")
                        ),
                    )
                )
            selected = self.status(step.get("status"))
            station = self.status(step.get("station_status"))
            history.append(
                f"<li><strong>{name}</strong> · {tr('归档时本项', 'Archived check')} {selected} · {tr('工位', 'Station')} {station}{self.facts(rows)}</li>"
            )
        return f'<h4>{tr("初检与复测（由旧到新）", "Initial inspection and retests, oldest first")}</h4><ol class="sources">{"".join(history)}</ol>'

    def details(self, evidence):
        tr = self.tr
        methods = {
            "operator_reported": tr(
                "操作员填写读数", "Readings entered by the operator"
            ),
            "operator_worksheet": tr("操作员手工采集单", "Operator worksheet"),
            "instrument_export": tr("仪器导出原件", "Instrument export"),
            "reaudited_original_stl": tr(
                "从冻结版本的 STL 原件重新计算",
                "Recomputed from the pinned original STL",
            ),
            "matched_attachment_json": tr(
                "读数已与原始 JSON 的指定字段逐值核对",
                "Readings matched to the bound field in the original JSON",
            ),
            "replayed_endurance_trace": tr(
                "重放连续运行的原始遥测", "Replayed the original endurance telemetry"
            ),
            "replayed_tool_contract": tr(
                "从软件发布原件和完整题集复算",
                "Replayed from release artifacts and the complete tool-contract suite",
            ),
            "replayed_static_weighing": tr(
                "从秤表与实际摆位原件重算",
                "Replayed original scale readings and placement evidence",
            ),
            "replayed_isolated_servo": tr(
                "重放隔离总线的原始舵机回包",
                "Replayed the original isolated servo replies",
            ),
            "replayed_dimensional_acquisition": tr(
                "重放尺寸采集单及摆位原件",
                "Replayed the dimensional acquisition and setup evidence",
            ),
            "replayed_registered_reader_batch": tr(
                "重放预注册试次的原始帧及各轮标记",
                "Replayed registered frames and individual reader marks",
            ),
        }
        rows = []
        for key, label in (
            ("value_provenance", tr("读数出处", "Reading provenance")),
            ("acquisition_method", tr("采集方式", "Acquisition method")),
        ):
            v = evidence.get(key)
            if isinstance(v, str) and v:
                rows.append((label, methods.get(v, v)))
        identity = evidence.get("identity") or {}
        for k, zh, en in (
            ("unit_id", "原件中的设备", "Recorded unit"),
            ("piece_id", "实物序号", "Recorded piece"),
            ("lot_id", "实物批次", "Recorded lot"),
            ("firmware", "归档固件", "Recorded firmware"),
            ("fixture_id", "治具", "Fixture"),
            ("fixture_revision", "治具修订", "Fixture revision"),
        ):
            if identity.get(k) is not None:
                rows.append((tr(zh, en), identity[k]))
        release = evidence.get("software_release")
        if isinstance(release, dict):
            rows.extend(
                [
                    (
                        tr("发布身份 SHA-256", "Software release identity SHA-256"),
                        release["release_identity_sha256"],
                    ),
                    (
                        tr("测试软件版本", "Tested software version"),
                        release["software_version"],
                    ),
                    (
                        tr("推理模型修订", "Inference model revision"),
                        release["model_revision"],
                    ),
                    (
                        tr("工具目录 SHA-256", "Tool catalogue SHA-256"),
                        release["catalogue_sha256"],
                    ),
                    (
                        tr(
                            "规则通过 / 登记题数",
                            "Structurally valid / registered cases",
                        ),
                        f"{release['valid_cases']} / {release['expected_cases']}",
                    ),
                    (
                        tr("不符合 / 待证", "Invalid / inconclusive"),
                        f"{release['invalid_cases']} / {release['inconclusive_cases']}",
                    ),
                ]
            )
        measure = evidence.get("static_weighing")
        if isinstance(measure, dict):
            rows.extend(
                [
                    (tr("静态测量项", "Static quantity"), measure["criterion"]),
                    (
                        tr("测量框架 / 摆姿", "Measurement frame / pose"),
                        f"{measure['frame_id']} / {measure['pose_id']}",
                    ),
                    (
                        tr("载荷 / 电池", "Payload / battery"),
                        f"{measure['payload_id']} / {measure['battery_id']}",
                    ),
                    (
                        tr("原始采集编号", "Original acquisition ID"),
                        measure["acquisition_id"],
                    ),
                    (tr("摆位数", "Number of placements"), len(measure["setups"])),
                    (
                        tr("结论范围", "Finding scope"),
                        tr(
                            "静态竖向载荷与水平投影。重心高度和动态稳定性另行测量。",
                            "Static vertical loads and horizontal projection. Height and dynamic stability require separate measurements.",
                        ),
                    ),
                ]
            )
            missing = measure.get("unreviewed_registered_criteria")
            if missing:
                rows.append(
                    (
                        tr(
                            "同一采集仍未覆盖的必检量",
                            "Unreviewed required quantities in this acquisition",
                        ),
                        ", ".join(
                            f"{name} ({status})" for name, status in missing.items()
                        ),
                    )
                )
        run = evidence.get("endurance")
        if isinstance(run, dict):
            rows.extend(
                [
                    (
                        tr("耐久实测配置", "Endurance configuration"),
                        run["configuration"],
                    ),
                    (tr("耐久实测固件", "Endurance firmware"), run["firmware"]),
                    (
                        tr("采样覆盖秒数 / 计划秒数", "Covered / required seconds"),
                        f"{run['covered_ns'] / 1e9:g} / {run['duration_ns'] / 1e9:g}",
                    ),
                    (tr("采样缺口数", "Sampling gaps"), run["gap_count"]),
                    (
                        tr(
                            "已证实超限的必检通道",
                            "Required channels with confirmed violations",
                        ),
                        ", ".join(run["failed_channels"]) or tr("无", "None"),
                    ),
                ]
            )
        if not rows:
            return ""
        return f"<details><summary>{tr('证据如何取得', 'How the evidence was obtained')}</summary>{self.facts(rows)}</details>"

    def installation(self, report):
        if not isinstance(report, dict) or not report:
            return ""
        tr = self.tr
        parts = [
            f"<h4>{tr('实装配置核对', 'Installed configuration')}</h4><p>{self.status(report.get('status'))} · {escape(self.reason(report.get('reason')))}</p>"
        ]
        deployed = report.get("installed_software")
        if isinstance(deployed, dict):
            parts.append(
                f"<p>{tr('实装软件发布', 'Installed software release')} · {self.status(deployed.get('status'))} · {escape(self.reason(deployed.get('reason')))}</p>"
            )
            if deployed.get("release_identity_sha256"):
                parts.append(
                    self.facts(
                        [
                            (
                                tr("实际发布摘要", "Observed release identity"),
                                deployed["release_identity_sha256"],
                            )
                        ]
                    )
                )
        for slot in report.get("slots", []):
            expected, observed = slot.get("expected") or {}, slot.get("observed") or {}
            rows = []
            for k, zh, en in (
                ("part_id", "料号", "Part"),
                ("side", "侧别", "Side"),
                ("piece_id", "序号", "Serial"),
                ("lot_id", "批次", "Lot"),
            ):
                rows.append(
                    (
                        tr(zh, en),
                        f"{self.value(expected.get(k))} → {self.value(observed.get(k))}",
                    )
                )
            picture = slot.get("installed_photo") or {}
            if _portable_ref(picture.get("ref")):
                rows.append((tr("实装照片", "Installation image"), picture["ref"]))
                if picture.get("sha256"):
                    rows.append(("SHA-256", picture["sha256"]))
            problems = " ".join(
                self.reason(i.get("reason")) for i in slot.get("issues", [])
            )
            parts.append(
                f"<details><summary>{tr('位置', 'Slot')} {escape(self.value(slot.get('slot_id')))} · {self.status(slot.get('status'))}</summary><p>{tr('批准配置 → 实装记录', 'Approved configuration → installation record')}</p>{self.facts(rows)}<p>{escape(problems)}</p></details>"
            )
        return "".join(parts)

    def requirement(self, item, index):
        tr = self.tr
        ev = item.get("evidence") or {}
        bound = item.get("binding") or {}
        status = item["status"]
        parts = [
            f'<article class="requirement" id="req-{index}"><div class="headline"><h3>{escape(item["label"])}</h3>{self.status(status)}</div>',
            f"<p>{escape(self.reason(item.get('reason')))}</p>",
        ]
        if item.get("pending_reason"):
            parts.append(f"<p>{escape(item['pending_reason'])}</p>")
        if (
            item.get("selected_status") is not None
            or item.get("station_status") is not None
        ):
            parts.append(
                f"<p>{tr('当前原件重放', 'Current replay')} · {tr('本项', 'Selected check')} {self.status(item.get('selected_status'))} · {tr('整站', 'Whole station')} {self.status(item.get('station_status'))}</p>"
            )
        if status != "PASS":
            parts.append(
                f'<p class="action"><strong>{tr("下一步", "Next action")}</strong>　{escape(self.value(item.get("action")))} · {tr("负责人", "Owner")}　{escape(self.value(item.get("owner")))}</p>'
            )
        scope = {
            "unit": tr("整机", "Whole unit"),
            "release": tr("软件发布版本", "Software release"),
            "piece": tr("零件", "Individual piece"),
            "reference": tr("参考", "Reference"),
        }.get(item.get("scope"), item.get("scope"))
        rows = [
            (tr("检查编号", "Requirement"), item["id"]),
            (tr("验收阶段", "Stage"), item.get("stage")),
            (tr("对象", "Scope"), scope),
        ]
        if item.get("piece_id"):
            rows.append((tr("零件编号", "Piece ID"), item["piece_id"]))
        if status == "PASS" and item.get("owner"):
            rows.append((tr("负责人", "Owner"), item["owner"]))
        rows.extend(
            (tr(zh, en), bound[k])
            for k, zh, en in (
                ("station", "工位", "Station"),
                ("profile", "工位配方", "Station profile"),
                ("check_id", "工位检查项", "Station check"),
                ("plan_sha256", "工位计划 SHA-256", "Station plan SHA-256"),
            )
            if bound.get(k) is not None
        )
        if ev.get("mismatches"):
            rows.append(
                (tr("不匹配字段", "Incompatible fields"), ", ".join(ev["mismatches"]))
            )
        if ev.get("conflicting_lots"):
            rows.append(
                (tr("冲突批次", "Conflicting lots"), ", ".join(ev["conflicting_lots"]))
            )
        if ev.get("conflicting_record_ids"):
            rows.append(
                (
                    tr("冲突档案编号", "Competing record IDs"),
                    ", ".join(ev["conflicting_record_ids"]),
                )
            )
        if item.get("record_id"):
            rows.append((tr("当前选定档案", "Selected record"), item["record_id"]))
        for k, zh, en in (
            ("evidence_ref", "原件相对路径", "Original evidence reference"),
            ("evidence_sha256", "原件 SHA-256", "Original evidence SHA-256"),
        ):
            if ev.get(k) and (k != "evidence_ref" or _portable_ref(ev[k])):
                rows.append((tr(zh, en), ev[k]))
        parts.extend(
            (
                self.facts(rows),
                self.details(ev),
                self.installation(ev.get("as_built")),
                self.history(item.get("chain") or []),
                "</article>",
            )
        )
        return "".join(parts)

    def render(self, report):
        tr = self.tr
        d = READINESS[report["status"]]
        rows = list(enumerate(report["requirements"], 1))
        hardware = sorted(
            ((i, r) for i, r in rows if r["source"] == "hardware"),
            key=lambda pair: {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}[
                pair[1]["status"]
            ],
        )
        counts = report["by_source"].get("hardware", {})
        metrics = [
            (
                f"{counts.get('PASS', 0)} / {len(hardware)}",
                tr("实物必检项已核实符合", "Hardware checks verified and passed"),
            ),
            (counts.get("FAIL", 0), tr("实物项异常", "Failed hardware checks")),
            (
                counts.get("INCONCLUSIVE", 0),
                tr("实物项待证", "Pending hardware checks"),
            ),
        ]
        if not hardware:
            metrics = [(0, tr("已登记的实物必检项", "Registered hardware checks"))]
        required, references = [], []
        for source, required_heading, ref_heading in (
            (
                "software-release",
                tr("同版软件必检项", "Required software-release checks"),
                tr("软件版本旁证", "Supporting release evidence"),
            ),
            (
                "digital-design",
                tr("数字设计必检项", "Required design checks"),
                tr("数字设计旁证", "Supporting design evidence"),
            ),
            (
                "synthetic",
                tr("合成演练必检项", "Required synthetic checks"),
                tr("合成演练旁证", "Supporting synthetic evidence"),
            ),
        ):
            for use, collection, heading, note in (
                (
                    "required",
                    required,
                    required_heading,
                    tr(
                        "本版计划要求完成这些检查。实物进度单独按硬件采集计算。",
                        "These checks are required by the plan. Hardware coverage is measured separately.",
                    ),
                ),
                (
                    "reference",
                    references,
                    ref_heading,
                    tr(
                        "供定位问题时参考。此处结果不计入必检进度。",
                        "These supporting results are available for diagnosis and are excluded from required coverage.",
                    ),
                ),
            ):
                group = [
                    (i, r)
                    for i, r in rows
                    if r["source"] == source and r.get("use", "required") == use
                ]
                group.sort(
                    key=lambda pair: {"FAIL": 0, "INCONCLUSIVE": 1, "PASS": 2}[
                        pair[1]["status"]
                    ]
                )
                if group:
                    collection.append(
                        f'<section class="panel"><h2>{heading} · {len(group)}</h2><p class="muted">{note}</p>'
                        + "".join(self.requirement(r, i) for i, r in group)
                        + "</section>"
                    )
        firmware = report.get("firmware")
        if isinstance(firmware, dict):
            firmware = {
                "exact": firmware.get("value"),
                "pending": tr("等待实机确认", "Pending physical confirmation"),
                "not-applicable": tr("不适用", "Not applicable"),
            }.get(firmware.get("mode"), firmware.get("value"))
        ready = READINESS[report["physical_status"]]
        basis = self.facts(
            [
                (
                    tr("整机计划 SHA-256", "Assembly plan SHA-256"),
                    report["plan_sha256"],
                ),
                (tr("实物交审状态", "Physical review status"), tr(ready[0], ready[1])),
            ]
        )
        if report.get("configuration_requirement_id") or report.get(
            "configuration_sha256"
        ):
            basis += self.facts(
                [
                    (
                        tr("实装配置检查项", "Installed configuration check"),
                        report.get("configuration_requirement_id"),
                    ),
                    (
                        tr("配置文件 SHA-256", "Configuration SHA-256"),
                        report.get("configuration_sha256"),
                    ),
                ]
            )
        why = " ".join(self.reason(c) for c in report.get("readiness_reasons", []))
        template = Template(
            (Path(__file__).with_name("templates") / "dossier-report.html").read_text(
                encoding="utf-8"
            )
        )
        return template.substitute(
            language=tr("zh-CN", "en"),
            title=tr("整机验收交审单", "Assembly acceptance dossier"),
            unit_label=tr("设备", "Unit"),
            revision_label=tr("硬件修订", "Hardware revision"),
            requirements_label=tr("全部实物必检项", "Required hardware checks"),
            basis_label=tr("交审依据", "Review basis"),
            unit=escape(self.value(report.get("unit_id"))),
            revision=escape(self.value(report.get("hardware_revision"))),
            identity=self.facts(
                [
                    (tr("机型", "Model"), report.get("model")),
                    (tr("配置", "Configuration"), report.get("configuration")),
                    (tr("固件", "Firmware"), firmware),
                ]
            ),
            decision=(
                (
                    tr(
                        "暂缓交审 · 非实物必检出现异常",
                        "Blocked by a required non-hardware check",
                    )
                    if "software-release" in report["by_source"]
                    else tr(
                        "暂缓交审 · 设计或合成必检出现异常",
                        "Blocked by a required design or synthetic check",
                    )
                )
                if not hardware and report["status"] == "BLOCKED"
                else tr(d[0], d[1])
            ),
            tone=d[2],
            decision_text=tr(d[3], d[4]),
            counts="".join(
                f"<div><strong>{escape(str(n))}</strong>{label}</div>"
                for n, label in metrics
            ),
            queue=f'<p class="muted">{escape(why)}</p>' if why else "",
            requirements="".join(self.requirement(r, i) for i, r in hardware)
            or f"<p>{tr('当前计划尚未登记实物必检项。', 'This plan has no required hardware checks.')}</p>",
            context="".join(required + references),
            basis=basis,
        )


def render(report, *, language="zh"):
    """Render a verified dossier report without network requests, scripts or external assets."""
    if report.get("schema") != "simtrail.dossier-report/1":
        raise ValueError("Expected an assembly dossier report.")
    return Report(language).render(report)
