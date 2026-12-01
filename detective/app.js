const $ = (id) => document.getElementById(id);
const ZH = {
  slipTitle: "为什么换个动作能查出打滑？",
  slipIntro:
    "另一批冻结的留出案例，在每个案例上对照三套软件设置。第一项试验从慢步换成重心转移，第三组再加入双足同时接触时的几何特征。",
  slipLimit:
    "几何特征根据关节编码器和足底接触估算双足相对距离变化。看低摩擦命中率时，也请比较全部案例的正确、误判与拒判数。",
  slipArm: "设置",
  slipHits: "低摩擦命中",
  slipCorrect: "全部判对",
  slipBaseline: "原固定顺序",
  slipShift: "换重心",
  slipFk: "换重心 + 双足几何",
  slipLink: "实验协议与逐题数据 ↗",
  transfer: "Go2 迁移试验 ↗",
  repairTitle: "验修：同一故障下再走 8 秒",
  enabledRepair: "主动排查判为 IMU 延迟，因此触发观测器补偿。",
  skippedRepair: "主动排查未触发补偿，两次指令在实际诊断策略下均沿用原版。",
  speed: "目标速度",
  before: "原版",
  compensated: "启用补偿",
  shadow: "离线对照：假设启用补偿",
  ended: "完成",
  fell: "跌倒",
  repairNote: "同一机体和故障设置，两档独立前进任务。数值为截止时的前向位移。",
  shadowNote: "右列仅为离线对照，不属于诊断策略实际触发的修复。",
  title: "机器鸭盲诊室",
  desc: "同一套步态，可能遇到了不同的故障。逐步查看试验读数，先自己判断，再揭晓模拟器封存的答案。",
  obsCaption: "本次实测值 · 下方为两个候选类别的参考样本",
  caseLabel: "匿名案例",
  methodLabel: "排查方式",
  checkup: "首启体检",
  sprint: "机器鸭冲刺",
  download: "下载盲测记录 ↓",
  chain: "试验证据",
  compare: "同一预算下，哪种排查方式更有效？",
  prediction: "你的判断",
  which: "哪一处出了问题？",
  prev: "上一步",
  next: "看下一步试验 →",
  last: "试验结束",
  ranking: "当前候选原因",
  score: "模型得分",
  rankNote: "条长表示模型对各类的相对支持度。得分没有经过概率校准。",
  unseal: "揭晓封存答案",
  revealed: "答案已揭晓",
  guessed: "你的选择",
  actual: "注入条件",
  model: "程序最终判断",
  verdictFit: "与封存答案一致",
  verdictMiss: "与封存答案不同",
  verdictSkip: "你保留了判断",
  noGuess: "尚未选择",
  how: "这些结果是怎样生成的？",
  howText:
    "每次试验都从重置的 MuJoCo 机体开始。诊断器收到自己所选试验的传感器摘要，提交结论后才使用注入标签评分。网页按步回放公开实验。公开数据附有答案，界面只负责在揭晓前隐藏它。",
  source: "源码与复现方法 ↗",
  budget: "每案试验上限",
  unknown: "证据不足",
  settings: "封存参数",
  healthy: "正常",
  imu: "惯性传感器延迟",
  motor: "执行器迟滞",
  slip: "地面摩擦变化",
  mixed: "复合故障",
  active: "主动选择",
  fixed: "固定顺序",
  random: "随机顺序",
  stand: "原地站立",
  crawl: "慢步",
  stride: "快步",
  pulse: "快慢脉冲",
  stop_go: "间歇起停",
  profiles: {
    stand: "前进指令 0 m/s",
    crawl: "前进指令 0.08 m/s",
    stride: "前进指令 0.18 m/s",
    pulse: "交替下发 0.04 与 0.18 m/s",
    stop_go: "在停止和 0.16 m/s 之间切换",
  },
  fitLag: "时移由测量信号拟合得到。",
  gain: "预计信息增益",
  outlier: "当前读数落在最高分候选的校准范围之外。",
  closed: "校准范围内",
  mixedGuess: "多种故障并存",
  charged: "折算试验数",
  cost: "判错或拒判的留出案例按完整预算计。",
  nextCase: "下一匿名案例 →",
  reference: "最近校准值",
  gap: "次选校准值",
  selected: "本步最能区分两个候选的观测",
  scope: "计分集",
  holdout: "留出单故障与正常",
  challenge: "额外挑战",
  count: "案例数",
  correct: "判对",
  incorrect: "判错",
  declined: "拒判",
  mean: "平均试验数",
  randomNote:
    "随机方法对照汇总按报告中的随机顺序取平均，单案只展示其中一条试验序列。拒判与误判单独记录。",
  supported_signature: "多次观测共同支持该候选，得分和领先幅度达到阈值。",
  insufficient_support: "观测落在校准样本的支持范围之外，因此保留判断。",
  ambiguous_or_budget: "已用完试验预算，仍无法在候选原因中可靠区分。",
  finalReason: "程序依据",
  sourceObs: "已测信号",
  loadError: "未能读取公开试验记录。请刷新后重试。",
  step: "试验",
};
const EN = {
  slipTitle: "Can a weight shift expose a slippery floor?",
  slipIntro:
    "A separate held-out cohort runs three configurations on the same cases. First replace the crawl probe with a weight shift. Then measure two-foot geometry during simultaneous contact.",
  slipLimit:
    "The geometric features estimate changes in relative foot separation from encoders and contact. Compare overall correct, wrong and abstained counts alongside friction hits.",
  slipArm: "Configuration",
  slipHits: "Friction hits",
  slipCorrect: "Correct overall",
  slipBaseline: "Original fixed order",
  slipShift: "Weight shift",
  slipFk: "Weight shift + foot geometry",
  slipLink: "Experiment protocol and case data ↗",
  transfer: "Go2 transfer experiment ↗",
  repairTitle: "Verify the repair on eight-second walks",
  enabledRepair:
    "Active diagnosis called IMU delay and selected observer compensation.",
  skippedRepair:
    "Active diagnosis did not trigger compensation. The deployed selection keeps the baseline in both tests.",
  speed: "Speed request",
  before: "Baseline",
  compensated: "Observer applied",
  shadow: "Shadow: observer always on",
  ended: "finished",
  fell: "fell",
  repairNote:
    "Two fresh commands with the same body and fault settings. Distances are signed forward displacement at termination.",
  shadowNote:
    "The right column is an offline counterfactual, not a repair selected by the diagnostic policy.",
  title: "Duck fault detective",
  desc: "One gait can fail for different reasons. Inspect the probe readings, make your call, then open the simulator’s sealed answer.",
  obsCaption:
    "Observed readings · reference samples for the top two candidates underneath",
  caseLabel: "Anonymous case",
  methodLabel: "Strategy",
  checkup: "First-boot check",
  sprint: "Duck sprint",
  download: "Download benchmark ↓",
  chain: "Probe evidence",
  compare: "Which strategy works under the same budget?",
  prediction: "Your call",
  which: "What is the fault?",
  prev: "Previous",
  next: "Next probe →",
  last: "Last probe",
  ranking: "Diagnosis candidates",
  score: "Model score",
  rankNote:
    "Bar lengths show relative support for each class. These scores are not calibrated probabilities.",
  unseal: "Unseal the answer",
  revealed: "Answer revealed",
  guessed: "Your call",
  actual: "Injected condition",
  model: "Final model call",
  verdictFit: "Matches the sealed answer",
  verdictMiss: "Different from the sealed answer",
  verdictSkip: "You withheld a diagnosis",
  noGuess: "No selection",
  how: "How were these results generated?",
  howText:
    "Each probe starts from a reset MuJoCo body. The diagnostician sees the sensor summary of its selected probe. Injected labels are used for scoring after the final decision. This page steps through the public runs. Answers are included in the downloadable experiment and hidden by this interface until revealed.",
  source: "Source and reproduction ↗",
  budget: "Probe budget per case",
  unknown: "Insufficient evidence",
  settings: "Sealed parameters",
  healthy: "Healthy",
  imu: "IMU delay",
  motor: "Actuator lag",
  slip: "Ground friction change",
  mixed: "Combined faults",
  active: "Active selection",
  fixed: "Fixed order",
  random: "Random order",
  stand: "Stand",
  crawl: "Crawl",
  stride: "Stride",
  pulse: "Speed pulse",
  stop_go: "Stop and go",
  profiles: {
    stand: "Forward command 0 m/s",
    crawl: "Forward command 0.08 m/s",
    stride: "Forward command 0.18 m/s",
    pulse: "Alternating commands of 0.04 and 0.18 m/s",
    stop_go: "Switch between stationary and 0.16 m/s",
  },
  fitLag: "Time shifts are estimates from measured signals.",
  gain: "Expected information gain",
  outlier: "The leading candidate falls outside its calibration envelope.",
  closed: "Within calibration envelope",
  mixedGuess: "Multiple faults",
  charged: "Charged probes",
  cost: "Wrong and abstained held-out cases cost the full budget.",
  nextCase: "Next anonymous case →",
  reference: "Closest calibration",
  gap: "Alternative calibration",
  selected: "Measured signals that separate the two leading classes",
  scope: "Evaluation set",
  holdout: "Held-out single faults and controls",
  challenge: "Extra challenges",
  count: "Cases",
  correct: "Correct",
  incorrect: "Wrong",
  declined: "Abstained",
  mean: "Mean probes",
  randomNote:
    "Random-strategy aggregate scores average across the protocol’s random orders; each case displays one such path. Abstentions and errors are counted separately.",
  supported_signature:
    "Multiple probes supported this candidate and its score and margin passed the decision thresholds.",
  insufficient_support:
    "The observed signature fell outside calibration support, so the model abstained.",
  ambiguous_or_budget:
    "The budget was exhausted before the candidates could be distinguished.",
  finalReason: "Decision rule",
  sourceObs: "Measured signals",
  loadError: "Could not load the public experiment. Refresh to retry.",
  step: "Probe",
};
const FEATURES = {
  gyro_rms_rad_s: ["陀螺仪均方根", "Gyro RMS", "rad/s"],
  accel_variation_rms_m_s2: [
    "加速度变化均方根",
    "Acceleration variation RMS",
    "m/s²",
  ],
  encoder_speed_rms_rad_s: ["编码器速度均方根", "Encoder speed RMS", "rad/s"],
  command_tracking_rms_rad: ["指令跟踪误差", "Command tracking RMS", "rad"],
  command_encoder_lag_s: [
    "指令与关节估计时移",
    "Command/encoder fitted lag",
    "s",
  ],
  gyro_proprio_residual_rms_rad_s: [
    "陀螺仪预测残差",
    "Gyro/proprioception residual",
    "rad/s",
  ],
  accel_proprio_residual_rms_m_s2: [
    "加速度预测残差",
    "Acceleration residual",
    "m/s²",
  ],
  gyro_proprio_lag_s: [
    "陀螺仪与本体估计时移",
    "Gyro/proprioception fitted lag",
    "s",
  ],
  foot_switch_rate_hz: ["足底接触切换频率", "Foot contact switch rate", "Hz"],
  double_support_fraction: ["双足同时支撑占比", "Double-support fraction", ""],
};
const aliases = {
  normal: "healthy",
  healthy: "healthy",
  nominal: "healthy",
  none: "healthy",
  imu_delay: "imu",
  sensor_delay: "imu",
  actuator_delay: "motor",
  actuator_lag: "motor",
  low_friction: "slip",
  friction: "slip",
  friction_change: "slip",
  floor_friction: "slip",
  unknown: "unknown",
  mixed: "mixed",
  compound: "mixed",
  combined: "mixed",
};
const query = new URLSearchParams(location.search);
let repairData, slipData;
let lang = query.get("lang") === "en" ? "en" : "zh",
  data,
  record,
  method = "active",
  current = 0,
  guess = null,
  open = false,
  split = "holdout";
