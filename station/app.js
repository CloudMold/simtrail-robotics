const $ = (id) => document.getElementById(id);
const text = {
  zh: {
    title: "本地质量工作台",
    intro: "按当前工位的计划检查采集记录与证据附件，修正后可复测同一设备。",
    example: "公开体检示例",
    connect: "正在检查本地工位",
    localSetup: "启动本地工位",
    publicSetup: "在本机打开工作台",
    unavailable: "暂时无法连接工位",
    offlineHint: "请确认本机服务正在运行，并以 --plan 指定验收计划。",
    publicHint: "公开网页提供启动说明。设备记录、附件和账本由你在本机管理。",
    emptyHint: "此服务尚未加载验收计划。按下面的命令启动自己的工位。",
    paths:
      "在本机用实际计划文件、证据目录及账本路径替换示例路径，再打开终端显示的工作台地址。",
    retry: "重新连接",
    activePlan: "当前验收计划",
    required: "本阶段必检项",
    template: "下载空白采集模板 ↓",
    capture: "采集与复测",
    choose: "选择本地采集 JSON",
    fileHint: "选择文件后，点击评估或保存才会将原始采集发送到此本机工位。",
    evaluate: "评估本次采集",
    initial: "保存为初检",
    retest: "登记复测",
    parent: "前次记录编号",
    action: "本次处理说明（选填）",
    saveRetest: "比较并保存复测",
    assessment: "本次采集报告",
    archivedReport: "归档报告",
    viewReport: "查看归档报告",
    changeNote: "处理说明",
    comparisonOutcome: "前后结论",
    download: "导出 JSON ↓",
    checks: "检查明细",
    history: "设备历史",
    serial: "设备序列号",
    search: "查询历史",
    profile: "机型配方",
    hardware_revision: "硬件修订",
    fixture_id: "治具",
    fixture_revision: "治具修订",
    stage: "验收阶段",
    source: "证据来源",
    firmware: "固件",
    run_id: "采集批次",
    recorded_at: "采集时间",
    recipe_sha256: "配方摘要",
    record_id: "账本记录编号",
    writable: "归档和复测仅写入启动时选定的本地账本。",
    readOnly: "当前工位只评估采集。添加 --ledger 参数后可归档和复测。",
    pending: "正在处理…",
    sampleReady: "已选择文件，等待操作。",
    doneEval: "评估完成，尚未归档。",
    doneSaved: "记录已存入本地账本。",
    fileError: "请选择 1 至 2,000,000 字节的 JSON 采集文件。",
    badFile: "文件必须是有效的 JSON 对象。",
    badResponse: "本地工位返回了无法显示的数据。",
    missing: "未提供",
    PASS: "符合配方",
    FAIL: "发现异常",
    INCONCLUSIVE: "证据不足",
    reason: "判定依据",
    expected: "预期",
    measured: "实测",
    reader_batch_incomplete: "已核验所提交的证据。请补齐下方列出的试次或判读。若需再次采集，请另行登记新批次。",
    "software-release": "软件发布版本",
    releaseIdentity: "软件发布身份摘要", releaseHistory: "发布版本历史", releaseChecker: "评分器", releaseRule: "评分规则版本",
    release_artifact_missing: "缺少独立的发布原件。现有答卷计数可供复核。",
    tool_contract_incomplete_suite: "完整登记题集仍有待证项。请使用本版本的原始应答完成复核。",
    releaseScopeNote: "本记录属于此软件发布。整机交审还需实际设备的部署回读和硬件验收结果。",
    tool_contract_criterion: "已重放登记题集，逐题核对发布版本的原始工具调用。",
    replayed_tool_contract: "从原始答卷与工具目录复算",
    contractVersion: "测试软件版本", contractModel: "推理模型修订", contractSuite: "登记题集",
    contractCounts: "规则通过 / 总题数", contractGaps: "不符合 / 待证", contractThreshold: "预定通过门槛", contractCatalogue: "工具目录 SHA-256",
    static_weighing_criterion: "从同一批秤表和摆位原件复算此项静态量。",
    replayed_static_weighing: "以原始竖向载荷、秤位和摆位证据计算",
    unqualified_static_weighing: "原始读数已读取，支持该项的证据仍待核",
    weighing_evidence_changed: "原始读数已保留。请补回缺失或变化的校准、摆位或接触原件。",
    mass_mg: "总质量", cop_x_um: "水平载荷中心 X", cop_y_um: "水平载荷中心 Y", margin_um: "到实测接触边界的裕度",
    operator_transcription: "操作员抄录原始秤表",
    weighQuantity: "静态测量项", weighLimits: "批准的限值", weighInterval: "测量区间", weighPlacement: "摆位",
    weighSupport: "坐标系 / 姿态", weighLoad: "载荷 / 电池", weighScope: "测量范围",
    weighNote: "静态竖向载荷与水平投影。重心高度和单脚动态需要单独测量。",
    missing_or_invalid_force_reading: "缺少有效秤表读数", negative_net_reaction: "扣除自重后出现负载荷，需检查秤与摆位",
    unverified_support_calibration: "该秤的校准原件待核", unverified_support_coordinates: "秤位坐标原件待核",
    unverified_measured_footprint: "缺少实测接触范围的有效原件", cad_reference_only: "当前接触范围来自设计资料",
    missing_zero_recheck: "缺少复零读数", criterion_limits_unknown: "此项工程限值尚未确定",
    criterion_unapproved: "此项限值待批准", weighing_setup_unverified: "摆位待核",
    outside_limits: "测量区间在限值外", within_limits: "测量区间在限值内",
    repeated_placement_agreement: "重复独立摆位的结果一致", insufficient_placements: "独立摆位次数不足",
    placement_disagreement_or_missing_evidence: "重复摆位不一致，或缺少本项所需原件", source_integrity_failure: "所引用原件未通过核验",
    weighRun: "各静态量共用的采集编号", weighSetups: "有效摆位 / 要求次数", weighMissing: "待证", reference_only_weighing_quantity: "此量只登记为参考，还没有批准的必检判据",
    endurance_criterion: "已按登记的运行时窗、采样证据和通道条件重算。",
    replayed_endurance_trace: "重放该设备的原始耐久遥测",
    enduranceCoverage: "有效覆盖 / 计划时长", enduranceComplete: "连续覆盖已证实", endurancePartial: "连续覆盖不足",
    enduranceGaps: "缺口数 / 最长缺口", enduranceFailed: "已证实超限的必检通道", enduranceNone: "尚无已证实超限",
    enduranceGapExamples: "缺口示例（距开始）", enduranceEventExamples: "事件示例（距开始）", enduranceExactValue: "请查原始日志中的完整整数",
    enduranceCadence: "允许的最长采样间隔",
    coverage_incomplete: "缺少完整窗口", sampling_gap_exceeded: "采样间隔过长", sequence_gap: "采样序号中断",
    incomplete_end_receipt: "缺少完整收尾", start_sample_missing: "缺少起点样本", end_sample_missing: "缺少终点样本",
    boot_changed_or_unknown: "设备重启或启动标识不明", counter_reset_or_epoch_changed: "计数器重置或代次改变",
    channel_method_unqualified: "通道方法待核", threshold_unapproved: "阈值待批准", threshold_unspecified: "阈值未确定",
    operating_conditions_unconfirmed: "运行工况待证", channel_invalid: "通道读数无效",
    enduranceChannel: "通道", enduranceCount: "起点 → 末次累计值", enduranceRange: "窗口内增量下界 / 上界",
    enduranceGauge: "实测最小 / 最大", enduranceLimit: "登记限值", enduranceEvidence: "限制与缺项", enduranceEvents: "已记录事件",
    enduranceWork: "工作负载 / 供电 / 环境", enduranceRequired: "必检", enduranceReference: "参考",
    servo_identity_criterion: "按隔离工位的原始应答，核对这一件舵机的型号。",
    replayed_isolated_servo: "原始收发记录复算",
    servoTarget: "本次查询地址", servoBaud: "查询波特率",
    model_requirement_pending: "已读回单件身份，批准型号待确认", unsupported_readback_model: "已收到型号应答，该型号的控制表未核对",
    identity_matches: "有效应答的型号符合登记要求", wrong_model: "有效应答的型号与登记要求不同",
    no_response: "在观察窗口内没有收到应答", crc_mismatch: "应答校验和不符，请核对连接后重新读取",
    device_status_error: "设备返回错误状态，身份待复核", device_alert: "设备返回告警，身份待复核",
    missing_specimen_label_evidence: "缺少实物标签证据，请先将本次记录关联到被测实物",
    servoExpected: "登记型号编号", servoObserved: "读到的型号编号", servoAddress: "读到的总线地址",
    servoFirmware: "舵机固件版本", servoBranch: "隔离工位支路", servoBus: "计划装配总线",
    servoReason: "身份核验结果", servoScope: "本项范围", servoScopeValue: "单件隔离读取。整机地址分配另查总线清单。",
    servoTrace: "原始收发记录 SHA-256", servoAcquisition: "采集编号",
    dimensional_criterion: "已核验原件，按冻结的尺寸计划逐轴判断。",
    replayed_dimensional_acquisition: "从原始模型、摆位和尺寸读数复算",
    dimPart: "部件 / 侧别", dimCadDigest: "参考模型 SHA-256", dimPolicyDigest: "冻结策略 SHA-256", dimCaptureDigest: "原始测量表 SHA-256",
    dimPiece: "本件编号", dimLot: "批号", dimInstrument: "量具",
    dimAxis: "测量轴", dimNominal: "送印名义尺寸", dimLimits: "计划限值（含端点）",
    dimSetups: "已核摆位 / 要求", dimSpread: "重复读数极差", dimRead: "摆位 / 读数",
    operator_worksheet: "操作员录入", instrument_export: "核对后的仪器导出文件", dimMethod: "原始读数来源",
    dimValue: "原始读数", dimDeviation: "与名义尺寸的偏差", dimInterval: "测量区间",
    dimPending: "尚无批准的限值", dimUnknown: "待确认", dimUncertainty: "测量不确定度",
    dimIssues: "待处理事项", dimInstructions: "测量方法",
    unknown_tolerance: "工程限值尚未确定", unverified_tolerance: "待提供批准的公差依据",
    unverified_print_job: "待核实实际送印资料", unverified_calibration: "待核量具校准",
    unknown_cad_unit: "待确认模型单位", unknown_print_scale: "待确认送印缩放",
    unknown_uncertainty: "待确认测量不确定度", unverified_setup: "待核摆位原件",
    insufficient_independent_setups: "需补独立摆位", inconsistent_repeats: "重复摆位的读数相互冲突",
    uncertainty_overlaps_limit: "测量区间跨过限值", missing_readings: "没有该轴读数",
    batchTrials: "有效试次 / 登记试次",
    batchReaders: "有有效读数的读者 / 登记人数",
    batchRounds: "每人轮数",
    batchReads: "有效读数 / 预期读数",
    batchInterval: "响应时间区间",
    batchNoInterval: "证据不足，暂无法计算",
    batchDeadline: "验收时限",
    batchPending: "待补试次",
    missing_trial: "补采集与判读",
    incomplete_readings: "补齐可评分的判读",
    registeredAt: "登记时间",
    registrationDigest: "登记文件 SHA-256",
    replayed_registered_reader_batch: "按本机登记从原始画面和判读单复算",
    within_rule: "读数符合当前验收标准。",
    outside_rule: "读数超出当前验收标准。请核对预期范围与实测值。",
    criterion_unresolved: "本项尚缺验收标准，需要先确认标准并更新计划。",
    missing_or_invalid_observation: "本项缺少完整采集记录。",
    observation_identity: "读数来源或采集批次与本次记录不一致。",
    unit_mismatch: "读数的单位与计划不一致。",
    unverified_artifact: "原始证据校验未通过，请检查下面的附件与校验原因。",
    sample_count: "采样数量不符合计划要求。",
    invalid_value: "读数类型与本项要求不符。",
    awaiting_identified_capture:
      "请先提供与当前计划匹配的设备、批次和采集记录，再判定本项。",
    capture_identity: "采集格式、设备修订、证据来源、批次或计划摘要不匹配。",
    evidence: "证据摘要",
    sourceNote: "本报告供人工复核，最终放行由验收人员决定。",
    basis: "标准来源",
    provenance: "读数来源",
    reaudited_original_stl: "从冻结版本的 STL 原件重新计算",
    matched_attachment_json: "已与附件中的读数核对",
    operator_reported: "由采集记录填报",
    VERIFIED: "校验通过",
    UNVERIFIED: "未通过校验",
    ref: "附件",
    sha256: "SHA-256",
    pointer: "附件内字段",
    changed: "状态变化",
    unchanged: "状态未变",
    noRows: "没有找到此设备的记录。",
    useParent: "选为复测基线",
    picked: "已选择前次记录。请选择本次新采集并登记复测。",
    initialKind: "初检",
    retestKind: "复测",
    historyRows: "条记录",
    hardware: "实物",
    synthetic: "合成",
    "digital-design": "数字设计",
  },
  en: {
    title: "Local quality station",
    intro:
      "Evaluate a capture and its evidence against the loaded plan, then compare a retest of the same unit.",
    example: "Public inspection demo",
    connect: "Checking the local station",
    localSetup: "Start a local station",
    publicSetup: "Open the station on your computer",
    unavailable: "Station unavailable",
    offlineHint:
      "Check that the local server is running with an inspection plan selected using --plan.",
    publicHint:
      "This public page provides setup instructions. Device evidence and the ledger stay on your computer.",
    emptyHint:
      "This server has no inspection plan loaded. Start your own station with the command below.",
    paths:
      "Replace the example paths with your plan, evidence directory and ledger. Open the station address printed in the terminal.",
    retry: "Reconnect",
    activePlan: "Loaded inspection plan",
    required: "Required checks for this stage",
    template: "Download capture template ↓",
    capture: "Capture and retest",
    choose: "Select local capture JSON",
    fileHint:
      "A file is sent to this local station only when you choose Evaluate or Save.",
    evaluate: "Evaluate capture",
    initial: "Save as initial inspection",
    retest: "Record a retest",
    parent: "Previous record ID",
    action: "Correction note (optional)",
    saveRetest: "Compare and save retest",
    assessment: "Current capture report",
    archivedReport: "Archived inspection report",
    viewReport: "View archived report",
    changeNote: "Correction note",
    comparisonOutcome: "Before and after",
    download: "Export JSON ↓",
    checks: "Check results",
    history: "Device history",
    serial: "Unit serial",
    search: "Find records",
    profile: "Profile",
    hardware_revision: "Hardware revision",
    fixture_id: "Fixture",
    fixture_revision: "Fixture revision",
    stage: "Stage",
    source: "Evidence source",
    firmware: "Firmware",
    run_id: "Capture run",
    recorded_at: "Captured at",
    recipe_sha256: "Plan digest",
    record_id: "Ledger record ID",
    writable: "Saving uses the local ledger chosen at startup.",
    readOnly:
      "This station is evaluation-only. Start with --ledger to save records and retest.",
    pending: "Working…",
    sampleReady: "File selected. Choose an action.",
    doneEval: "Evaluation complete. No ledger record saved.",
    doneSaved: "Saved in the local ledger.",
    fileError: "Choose a JSON capture file between 1 and 2,000,000 bytes.",
    badFile: "The capture must be a valid JSON object.",
    awaiting_identified_capture:
      "Provide an identified capture for this unit and the selected plan to evaluate this check.",
    badResponse: "Unsupported response from the local station.",
    missing: "Missing",
    PASS: "Pass",
    FAIL: "Fail",
    INCONCLUSIVE: "Inconclusive",
    reason: "Reason",
    expected: "Expected",
    measured: "Measured",
    reader_batch_incomplete: "The submitted evidence has been verified. Complete the listed trials or readings. Register a fresh run if recording again.",
    "software-release": "Software release",
    releaseIdentity: "Software release identity digest", releaseHistory: "Release history", releaseChecker: "Scorer", releaseRule: "Scoring rule version",
    release_artifact_missing: "Supply the independent release artifact. Submitted response counts remain available.",
    tool_contract_incomplete_suite: "The registered suite has inconclusive cases. Verify this release's original responses.",
    releaseScopeNote: "This record applies to the software release. Unit review requires the actual deployment readback and hardware inspections.",
    tool_contract_criterion: "Replayed the complete registered suite against the release's original tool calls.",
    replayed_tool_contract: "Recomputed from original responses and tool catalogue",
    contractVersion: "Tested software version", contractModel: "Inference model revision", contractSuite: "Registered suite",
    contractCounts: "Structurally valid / registered cases", contractGaps: "Invalid / inconclusive", contractThreshold: "Registered threshold", contractCatalogue: "Catalogue SHA-256",
    static_weighing_criterion: "Replayed the same original scale readings and placement evidence for this static quantity.",
    replayed_static_weighing: "Computed from original vertical loads, scale locations and setup evidence",
    unqualified_static_weighing: "Raw readings retained; supporting evidence still needs verification",
    weighing_evidence_changed: "Original readings are available. Restore missing or changed qualification, placement or contact evidence.",
    mass_mg: "Total mass", cop_x_um: "Horizontal center of pressure X", cop_y_um: "Horizontal center of pressure Y", margin_um: "Margin to the measured contact boundary",
    operator_transcription: "Operator-transcribed scale readings",
    weighQuantity: "Static quantity", weighLimits: "Approved limits", weighInterval: "Measured interval", weighPlacement: "Placement",
    weighSupport: "Frame / pose", weighLoad: "Payload / battery", weighScope: "Scope",
    weighNote: "Static vertical loads and horizontal projection. Height and dynamic single-foot behavior require separate measurements.",
    missing_or_invalid_force_reading: "Missing valid original scale readings", negative_net_reaction: "Negative net load. Check the scale and placement",
    unverified_support_calibration: "Verify scale calibration", unverified_support_coordinates: "Verify the scale coordinates",
    unverified_measured_footprint: "Verify measured footprint evidence", cad_reference_only: "Footprint is a design reference",
    missing_zero_recheck: "Missing post-measurement zero check", criterion_limits_unknown: "Engineering limits pending",
    criterion_unapproved: "Limit approval pending", weighing_setup_unverified: "Unverified placement",
    outside_limits: "Interval outside limits", within_limits: "Interval within limits",
    repeated_placement_agreement: "Independent placements agree", insufficient_placements: "More independent placements are required",
    placement_disagreement_or_missing_evidence: "Placements disagree or required evidence is missing", source_integrity_failure: "Original evidence could not be verified",
    weighRun: "Acquisition shared by these quantities", weighSetups: "Eligible / required placements", weighMissing: "Pending evidence", reference_only_weighing_quantity: "This quantity is registered for reference only",
    endurance_criterion: "Replayed the registered time window, telemetry and channel conditions.",
    replayed_endurance_trace: "Replayed this unit's original endurance telemetry",
    enduranceCoverage: "Covered / required duration", enduranceComplete: "Continuous coverage established", endurancePartial: "Continuous coverage incomplete",
    enduranceGaps: "Gaps / longest uncovered interval", enduranceFailed: "Required channels with confirmed violations", enduranceNone: "No confirmed violation yet",
    enduranceGapExamples: "Sample gaps (relative to start)", enduranceEventExamples: "Sample events (relative to start)", enduranceExactValue: "See the original trace for the exact integer",
    enduranceCadence: "Maximum allowed sampling interval",
    coverage_incomplete: "Incomplete window", sampling_gap_exceeded: "Sampling interval exceeded", sequence_gap: "Missing sample sequence",
    incomplete_end_receipt: "Incomplete closing record", start_sample_missing: "Missing initial sample", end_sample_missing: "Missing final sample",
    boot_changed_or_unknown: "Device restarted or boot ID unknown", counter_reset_or_epoch_changed: "Counter reset or epoch changed",
    channel_method_unqualified: "Channel method unqualified", threshold_unapproved: "Threshold approval missing", threshold_unspecified: "Threshold unspecified",
    operating_conditions_unconfirmed: "Operating conditions unconfirmed", channel_invalid: "Invalid channel reading",
    enduranceChannel: "Channel", enduranceCount: "Initial → final counter", enduranceRange: "In-window increment lower / upper bound",
    enduranceGauge: "Observed minimum / maximum", enduranceLimit: "Registered limit", enduranceEvidence: "Limitations", enduranceEvents: "Events recorded",
    enduranceWork: "Workload / power / environment", enduranceRequired: "Required", enduranceReference: "Reference",
    servo_identity_criterion: "Check this labeled servo model using its original isolated query.",
    replayed_isolated_servo: "Recomputed from original transmitted and received bytes",
    servoTarget: "Address queried", servoBaud: "Query baud rate",
    model_requirement_pending: "Device identity read; required model pending", unsupported_readback_model: "PING model received; control table unverified",
    identity_matches: "Valid response matches the required model", wrong_model: "Valid response identifies a different model",
    no_response: "No response in the observation window", crc_mismatch: "Response checksum mismatch. Check the connection and read again.",
    device_status_error: "Device returned an error status. Repeat the identity check.", device_alert: "Device returned an alert. Repeat the identity check.",
    missing_specimen_label_evidence: "Supply evidence linking the physical label to this isolated specimen",
    servoExpected: "Required model number", servoObserved: "Observed model number", servoAddress: "Observed bus address",
    servoFirmware: "Servo firmware version", servoBranch: "Isolated fixture branch", servoBus: "Planned assembly bus",
    servoReason: "Identity finding", servoScope: "Inspection scope", servoScopeValue: "One isolated servo. Review the bus roster for assembly-wide assignments.",
    servoTrace: "Original query trace SHA-256", servoAcquisition: "Acquisition ID",
    dimensional_criterion: "Originals verified and each axis compared with the selected dimensional policy.",
    replayed_dimensional_acquisition: "Replayed from the original mesh, setups and readings",
    dimPart: "Part / side", dimCadDigest: "Reference mesh SHA-256", dimPolicyDigest: "Frozen station policy SHA-256", dimCaptureDigest: "Original acquisition SHA-256",
    dimPiece: "Piece ID", dimLot: "Lot", dimInstrument: "Instrument",
    dimAxis: "Axis", dimNominal: "Nominal print span", dimLimits: "Acceptance limits (inclusive)",
    dimSetups: "Verified / required setups", dimSpread: "Reading spread", dimRead: "Setup / reading",
    operator_worksheet: "Operator worksheet", instrument_export: "Verified instrument export", dimMethod: "Origin of raw readings",
    dimValue: "Raw reading", dimDeviation: "Deviation from nominal", dimInterval: "Measurement interval",
    dimPending: "No approved limits yet", dimUnknown: "Pending", dimUncertainty: "Measurement uncertainty",
    dimIssues: "Items to resolve", dimInstructions: "Measurement instructions",
    unknown_tolerance: "Engineering limits pending", unverified_tolerance: "Supply the approved tolerance basis",
    unverified_print_job: "Confirm the print dispatch", unverified_calibration: "Verify instrument calibration",
    unknown_cad_unit: "Confirm the CAD unit", unknown_print_scale: "Confirm the print scale",
    unknown_uncertainty: "Confirm measurement uncertainty", unverified_setup: "Verify setup evidence",
    insufficient_independent_setups: "Supply independent setups", inconsistent_repeats: "Repeated setups give conflicting readings",
    uncertainty_overlaps_limit: "The uncertainty interval crosses a limit", missing_readings: "No readings for this axis",
    batchTrials: "Eligible / registered trials",
    batchReaders: "Readers with scored reads / registered",
    batchRounds: "Rounds per reader",
    batchReads: "Scored / expected reads",
    batchInterval: "response interval",
    batchNoInterval: "Insufficient evidence to calculate",
    batchDeadline: "Deadline",
    batchPending: "Trials to complete",
    missing_trial: "Supply acquisition and readings",
    incomplete_readings: "Complete scoreable readings",
    registeredAt: "Registered at",
    registrationDigest: "Registration SHA-256",
    replayed_registered_reader_batch: "Replayed from registered frames and annotations",
    evidence: "Evidence details",
    sourceNote:
      "For human review. A responsible operator makes the release decision.",
    basis: "Rule basis",
    provenance: "Reading provenance",
    reaudited_original_stl: "Recomputed from the pinned original STL",
    matched_attachment_json: "Matched to readings in the attachment",
    operator_reported: "Reported by the capture",
    VERIFIED: "Verified",
    UNVERIFIED: "Unverified",
    ref: "Attachment",
    sha256: "SHA-256",
    pointer: "Field in attachment",
    changed: "Changed",
    unchanged: "Unchanged",
    noRows: "No records found for this unit.",
    useParent: "Use for retest",
    picked:
      "Previous record selected. Choose a new capture and save the retest.",
    initialKind: "Initial",
    retestKind: "Retest",
    historyRows: "records",
    hardware: "Hardware",
    synthetic: "Synthetic",
    "digital-design": "Digital design",
  },
};