function t(key) {
  return (lang === "zh" ? ZH : EN)[key] ?? key;
}
function name(key) {
  return t(aliases[key] || key);
}
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function fmt(n, digits = 2) {
  return typeof n === "number" && Number.isFinite(n)
    ? Number(n.toFixed(digits)).toString()
    : "—";
}
function option(el, value, text) {
  const o = node("option", text);
  o.value = value;
  el.append(o);
}
function options(el, values, render, selected) {
  el.replaceChildren();
  for (const val of values) option(el, val, render(val));
  el.value = selected;
}
function result() {
  return record.results[method];
}
function setCase(id) {
  record = data.cases.find((c) => c.id === id) || data.cases[0];
  current = 0;
  open = false;
  guess = null;
  render();
}
function metric(label, value, comparison) {
  const item = node("div", undefined, "metric");
  item.append(node("small", label), node("b", value));
  if (comparison) item.append(node("small", comparison));
  return item;
}
function renderStep() {
  const steps = result().steps,
    step = steps[current];
  $("probe-title").textContent = t(step.profile);
  // Plot the prescribed forward request in the public four-second probe.
  // These are commands; the evidence cards below use measured sensor signals.
  const speeds = {
    stand: [[0, 0]],
    crawl: [[0, 0.08]],
    stride: [[0, 0.18]],
    pulse: Array.from({ length: 10 }, (_, i) => [
      i * 0.4,
      i % 2 === 0 ? 0.18 : 0.04,
    ]),
    stop_go: [
      [0, 0],
      [1.3, 0.16],
      [2.4, 0],
      [3.1, 0.16],
    ],
  };
  const segments = speeds[step.profile];
  $("command-wave").style.display = segments ? "" : "none";
  if (segments) {
    const points = [];
    segments.forEach(([start, speed], i) => {
      const end = segments[i + 1]?.[0] ?? 4;
      points.push(
        [4 + 43 * start, 30 - speed * 138],
        [4 + 43 * end, 30 - speed * 138],
      );
    });
    $("command-line").setAttribute(
      "points",
      points.map((p) => p.join(",")).join(" "),
    );
    $("command-wave").setAttribute(
      "aria-label",
      lang === "zh" ? "四秒速度指令" : "Four-second forward command",
    );
  }
  $("counter").textContent =
    t("step") + " " + (current + 1) + " / " + steps.length;
  const description = t("profiles")[step.profile] || step.profile;
  $("probe-desc").textContent =
    description +
    " · 4 s" +
    (method === "active" && Number.isFinite(step.expected_gain_bits)
      ? " · " + t("gain") + " " + fmt(step.expected_gain_bits, 2) + " bit"
      : "");
  $("observations").replaceChildren();
  for (const e of (step.evidence || []).slice(0, 3)) {
    const def = FEATURES[e.feature] || [e.feature, e.feature, ""];
    const val = fmt(e.value, 3) + (def[2] ? " " + def[2] : "");
    const comparison =
      name(step.top_label) +
      " " +
      fmt(e.nearest_calibration, 3) +
      " / " +
      name(e.alternative_label) +
      " " +
      fmt(e.alternative_calibration, 3);
    $("observations").append(
      metric(def[lang === "zh" ? 0 : 1], val, comparison),
    );
  }
  if (!$("observations").childElementCount) {
    for (const [key, value] of Object.entries(step.features || {}).slice(
      0,
      3,
    )) {
      const def = FEATURES[key] || [key, key, ""];
      $("observations").append(
        metric(def[lang === "zh" ? 0 : 1], fmt(value, 3) + " " + def[2]),
      );
    }
  }
  const sorted = Object.entries(step.scores || {}).sort((a, b) => b[1] - a[1]);
  $("ranks").replaceChildren(
    ...sorted.map(([label, score]) => {
      const row = node("div", undefined, "rank"),
        track = node("div", undefined, "track"),
        bar = node("div", undefined, "fill");
      bar.style.width = Math.max(0, Math.min(1, score)) * 100 + "%";
      track.append(bar);
      row.append(
        node("span", name(label)),
        track,
        node("output", score > 0 && score < 0.001 ? "<0.001" : fmt(score, 3)),
      );
      return row;
    }),
  );
  $("score-label").textContent = t("score");
  $("rank-caption").textContent =
    t("rankNote") +
    " " +
    (step.support ? "" : t("outlier") + " ") +
    t("fitLag");
  $("prev").disabled = current === 0;
  $("next").disabled = current === steps.length - 1;
  $("next").textContent = t(current === steps.length - 1 ? "last" : "next");
  $("progress").replaceChildren(
    ...steps.map((_, i) =>
      node("span", undefined, "tick" + (i <= current ? " on" : "")),
    ),
  );
}
function renderChoices() {
  const labels = Object.keys(result().steps[current].scores || {});
  if (!labels.includes("mixed")) labels.push("mixed");
  if (!labels.includes("unknown")) labels.push("unknown");
  const legend = node("legend", t("which"), "sr");
  $("choices").replaceChildren(
    legend,
    ...labels.map((key) => {
      const label = node("label", undefined, "choice"),
        input = document.createElement("input");
      input.type = "radio";
      input.name = "guess";
      input.value = key;
      input.checked = guess === key;
      input.disabled = open;
      input.addEventListener("change", () => {
        guess = key;
      });
      label.append(input, document.createTextNode(name(key)));
      return label;
    }),
  );
  $("unseal").textContent = t(open ? "revealed" : "unseal");
  $("unseal").disabled = open;
  const panel = $("answer");
  panel.hidden = !open;
  panel.replaceChildren();
  if (!open) return;
  const truth = record.truth;
  if (guess)
    panel.append(
      node(
        "p",
        guess === "unknown"
          ? t("verdictSkip")
          : guess === truth
            ? t("verdictFit")
            : t("verdictMiss"),
      ),
    );
  const actual = node("p");
  actual.append(
    node("b", t("actual") + " · "),
    document.createTextNode(name(truth)),
  );
  panel.append(actual);
  const decision = node("p");
  decision.append(
    node("b", t("model") + " · "),
    document.createTextNode(name(result().diagnosis)),
  );
  panel.append(decision);
  if (result().reason) panel.append(node("p", t(result().reason), "fine"));
  if (record.settings && typeof record.settings === "object") {
    const captions =
      lang === "zh"
        ? {
            imu_delay_ms: "IMU 延迟",
            actuator_delay_ms: "执行器迟滞",
            floor_friction: "地面滑动摩擦系数",
          }
        : {
            imu_delay_ms: "IMU delay",
            actuator_delay_ms: "Actuator lag",
            floor_friction: "Sliding friction",
          };
    const settings = Object.keys(captions)
      .filter((k) => Number.isFinite(record.settings[k]))
      .map(
        (k) =>
          captions[k] +
          " " +
          record.settings[k] +
          (k.endsWith("_ms") ? " ms" : ""),
      );
    if (settings.length) panel.append(node("p", settings.join(" · "), "fine"));
  }
  const advance = node("button", t("nextCase"), "case-advance");
  advance.type = "button";
  advance.addEventListener("click", () =>
    setCase(
      data.cases[(data.cases.indexOf(record) + 1) % data.cases.length].id,
    ),
  );
  panel.append(advance);
}
function renderRepair() {
  const section = $("repair");
  const rows = open
    ? repairData?.cases?.filter((item) => item.id === record.id)
    : null;
  section.hidden = !rows?.length;
  if (section.hidden) return;
  const applied = rows[0].apply_by_diagnosis;
  $("repair-case").textContent = record.id;
  $("repair-action").textContent = t(
    applied ? "enabledRepair" : "skippedRepair",
  );
  const head = node("tr");
  for (const key of ["speed", "before", applied ? "compensated" : "shadow"])
    head.append(node("th", t(key)));
  $("repair-head").replaceChildren(head);
  function display(outcome) {
    return (
      fmt(outcome.forward_m, 3) +
      " m · " +
      t(outcome.outcome === "finished" ? "ended" : "fell") +
      (outcome.outcome === "fell" ? " " + fmt(outcome.end_s, 2) + " s" : "")
    );
  }
  $("repair-rows").replaceChildren(
    ...rows.map((item) => {
      const tr = node("tr");
      for (const cell of [
        fmt(item.speed_mps) + " m/s",
        display(item.unchanged),
        display(item.observer),
      ])
        tr.append(node("td", cell));
      return tr;
    }),
  );
  $("repair-note").textContent =
    t("repairNote") + (applied ? "" : " " + t("shadowNote"));
}
function renderSlip() {
  const view = $("slip-study"),
    arms = ["baseline", "shift", "shift_fk"];
  view.hidden = !arms.every((arm) => slipData?.metrics?.[arm]);
  if (view.hidden) return;
  const heading = node("tr");
  for (const key of [
    "slipArm",
    "slipHits",
    "slipCorrect",
    "incorrect",
    "declined",
  ])
    heading.append(node("th", t(key)));
  $("slip-head").replaceChildren(heading);
  const armKeys = ["slipBaseline", "slipShift", "slipFk"];
  $("slip-rows").replaceChildren(
    ...arms.map((arm, i) => {
      const stats = slipData.metrics[arm],
        row = node("tr");
      for (const text of [
        t(armKeys[i]),
        stats.friction_hits + " / " + stats.friction_cases,
        stats.correct + " / " + stats.cases,
        String(stats.wrong),
        String(stats.rejected),
      ])
        row.append(node("td", text));
      return row;
    }),
  );
}
function renderMetrics() {
  const methods = ["active", "fixed", "random"].filter(
    (k) => data.metrics[k]?.[split],
  );
  $("budget").textContent = t("budget") + " · " + data.budget;
  const select = document.createElement("select");
  select.setAttribute("aria-label", t("scope"));
  options(
    select,
    ["holdout", "challenge"].filter((k) => data.metrics.active[k]),
    t,
    split,
  );
  select.addEventListener("change", () => {
    split = select.value;
    renderMetrics();
  });
  $("scope").replaceChildren(
    document.createTextNode(t("scope") + "　"),
    select,
  );
  $("sample-note").textContent =
    t("randomNote") + " " + (split === "holdout" ? t("cost") : "");
  const h = node("tr");
  const columns =
    split === "holdout"
      ? [
          "methodLabel",
          "count",
          "correct",
          "incorrect",
          "declined",
          "mean",
          "charged",
        ]
      : ["methodLabel", "count", "incorrect", "declined", "mean"];
  for (const key of columns) h.append(node("th", t(key)));
  $("metrics-head").replaceChildren(h);
  $("metrics").replaceChildren(
    ...methods.map((m) => {
      const a = data.metrics[m][split],
        row = node("tr");
      const items =
        split === "holdout"
          ? [
              a.cases,
              a.correct,
              a.wrong,
              a.rejected,
              a.mean_probes,
              a.mean_charged_probes,
            ]
          : [a.cases, a.wrong, a.rejected, a.mean_probes];
      row.append(node("td", t(m)));
      for (const value of items) row.append(node("td", fmt(value)));
      return row;
    }),
  );
}
function render() {
  document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
  document.title = t("title") + " · SimTrail";
  for (const el of document.querySelectorAll("[data-i]"))
    el.textContent = t(el.dataset.i);
  $("lang").textContent = lang === "zh" ? "English" : "中文";
  if (!data) return;
  options(
    $("case"),
    data.cases.map((c) => c.id),
    (x) => x,
    record.id,
  );
  options(
    $("method"),
    ["active", "fixed", "random"].filter((k) => record.results[k]),
    t,
    method,
  );
  renderStep();
  renderChoices();
  renderRepair();
  renderMetrics();
  renderSlip();
}
$("case").addEventListener("change", () => setCase($("case").value));
$("method").addEventListener("change", () => {
  method = $("method").value;
  current = 0;
  render();
});
$("prev").addEventListener("click", () => {
  if (current > 0) {
    current--;
    render();
  }
});
$("next").addEventListener("click", () => {
  if (current + 1 < result().steps.length) {
    current++;
    render();
  }
});
$("unseal").addEventListener("click", () => {
  open = true;
  renderChoices();
  renderRepair();
});
$("lang").addEventListener("click", () => {
  lang = lang === "zh" ? "en" : "zh";
  render();
});
render();
try {
  const response = await fetch("./benchmark.json");
  if (!response.ok) throw Error(String(response.status));
  data = await response.json();
  if (
    !data.cases?.length ||
    !data.metrics ||
    !data.cases[0].results.active.steps.length
  )
    throw Error("Incomplete experiment");
  setCase(query.get("case"));
  $("lab").hidden = false;
  $("status").hidden = true;
  void fetch("./slip.json")
    .then((response) => (response.ok ? response.json() : null))
    .then((report) => {
      if (report?.schema === "simtrail.slip-study/1") {
        slipData = report;
        renderSlip();
      }
    })
    .catch(() => {
      /* Standalone diagnosis exports may omit the additional study. */
    });
  try {
    const repairResponse = await fetch("./repairs.json");
    if (repairResponse.ok) {
      const report = await repairResponse.json();
      if (
        report.schema === "simtrail.blind-repair/1" &&
        Array.isArray(report.cases)
      ) {
        repairData = report;
        renderRepair();
      }
    }
  } catch {
    /* Optional repair evidence may be absent from exported datasets. */
  }
} catch (_) {
  data = null;
  $("status").textContent = t("loadError");
  $("status").setAttribute("role", "alert");
}