const state = {
  lang: "zh",
  plan: null,
  template: null,
  writable: false,
  raw: "",
  capture: null,
  envelope: null,
  history: null,
  busy: false,
  token: 0,
  historyToken: 0,
  reportToken: 0,
  setup: "connect",
};
const local =
  ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) &&
  ["http:", "https:"].includes(location.protocol);
const t = (k) =>
  typeof k === "string" && Object.hasOwn(text[state.lang], k)
    ? text[state.lang][k]
    : k;
const statuses = ["FAIL", "INCONCLUSIVE", "PASS"];
const isObject = (x) =>
  x !== null && typeof x === "object" && !Array.isArray(x);

function el(tag, content) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  return node;
}
function display(value) {
  if (value === undefined || value === null || value === "")
    return t("missing");
  if (typeof value === "object") return JSON.stringify(value, null, 2);
  return String(value);
}
function facts(container, pairs) {
  container.replaceChildren();
  for (const [label, value] of pairs) {
    container.append(el("dt", label), el("dd", display(value)));
  }
}
function message(value, error = false) {
  $("status").textContent = value;
  $("status").classList.toggle("error", error);
}
async function api(path, options) {
  if (!local) throw new Error(t("publicHint"));
  const response = await fetch(path, {
    cache: "no-store",
    credentials: "same-origin",
    redirect: "error",
    ...options,
  });
  const json = await response.json().catch(() => {
    throw new Error(t("badResponse"));
  });
  if (!response.ok) throw new Error(json?.error || "HTTP " + response.status);
  return json;
}
function download(value, filename) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2) + "\n"], {
      type: "application/json",
    }),
  );
  const link = el("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function stateLabel(value) {
  const label = el(
    "strong",
    statuses.includes(value) ? t(value) : display(value),
  );
  label.dataset.state = value;
  return label;
}
function setupView() {
  $("station").hidden = !!state.setup;
  $("setup").hidden = !state.setup;
  if (!state.setup) return;
  $("setup-title").textContent = t(state.setup);
  const pending = state.setup === "connect";
  $("setup-text").textContent = pending
    ? ""
    : t(
        state.setup === "unavailable"
          ? "offlineHint"
          : local
            ? "emptyHint"
            : "publicHint",
      );
  $("launch").hidden = pending;
  $("retry").hidden = pending || !local;
}
function drawPlan() {
  if (!state.plan) return;
  const p = state.plan;
  const release = p.checks[0]?.source === "software-release";
  if (release) {
    document.querySelector('#history-section [data-i="history"]').textContent = t("releaseHistory");
    document.querySelector('#history-section [data-i="serial"]').textContent = t("releaseIdentity");
  }
  facts(
    $("plan-facts"),
    [
      "profile",
      "stage",
      "hardware_revision",
      "fixture_id",
      "fixture_revision",
      "recipe_sha256",
    ].filter((k) => !(release && k === "hardware_revision")).map((k) => [
      t(release ? ({fixture_id: "releaseChecker", fixture_revision: "releaseRule"}[k] || k) : k),
      k === "recipe_sha256" ? state.template.plan_sha256 : p[k],
    ]),
  );
  $("plan-checks").replaceChildren(
    ...p.checks.map((c) => el("li", c.label || c.id)),
  );
  $("permission").textContent = t(state.writable ? "writable" : "readOnly");
  $("retest-section").hidden =
    $("history-section").hidden =
    $("initial").hidden =
      !state.writable;
}
function drawInput() {
  const c = state.capture;
  $("capture-facts").hidden = !c;
  if (c)
    facts($("capture-facts"), [
      [t(c.source === "software-release" ? "releaseIdentity" : "serial"), c.unit_id],
      [t("source"), t(c.source || "missing")],
      [t("run_id"), c.run_id],
      [t(c.source === "software-release" ? "contractVersion" : "firmware"), c.firmware],
      [t("recorded_at"), c.recorded_at],
    ]);
  const can = !!(state.plan && c && !state.busy);
  $("evaluate").disabled = !can;
  $("initial").disabled = !can || !state.writable;
  $("retest").disabled = !can || !state.writable || !$("parent").value.trim();
  $("file").disabled = state.busy;
  for (const button of $("history-list").querySelectorAll("button"))
    button.disabled = state.busy;
}
function lengthMm(nm) {
  if (!Number.isSafeInteger(nm)) return t("dimUnknown");
  return (nm / 1e6).toLocaleString(state.lang, { maximumFractionDigits: 6 }) + " mm";
}

function drawDimensionalAxes(detail, measurement) {
  for (const axis of measurement.axes || []) {
    const part = el("details");
    part.open = axis.status !== "PASS";
    const title = el("summary");
    title.append(stateLabel(axis.status), document.createTextNode("  " + t("dimAxis") + " " + axis.axis.toUpperCase()));
    const info = el("dl");
    info.className = "facts";
    const limits = [
      axis.lower_nm == null ? null : "≥ " + lengthMm(axis.lower_nm),
      axis.upper_nm == null ? null : "≤ " + lengthMm(axis.upper_nm),
    ].filter(Boolean).join(" · ");
    const rows = [
      [t("dimNominal"), lengthMm(axis.nominal_nm)],
      [t("dimLimits"), limits || t("dimPending")],
      [t("dimSetups"), `${axis.setup_count} / ${axis.min_setups}`],
      [t("dimSpread"), lengthMm(axis.spread_nm)],
      [t("basis"), axis.basis],
    ];
    if (axis.measurement_instruction) rows.push([t("dimInstructions"), axis.measurement_instruction]);
    if (axis.issues?.length) rows.push([t("dimIssues"), axis.issues.map(t).join(" · ")]);
    for (const reading of axis.readings) {
      rows.push([t("dimRead"), reading.setup_id + " / " + reading.reading_id],
        [t("dimValue"), reading.value + " " + reading.unit + (reading.unit !== "mm" ? " · " + lengthMm(reading.value_nm) : "")],
        [t("dimDeviation"), lengthMm(reading.deviation_nm)],
        [t("dimInterval"), reading.lower_nm == null || reading.upper_nm == null ? t("dimUnknown")
          : lengthMm(reading.lower_nm) + " – " + lengthMm(reading.upper_nm)]);
    }
    facts(info, rows);
    part.append(title, info);
    detail.append(part);
  }
}

function measurementFacts(check) {
  const m = check.measured;
  if (check.category === "static_weighing" && isObject(m)) {
    const v = m.criterion_result;
    const number = (n) => Number.isFinite(n) && Math.abs(n) <= Number.MAX_SAFE_INTEGER
      ? (n / 1000).toLocaleString(state.lang,{maximumFractionDigits:3}) + (m.criterion === "mass_mg" ? " g" : " mm") : t("weighMissing");
    const interval = (x) => Array.isArray(x) && x.length === 2 ? number(x[0]) + " – " + number(x[1]) : t("weighMissing");
    const limits = [v.lower == null ? null : "≥ " + number(v.lower),
                    v.upper == null ? null : "≤ " + number(v.upper)].filter(Boolean).join(" · ");
    const rows = [[t("weighQuantity"),t(m.criterion)],[t("weighRun"),m.acquisition_id],[t("weighLimits"),limits || t("weighMissing")],
      [t("weighSetups"), `${v.eligible_setups} / ${v.min_setups}`],[t("weighSupport"), [m.frame_id,m.pose_id].map(display).join(" / ")],
      [t("weighLoad"),[m.payload_id,m.battery_id].map(display).join(" / ")],
      [t("dimMethod"),t(m.recording_method)],[t("weighScope"),t("weighNote")]];
    for (const setup of m.setups)
      rows.push([t("weighPlacement") + " " + setup.setup_id,
        number(setup.value) + " · " + interval(setup.interval) + (setup.reason && setup.calculation_status !== "PASS" ? " · " + t(setup.reason) : "")]);
    if (check.status !== "PASS") rows.push([t("reason"), t(v.reason)]);
    return rows;
  }
  if (check.category === "tool_contract" && isObject(m))
    return [
      [t("contractVersion"), m.software_version], [t("contractModel"), m.model_revision],
      [t("contractSuite"), m.suite_id], [t("contractCounts"), `${m.valid_cases} / ${m.expected_cases}`],
      [t("contractGaps"), `${m.invalid_cases} / ${m.inconclusive_cases}`],
      [t("contractThreshold"), `${m.threshold.numerator} / ${m.threshold.denominator}`],
      [t("contractCatalogue"), m.catalogue_sha256],
    ];
  if (check.category === "endurance" && isObject(m)) {
    const seconds = (ns) => ns == null ? t("missing") : (ns / 1e9).toLocaleString(state.lang, {maximumFractionDigits: 6}) + " s";
    const reading = (n) => Number.isSafeInteger(n) ? String(n) : n == null ? t("missing") : t("enduranceExactValue");
    const span = (lo, hi) => seconds(lo - m.start_ns) + " – " + seconds(hi - m.start_ns);
    const failed = m.channels.filter((c) => c.use === "required" && c.status === "FAIL");
    const rows = [
      [t("enduranceCoverage"), `${seconds(m.coverage.covered_ns)} / ${seconds(m.duration_ns)} · ${t(m.coverage.complete ? "enduranceComplete" : "endurancePartial")}`],
      [t("enduranceCadence"), seconds(m.max_gap_ns)],
      [t("enduranceGaps"), `${m.coverage.gap_count} / ${seconds(m.coverage.longest_gap_ns)}`],
      [t("enduranceFailed"), failed.map((c) => c.id).join(", ") || t("enduranceNone")],
      [t("enduranceWork"), [m.workload_id,m.power_id,m.environment_id].map(display).join(" / ")],
    ];
    if (m.coverage.gap_examples.length)
      rows.push([t("enduranceGapExamples"), m.coverage.gap_examples.map(([lo, hi]) => span(lo, hi)).join(" · ")]);
    if (m.issues.length) rows.push([t("enduranceEvidence"), m.issues.map(t).join(" · ")]);
    for (const c of m.channels) {
      rows.push([t("enduranceChannel"), `${c.id} · ${t(c.use === "required" ? "enduranceRequired" : "enduranceReference")} · ${t(c.status)}`]);
      if (c.kind === "counter") {
        rows.push([t("enduranceCount"), `${reading(c.first_value)} → ${reading(c.last_value)}`],
          [t("enduranceRange"), `${reading(c.delta_lower)} / ${reading(c.delta_upper)}`]);
      } else rows.push([t("enduranceGauge"), `${reading(c.observed_min)} / ${reading(c.observed_max)} ${c.unit}`]);
      const limits = c.kind === "counter" ? (c.max_delta == null ? [] : ["≤ " + reading(c.max_delta)]) : [
        c.lower == null ? null : "≥ " + reading(c.lower), c.upper == null ? null : "≤ " + reading(c.upper)
      ].filter(Boolean);
      rows.push([t("enduranceLimit"), limits.length ? limits.join(" · ") + " " + c.unit : t("missing")],
        [t("enduranceEvents"), c.event_count]);
      if (c.event_examples.length)
        rows.push([t("enduranceEventExamples"), c.event_examples.map((e) => span(e.start_ns, e.end_ns) + " · " + e.kind + " " + reading(e.value)).join(" / ")]);
      if (c.issues.length) rows.push([t("enduranceEvidence"), c.issues.map(t).join(" · ")]);
    }
    return rows;
  }
  if (check.category === "servo_identity" && isObject(m))
    return [
      [t("dimPart"), m.part_id + " / " + m.side], [t("dimPiece"), m.piece_id], [t("dimLot"), m.lot_id],
      [t("servoExpected"), display(m.expected_model_number)], [t("servoObserved"), display(m.observed_model_number)],
      [t("servoTarget"), m.target_id], [t("servoBaud"), m.baudrate], [t("servoAddress"), display(m.observed_id)], [t("servoFirmware"), display(m.observed_firmware_version)],
      [t("servoBranch"), m.probe_bus_id], [t("servoBus"), display(m.bus_id)],
      [t("servoReason"), t(m.reason)],
      ...(m.operations || []).filter((op) => op.status !== "VERIFIED" && op.reason !== m.reason)
        .map((op) => [op.operation, t(op.reason)]),
      [t("servoScope"), t("servoScopeValue")],
    ];
  if (check.category === "dimensional" && isObject(m))
    return [
      [t("dimPart"), m.part_id + " / " + m.side],
      [t("dimPiece"), m.piece_id], [t("dimLot"), m.lot_id], [t("dimInstrument"), m.instrument_id],
      [t("dimUncertainty"), lengthMm(m.uncertainty_nm)], [t("dimMethod"), t(m.acquisition_method)],
    ];
  if (check.category !== "reader_batch" || !isObject(m))
    return [[t("measured"), m]];
  const ms = (ns) => (ns / 1e6).toLocaleString(state.lang, { maximumFractionDigits: 6 });
  const rows = [
    [t("batchTrials"), `${m.eligible_trials} / ${m.expected_trials}`],
    [t("batchReaders"), m.reader_count != null ? `${m.scored_reader_count} / ${m.reader_count}` : null],
    [t("batchRounds"), m.rounds],
    [t("batchReads"), m.expected_reads != null ? `${m.scored_reads} / ${m.expected_reads}` : null],
    [String(m.statistic).toUpperCase() + " " + t("batchInterval"),
     m.lower_ns == null || m.upper_ns == null ? t("batchNoInterval") : `${ms(m.lower_ns)} – ${ms(m.upper_ns)} ms`],
    [t("batchDeadline"), m.deadline_ns == null ? null : ms(m.deadline_ns) + " ms"],
  ];
  for (const trial of m.pending_trials || []) {
    rows.push([t("batchPending"), `${trial.trial_id} · ${t(trial.reason)} · ${trial.scored_reads} / ${trial.expected_reads}`]);
  }
  return rows;
}
function drawReport() {
  const data = state.envelope;
  $("report-section").hidden = !data;
  if (!data) return;
  const report = data.report || data;
  $("report-title").textContent = t(
    data.record_id ? "archivedReport" : "assessment",
  );
  const banner = $("result-banner");
  banner.replaceChildren(stateLabel(report.status));
  const count = statuses
    .map(
      (s) =>
        t(s) +
        " " +
        (report.counts?.[s] ??
          report.checks.filter((c) => c.status === s).length),
    )
    .join(" · ");
  banner.append(el("small", "  " + count));
  const metadata = [
    [t(report.source === "software-release" ? "releaseIdentity" : "serial"), report.unit_id],
    [t("run_id"), report.run_id],
    [t(report.source === "software-release" ? "contractVersion" : "firmware"), report.firmware],
    [t("recorded_at"), report.recorded_at],
    [t("source"), t(report.source || "missing")],
    [t("recipe_sha256"), report.recipe_sha256],
  ];
  if (data.record_id) metadata.push([t("record_id"), data.record_id]);
  if (data.parent_id) metadata.push([t("parent"), data.parent_id]);
  if (data.action_note) metadata.push([t("changeNote"), data.action_note]);
  facts($("result-facts"), metadata);
  const compare = data.comparison;
  const slot = $("comparison");
  slot.replaceChildren();
  if (compare) {
    const changed = Array.isArray(compare.changes) ? compare.changes : [];
    slot.append(el("h3", t("changed") + " · " + changed.length));
    slot.append(
      el(
        "p",
        t("comparisonOutcome") +
          " · " +
          t(compare.before_status) +
          " → " +
          t(compare.after_status),
      ),
    );
    const list = el("ul");
    for (const c of changed)
      list.append(
        el("li", display(c.id) + "  " + t(c.before) + " → " + t(c.after)),
      );
    slot.append(
      list,
      el("p", t("unchanged") + " " + display(compare.unchanged)),
    );
  }
  const items = $("items");
  items.replaceChildren();
  const ordered = [...report.checks].sort(
    (a, b) => statuses.indexOf(a.status) - statuses.indexOf(b.status),
  );
  for (const c of ordered) {
    const detail = el("details");
    detail.open = c.status !== "PASS";
    const summary = el("summary");
    summary.append(
      stateLabel(c.status),
      document.createTextNode("  " + display(c.label || c.id)),
    );
    const info = el("dl");
    info.className = "facts";
    facts(
      info,
      [
        [t("reason"), t(c.code) !== c.code ? t(c.code) : c.reason],
        [t("expected"), c.expected],
        ...measurementFacts(c),
        [t("basis"), c.basis],
        [t("provenance"), c.value_provenance && t(c.value_provenance)],
      ].filter(([, v]) => v !== undefined && v !== null),
    );
    detail.append(summary, info);
    if (c.category === "dimensional" && isObject(c.measured)) drawDimensionalAxes(detail, c.measured);
    if (c.evidence && Object.keys(c.evidence).length) {
      const sub = el("details");
      const evidence = c.evidence;
      const values = el("dl");
      values.className = "facts";
      facts(
        values,
        [
          ...["ref", "sha256", "pointer", "reason"]
            .filter((key) => evidence[key] != null)
            .map((key) => [t(key), evidence[key]]),
          [t("registeredAt"), evidence.batch?.registered_at],
          [t("registrationDigest"), evidence.batch?.registration_sha256 ?? evidence.dimensions?.registration_sha256 ?? evidence.servo?.registration_sha256],
          [t("servoTrace"), evidence.servo?.acquisition_sha256],
          [t("servoAcquisition"), evidence.servo?.acquisition_id],
          [t("dimCadDigest"), evidence.dimensions?.cad_sha256],
          [t("dimPolicyDigest"), evidence.dimensions?.station_policy_sha256],
          [t("dimCaptureDigest"), evidence.dimensions?.acquisition_sha256],
        ].filter(([, value]) => value != null),
      );
      sub.append(
        el("summary", t("evidence") + " · " + t(evidence.status)),
        values,
      );
      detail.append(sub);
    }
    items.append(detail);
  }
  items.append(el("p", t(report.source === "software-release" ? "releaseScopeNote" : "sourceNote")));
}
function drawHistory() {
  const rows = state.history;
  const list = $("history-list");
  list.replaceChildren();
  if (rows === null) return;
  $("history-status").textContent = rows.length
    ? rows.length + " " + t("historyRows")
    : t("noRows");
  for (const r of [...rows].reverse()) {
    const li = el("li");
    li.append(
      stateLabel(r.status),
      document.createTextNode(
        "  " +
          t(r.kind === "retest" ? "retestKind" : "initialKind") +
          " · " +
          display(r.captured_at),
      ),
    );
    const id = el("code", r.record_id);
    id.className = "history-id";
    li.append(id);
    if (r.stage)
      li.append(
        el(
          "p",
          display(r.profile) + " · " + display(r.stage) + " · " + t(r.source),
        ),
      );
    for (const part of [...Object.values(r.dimensional_pieces || {}), r.servo_piece])
      if (part) li.append(el("p", [part.part_id, part.side, t("dimPiece") + " " + part.piece_id,
        t("dimLot") + " " + part.lot_id].join(" · ")));
    const view = el("button", t("viewReport"));
    view.type = "button";
    view.disabled = state.busy;
    view.addEventListener("click", () => viewRecord(r.record_id));
    const use = el("button", t("useParent"));
    use.type = "button";
    use.disabled = state.busy;
    use.addEventListener("click", () => {
      $("parent").value = r.record_id;
      $("retest-section").open = true;
      drawInput();
      message(t("picked"));
      $("parent").focus();
    });
    const buttons = el("div");
    buttons.className = "buttons";
    buttons.append(view, use);
    li.append(buttons);
    list.append(li);
  }
}
async function viewRecord(id) {
  if (state.busy) return;
  const token = ++state.reportToken;
  const historyToken = state.historyToken;
  state.envelope = null;
  drawReport();
  try {
    const data = await api("/api/station/record?id=" + encodeURIComponent(id));
    if (token !== state.reportToken || historyToken !== state.historyToken)
      return;
    if (
      data?.record_id !== id ||
      !Array.isArray(data.report?.checks) ||
      !statuses.includes(data.report.status)
    )
      throw new Error(t("badResponse"));
    state.envelope = data;
    drawHistory();
    drawReport();
    $("report-title").focus();
  } catch (e) {
    if (token === state.reportToken && historyToken === state.historyToken)
      $("history-status").textContent = e.message;
  }
}
function translate() {
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  document.title = t("title") + " · SimTrail";
  for (const n of document.querySelectorAll("[data-i]"))
    n.textContent = t(n.dataset.i);
  $("language").textContent = state.lang === "zh" ? "English" : "中文";
  setupView();
  drawPlan();
  drawInput();
  drawReport();
  drawHistory();
}
async function connect() {
  state.setup = local ? "connect" : "publicSetup";
  setupView();
  if (!local) return;
  try {
    const s = await api("/api/station");
    if (s.configured === false) {
      state.setup = "localSetup";
      setupView();
      return;
    }
    if (
      s.configured !== true ||
      !Array.isArray(s.plan?.checks) ||
      !isObject(s.template)
    )
      throw new Error(t("badResponse"));
    state.plan = s.plan;
    state.template = s.template;
    state.writable = s.writable === true;
    state.setup = null;
    translate();
  } catch (e) {
    state.setup = "unavailable";
    setupView();
  }
}

$("retry").addEventListener("click", connect);
$("language").addEventListener("click", () => {
  state.lang = state.lang === "zh" ? "en" : "zh";
  translate();
});
$("template").addEventListener("click", () => {
  if (state.template) download(state.template, "quality-capture-template.json");
});
$("download").addEventListener("click", () => {
  if (state.envelope) download(state.envelope, "quality-report.json");
});
$("parent").addEventListener("input", drawInput);
$("file").addEventListener("change", async () => {
  const token = ++state.token;
  ++state.reportToken;
  const file = $("file").files[0];
  state.raw = "";
  state.capture = null;
  state.envelope = null;
  message("");
  drawInput();
  drawReport();
  if (!file) return;
  try {
    if (!file.size || file.size > 2000000) throw new Error(t("fileError"));
    const raw = await file.text();
    const capture = JSON.parse(raw);
    if (!isObject(capture)) throw new Error(t("badFile"));
    if (token !== state.token) return;
    state.raw = raw;
    state.capture = capture;
    const unit = typeof capture.unit_id === "string" ? capture.unit_id : "";
    if ($("serial").value !== unit) {
      $("serial").value = unit;
      $("parent").value = "";
      $("action").value = "";
      clearHistory();
    }
    drawInput();
    message(t("sampleReady"));
  } catch (e) {
    if (token === state.token) message(e.message || t("badFile"), true);
  }
});
async function submit(kind) {
  if (
    !state.raw ||
    state.busy ||
    !state.plan ||
    (!state.writable && kind !== "evaluate")
  )
    return;
  const against = $("parent").value.trim();
  if (kind === "retest" && !against) return;
  ++state.reportToken;
  state.busy = true;
  state.envelope = null;
  drawReport();
  message(t("pending"));
  drawInput();
  const note = $("action").value.trim();
  // Keep the capture text intact so the server can reject duplicate JSON keys.
  const body =
    kind === "retest"
      ? '{"capture":' +
        state.raw +
        ',"against":' +
        JSON.stringify(against) +
        (note ? ',"action":' + JSON.stringify(note) : "") +
        "}"
      : state.raw;
  try {
    const data = await api("/api/station/" + kind, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
    });
    const report = data?.report || data;
    if (
      !isObject(report) ||
      !Array.isArray(report.checks) ||
      !statuses.includes(report.status)
    )
      throw new Error(t("badResponse"));
    state.envelope = data;
    drawReport();
    message(t(kind === "evaluate" ? "doneEval" : "doneSaved"));
    if (data.record_id) {
      $("parent").value = data.record_id;
      if (report.unit_id) $("serial").value = report.unit_id;
      await findHistory();
    }
  } catch (e) {
    message(e.message || t("badResponse"), true);
  } finally {
    state.busy = false;
    drawInput();
  }
}
async function findHistory() {
  const token = ++state.historyToken;
  const unit = $("serial").value.trim();
  if (!unit || !state.writable) return;
  $("history-status").textContent = t("pending");
  state.history = null;
  drawHistory();
  try {
    const json = await api(
      "/api/station/history?unit=" + encodeURIComponent(unit),
    );
    if (!Array.isArray(json.records)) throw new Error(t("badResponse"));
    if (token !== state.historyToken) return;
    state.history = json.records;
    drawHistory();
  } catch (e) {
    if (token === state.historyToken)
      $("history-status").textContent = e.message;
  }
}
$("history-form").addEventListener("submit", (e) => {
  e.preventDefault();
  void findHistory();
});
function clearHistory() {
  ++state.historyToken;
  state.history = null;
  $("history-status").textContent = "";
  drawHistory();
}
$("serial").addEventListener("input", clearHistory);
for (const kind of ["evaluate", "initial", "retest"])
  $(kind).addEventListener("click", () =>
    submit(kind === "initial" ? "run" : kind),
  );
translate();
void connect();
