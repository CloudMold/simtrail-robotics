const el = (id) => document.getElementById(id);
const tag = (name, value, cls) => {
  const node = document.createElement(name);
  if (value !== undefined) node.textContent = String(value);
  if (cls) node.className = cls;
  return node;
};
const copy = {
  zh: {
    protocol: "如何准备测量与治具 ↗",
    title: "机器鸭首启体检单",
    intro: "上电后先检查关节、惯性传感器和足底开关，再用相同项目核对修正效果。",
    detective: "盲诊室",
    choose: "选择演示记录",
    import: "打开本地 JSON",
    download: "导出报告 ↓",
    unit: "设备序列号",
    shadow: "供人工复核，不能据此自动放行。",
    first: "初检",
    retest: "复测",
    checklist: "检查明细",
    filter: "筛选",
    raw: "查看本次原始测量 ↗",
    diffTitle: "修正前后",
    evaluate: "在本机检查",
    cancel: "取消",
    all: "全部检查",
    attention: "需要处理",
    PASS: "符合配方",
    FAIL: "发现异常",
    INCONCLUSIVE: "证据不足",
    synthetic: "合成演示数据",
    hardware: "来源声明为实物测量",
    unknown: "来源未说明",
    profile: "机型配方",
    fixture: "治具",
    firmware: "固件版本",
    time: "采集时间",
    run: "记录编号",
    source: "数据来源",
    rule: "规则版本",
    revision: "硬件版本",
    joint: "关节位置与方向",
    imu: "惯性传感器朝向",
    foot: "足底开关",
    capture: "采集记录",
    expected: "预期",
    measured: "实测",
    reason: "解释",
    action: "下一步",
    none: "当前筛选下没有检查项。",
    changes: "项状态发生变化",
    unchanged: "项保持原状态",
    imported: "本地文件 · 仅查看报告中记录的结果，未重新核验原始数据。",
    evaluated: "本机规则引擎已检查本次输入。",
    localHelp:
      "可导入测量 JSON，在本机规则引擎检查后导出报告。已生成的报告也可以直接查看。",
    publicHelp:
      "可打开已生成的报告 JSON，数据仅在浏览器中读取。原始测量文件需在本机运行规则检查。",
    pendingHelp: "确认后把这份测量发送到本机 SimTrail 服务，只计算体检结果。",
    staticHelp:
      "这是原始测量。在线演示只展示已生成的报告。如需检查自己的测量，请在本机运行 SimTrail。",
    localOnly: "去本机检查",
    invalid: "文件不符合支持的测量或报告格式。",
    large: "文件过大，请选择小于 2 MB 的 JSON。",
    loading: "正在读取演示记录…",
    loadError: "演示记录无法读取，仍可打开本地报告。",
    readError: "读取失败，请重试。",
    newFile: "本地记录",
    reportLabel: "检查记录",
    failedDemo: "异常与修正复测",
    healthyDemo: "完整参考样例",
    missingDemo: "缺少测量的样例",
    demo: "演示",
    more: "原始证据",
    sourceText: "原报告",
    requestFailed: "本机检查未成功",
    change: "状态变化",
    warning: "测量数据不全或不稳定，请按下方说明重新采集。",
  },
  en: {
    protocol: "Capture and fixture guide ↗",
    title: "Robot duck first-boot check",
    intro:
      "Inspect the joints, IMU orientation and foot switches, then repeat the same checks after a correction.",
    detective: "Blind diagnosis",
    choose: "Demo record",
    import: "Open local JSON",
    download: "Export report ↓",
    unit: "Unit serial",
    shadow:
      "For technician review. Production release requires a separate decision.",
    first: "Initial check",
    retest: "Retest",
    checklist: "Inspection results",
    filter: "Filter",
    raw: "View raw measurements ↗",
    diffTitle: "What changed",
    evaluate: "Evaluate locally",
    cancel: "Cancel",
    all: "All checks",
    attention: "Needs attention",
    PASS: "Passed checks",
    FAIL: "Failed checks",
    INCONCLUSIVE: "Inconclusive",
    synthetic: "Synthetic demonstration",
    hardware: "Declared hardware capture",
    unknown: "Unspecified source",
    profile: "Model profile",
    fixture: "Fixture",
    firmware: "Firmware",
    time: "Capture time",
    run: "Run ID",
    source: "Input source",
    rule: "Rule version",
    revision: "Hardware revision",
    joint: "Joint position & direction",
    imu: "IMU orientation",
    foot: "Foot switches",
    capture: "Capture quality",
    expected: "Expected",
    measured: "Measured",
    reason: "Finding",
    action: "Next step",
    none: "No checks match this filter.",
    changes: "changed",
    unchanged: "unchanged",
    imported:
      "Local file · showing the recorded decision without reevaluating its inputs.",
    evaluated: "The local rules evaluated this capture.",
    localHelp:
      "Open a measurement JSON to evaluate it on this machine, or view an exported report.",
    publicHelp:
      "Open an exported report to inspect it in this browser. New measurements can be evaluated by the local SimTrail service.",
    pendingHelp:
      "Confirm to send the measurements to your local SimTrail service for evaluation.",
    staticHelp:
      "This file contains raw measurements. Use the local SimTrail service to evaluate them. The public page can display an exported report.",
    localOnly: "Local setup",
    invalid: "Unrecognized or incomplete measurement/report JSON.",
    large: "Choose a JSON file smaller than 2 MB.",
    loading: "Loading demo records…",
    loadError: "Demo data unavailable. You can still open a local report.",
    readError: "Could not read the file. Try again.",
    newFile: "Local record",
    reportLabel: "Inspection record",
    failedDemo: "Failure and retest",
    healthyDemo: "Reference example",
    missingDemo: "Incomplete capture",
    demo: "Demo",
    more: "Evidence values",
    sourceText: "Original report (Chinese)",
    requestFailed: "Local evaluation failed",
    change: "Status change",
    warning:
      "Some readings are missing or unstable. Repeat their capture before proceeding.",
  },
};
const judgments = {
  joint_offset: [
    "Neutral joint reading is outside the recipe window.",
    "Check the named joint in the fixture, repeat the neutral reference and rerun all three joint positions.",
  ],
  joint_direction: [
    "Measured rotation disagrees with the prescribed direction.",
    "Review the channel mapping and direction with the unit supported, then repeat the three positions.",
  ],
  joint_travel: [
    "The measured change in joint angle is outside the recipe window.",
    "Inspect the mounting and reference marks, then repeat the position sweep.",
  ],
  joint_position: [
    "A joint position is outside the reference window.",
    "Verify the joint ID, seating and calibration before retesting.",
  ],
  imu_orientation: [
    "The measured gravity vector disagrees with the jig orientation.",
    "Check the marked jig pose and sensor-axis mapping; capture all IMU poses again.",
  ],
  switch_mismatch: [
    "Switch state disagrees with the reference load condition.",
    "Verify the indicated side, switch binding and response to each load condition, then repeat.",
  ],
  missing_evidence: [
    "Required readings are missing.",
    "Repeat the specified measurements.",
  ],
  invalid_evidence: [
    "The supplied readings cannot be used for this check.",
    "Inspect capture units, fields and acquisition timing, then repeat.",
  ],
  unstable_evidence: [
    "The measurement is unstable.",
    "Hold the fixture steady and reacquire the samples.",
  ],
  unsupported_profile: [
    "The selected profile is unsupported.",
    "Use the matching supported model profile.",
  ],
  capture_metadata: [
    "The acquisition metadata could not be verified.",
    "Check the device, run and fixture identifiers and the capture times.",
  ],
  unexpected_channels: [
    "The supplied channels do not match the profile.",
    "Check channel names and repeat acquisition.",
  ],
  pass: [
    "The readings meet the recipe criteria.",
    "Retain this record for comparison.",
  ],
};
let recipe = null,
  recipeHash = null;
let lang = "zh",
  cases = [],
  active = 0,
  phase = "before",
  imported = null,
  mode = "demo",
  pending = null,
  seq = 0;
const states = ["FAIL", "INCONCLUSIVE", "PASS"];
const t = (k) => copy[lang][k] ?? k;
const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(
  location.hostname,
);
let local = false;
const msg = (text = "") => {
  el("message").textContent = text;
};
const object = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);
function unpack(data) {
  const r = data?.report || data;
  if (
    !object(r) ||
    r.schema !== "simtrail.inspection-report/1" ||
    !states.includes(r.status) ||
    !Array.isArray(r.checks) ||
    !r.checks.length ||
    r.checks.length > 500
  )
    throw new Error(t("invalid"));
  const ids = new Set();
  for (const c of r.checks) {
    if (
      !object(c) ||
      typeof c.id !== "string" ||
      ids.has(c.id) ||
      !states.includes(c.status)
    )
      throw new Error(t("invalid"));
    ids.add(c.id);
  }
  const summary = states.find((value) =>
    r.checks.some((c) => c.status === value),
  );
  if (
    summary !== r.status ||
    !object(r.counts) ||
    states.some(
      (value) =>
        r.counts[value] !== r.checks.filter((c) => c.status === value).length,
    )
  )
    throw new Error(t("invalid"));
  return r;
}
function category(c) {
  if (["joint", "imu", "foot", "capture"].includes(c.category))
    return c.category;
  return c.id.startsWith("joint.")
    ? "joint"
    : c.id.startsWith("imu.")
      ? "imu"
      : c.id.startsWith("foot.")
        ? "foot"
        : "capture";
}
function friendly(id) {
  return id.split(".").slice(1).join(" · ").replaceAll("_", " ") || id;
}
const channelLabels = {
  level: ["机身水平", "Level"],
  nose_up: ["机身前端朝上", "Nose up"],
  left_up: ["机身左侧朝上", "Left side up"],
  free: ["双脚释放", "Both feet released"],
  left: ["仅左脚受压", "Left loaded"],
  right: ["仅右脚受压", "Right loaded"],
  both: ["双脚同时受压", "Both loaded"],
  validation: ["采集与治具信息", "Capture and fixture metadata"],
};
function label(c) {
  const name = c.id.split(".").slice(1).join(".");
  if (category(c) === "joint" && lang === "zh") {
    const parts = {
      left: "左",
      right: "右",
      hip: "髋",
      knee: "膝",
      ankle: "踝",
      neck: "颈部",
      head: "头部",
      yaw: "偏航",
      roll: "横滚",
      pitch: "俯仰",
    };
    const tokens = name.split("_");
    if (tokens.every((x) => Object.hasOwn(parts, x)))
      return tokens.map((x) => parts[x]).join("") + " · " + name;
  }
  return (
    channelLabels[name]?.[lang === "zh" ? 0 : 1] ||
    (lang === "en" ? friendly(c.id) : c.label || c.id)
  );
}
function englishEvidence(c, r) {
  const key = c.id.split(".").at(-1),
    ev = c.evidence || {},
    cfg = recipeHash === r.recipe_sha256 ? recipe : null;
  const fmt = (v, n = 2) =>
    typeof v === "number" && Number.isFinite(v) ? v.toFixed(n) : "—";
  const contact = (vals) =>
    Array.isArray(vals) &&
    vals.length === 2 &&
    vals.every((v) => typeof v === "boolean")
      ? vals.map((v, i) => (i ? "R " : "L ") + (v ? "on" : "off")).join(" / ")
      : null;
  const angles = (p) =>
    ["zero", "positive", "negative"].map((k) => fmt(p[k]) + "°").join(" / ");
  if (c.category === "joint" && ev.pose_deg)
    return [
      cfg
        ? angles(cfg.joint_fixture_deg) +
          " (±" +
          fmt(cfg.joint_error_deg, 0) +
          "°)"
        : null,
      angles(ev.pose_deg),
    ];
  if (c.category === "imu" && Array.isArray(ev.mean_mps2))
    return [
      cfg
        ? cfg.imu_static_specific_force_unit_vectors[key]?.join(" / ") +
          " unit vector; " +
          fmt(cfg.gravity_mps2) +
          " m/s²; ≤" +
          fmt(cfg.imu_direction_error_deg, 0) +
          "°"
        : null,
      ev.mean_mps2.map((x) => fmt(x)).join(" / ") +
        " m/s² · " +
        fmt(ev.angular_error_deg, 1) +
        "° from reference",
    ];
  if (c.category === "foot" && Array.isArray(ev.observed))
    return [contact(ev.expected), ev.observed.map(contact).join(", ")];
  return [null, null];
}
function plain(x) {
  return typeof x === "string" ? x : JSON.stringify(x);
}
function beforeAfter(entry) {
  return unpack(entry[phase]);
}
function statusBadge(v) {
  return tag("span", t(v), "tag " + v.toLowerCase());
}
function option(v, s) {
  const o = tag("option", s);
  o.value = v;
  return o;
}
function detail(dl, k, v) {
  if (v === undefined || v === null || v === "") return;
  const row = tag("div");
  row.append(tag("dt", k), tag("dd", plain(v)));
  dl.append(row);
}
function caseName(entry) {
  const r = unpack(entry.before);
  const kind = entry.after
    ? "failedDemo"
    : r.status === "INCONCLUSIVE"
      ? "missingDemo"
      : r.status === "PASS"
        ? "healthyDemo"
        : "failedDemo";
  return (r.unit_id || "—") + " · " + t(kind);
}
function rebuildCases() {
  el("case").replaceChildren(
    ...cases.map((entry, i) => option(String(i), caseName(entry))),
  );
  if (mode !== "demo") el("case").append(option("local", t("newFile")));
  el("case").value = mode === "demo" ? String(active) : "local";
  el("case").disabled = cases.length === 0;
}
function makeChecks(r) {
  const box = el("checks-list");
  box.replaceChildren();
  const filtered = r.checks.filter(
    (c) => el("filter").value !== "attention" || c.status !== "PASS",
  );
  for (const cat of ["capture", "joint", "imu", "foot"]) {
    const items = filtered
      .filter((c) => category(c) === cat)
      .sort((a, b) => states.indexOf(a.status) - states.indexOf(b.status));
    if (!items.length) continue;
    box.append(tag("h3", t(cat), "group-title"));
    for (const c of items) {
      const det = tag("details");
      det.open = c.status !== "PASS";
      const sm = tag("summary");
      sm.className = "row-head";
      sm.append(tag("strong", label(c)), statusBadge(c.status));
      det.append(sm);
      const dl = tag("dl");
      dl.className = "evidence";
      if (lang === "zh") {
        for (const k of ["reason", "expected", "measured", "action"])
          detail(dl, t(k), c[k]);
      } else {
        const guidance =
          judgments[c.code] || (c.status === "PASS" ? judgments.pass : null);
        detail(dl, t("reason"), guidance?.[0] || c.code || c.status);
        const [expected, measured] = englishEvidence(c, r);
        detail(dl, t("expected"), expected);
        detail(dl, t("measured"), measured);
        detail(dl, t("action"), guidance?.[1]);
        if (!expected || !measured)
          detail(
            dl,
            t("sourceText"),
            [c.reason, c.expected, c.measured]
              .filter(Boolean)
              .map(plain)
              .join(" / "),
          );
      }
      det.append(dl);
      if (object(c.evidence) && Object.keys(c.evidence).length) {
        const more = tag("details");
        const hd = tag("summary", t("more"));
        more.append(hd, tag("pre", JSON.stringify(c.evidence, null, 2)));
        det.append(more);
      }
      box.append(det);
    }
  }
  if (!filtered.length) box.append(tag("p", t("none"), "local-note"));
}
function renderDiff(entry, r) {
  const cmp = entry?.comparison || entry?.after?.comparison || null;
  el("delta").hidden = !cmp || (mode === "demo" && phase !== "after");
  el("changes").replaceChildren();
  if (el("delta").hidden) return;
  const changes = Array.isArray(cmp.changes) ? cmp.changes : [];
  el("diff-summary").textContent = [
    changes.length + " " + t("changes"),
    Number.isInteger(cmp.unchanged) ? cmp.unchanged + " " + t("unchanged") : "",
  ]
    .filter(Boolean)
    .join(" · ");
  for (const v of changes) {
    if (
      !object(v) ||
      typeof v.id !== "string" ||
      !states.includes(v.before) ||
      !states.includes(v.after)
    )
      continue;
    const c = r.checks.find((x) => x.id === v.id);
    const line = tag("div");
    line.className = "change";
    const statuses = tag("span");
    statuses.append(statusBadge(v.before), " → ", statusBadge(v.after));
    line.append(tag("span", c ? label(c) : v.id), statuses);
    el("changes").append(line);
  }
}
function draw(resetFilter = false) {
  const entry = mode === "demo" ? cases[active] : imported;
  if (!entry) return;
  const r = beforeAfter(entry);
  el("work").hidden = false;
  el("export").disabled = false;
  el("phases").hidden = !entry.after;
  el("before").setAttribute("aria-pressed", String(phase === "before"));
  el("after").setAttribute("aria-pressed", String(phase === "after"));
  el("overall").textContent = t(r.status);
  el("ticket-status").className = "ticket-status " + r.status.toLowerCase();
  el("serial").textContent = r.unit_id || "—";
  el("source").textContent = t(
    r.source === "synthetic"
      ? "synthetic"
      : r.source === "hardware"
        ? "hardware"
        : "unknown",
  );
  const facts = el("facts");
  facts.replaceChildren();
  for (const [key, v] of [
    ["profile", r.profile],
    ["revision", r.hardware_revision],
    ["firmware", r.firmware],
    ["fixture", r.fixture_id],
    ["time", r.recorded_at],
    ["run", r.run_id],
    ["rule", r.rule_version],
  ])
    detail(facts, t(key), v);
  const selected = resetFilter
    ? r.status === "PASS"
      ? "all"
      : "attention"
    : el("filter").value || "attention";
  el("filter").replaceChildren(
    option("attention", t("attention")),
    option("all", t("all")),
  );
  el("filter").value = selected;
  const counts = el("counts");
  counts.replaceChildren(
    ...states.map((s) =>
      tag("span", t(s) + " " + r.checks.filter((c) => c.status === s).length),
    ),
  );
  el("local-note").textContent =
    mode === "imported"
      ? t("imported")
      : mode === "evaluated"
        ? t("evaluated")
        : local
          ? t("localHelp")
          : t("publicHelp");
  const raw = entry[phase + "_input_url"];
  el("raw-link").hidden = !(
    mode === "demo" &&
    typeof raw === "string" &&
    raw.startsWith("samples/") &&
    /^[a-zA-Z0-9_./-]+$/.test(raw) &&
    !raw.includes("..")
  );
  if (!el("raw-link").hidden) el("raw-link").href = raw;
  else el("raw-link").removeAttribute("href");
  makeChecks(r);
  renderDiff(entry, r);
}
function changeCase(i) {
  if (i === "local") return;
  ++seq;
  mode = "demo";
  active = Number(i);
  phase = "before";
  pending = null;
  el("pending").hidden = true;
  msg();
  rebuildCases();
  draw(true);
}
function showReport(raw, source) {
  unpack(raw);
  mode = source;
  imported = { before: raw, comparison: raw.comparison };
  phase = "before";
  rebuildCases();
  draw(true);
}
function showPending() {
  if (!pending) {
    el("pending").hidden = true;
    return;
  }
  el("pending").hidden = false;
  el("pending-name").textContent = pending.name;
  el("pending-text").textContent = t(local ? "pendingHelp" : "staticHelp");
  el("evaluate").hidden = !local;
}
function translate() {
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  document.title = t("title") + " · SimTrail";
  document.querySelectorAll("[data-i]").forEach((e) => {
    e.textContent = t(e.dataset.i);
  });
  el("phases").setAttribute("aria-label", t("reportLabel"));
  el("lang").textContent = lang === "zh" ? "English" : "中文";
  rebuildCases();
  showPending();
  draw();
}
el("lang").addEventListener("click", () => {
  lang = lang === "zh" ? "en" : "zh";
  translate();
});
el("case").addEventListener("change", (e) => changeCase(e.target.value));
for (const k of ["before", "after"])
  el(k).addEventListener("click", () => {
    phase = k;
    draw(true);
  });
el("filter").addEventListener("change", () => draw());
el("cancel").addEventListener("click", () => {
  ++seq;
  pending = null;
  showPending();
});
el("file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const token = ++seq;
  pending = null;
  showPending();
  msg();
  try {
    if (file.size > 2_000_000) throw new Error(t("large"));
    const rawText = await file.text();
    const raw = JSON.parse(rawText);
    if (token !== seq) return;
    if (raw?.schema === "simtrail.inspection-input/1") {
      pending = { rawText, name: file.name };
      showPending();
    } else showReport(raw, "imported");
  } catch (err) {
    if (token === seq)
      msg(
        err instanceof SyntaxError ? t("invalid") : err.message || t("invalid"),
      );
  }
});
el("evaluate").addEventListener("click", async () => {
  if (!local || !pending) return;
  const token = ++seq;
  el("evaluate").disabled = true;
  msg();
  try {
    const res = await fetch("/api/checkup/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: pending.rawText,
    });
    const data = await res.json();
    if (token !== seq) return;
    if (!res.ok) throw new Error(data.error || t("requestFailed"));
    showReport(data, "evaluated");
    pending = null;
    showPending();
  } catch (err) {
    if (token === seq) msg(t("requestFailed") + " · " + err.message);
  } finally {
    el("evaluate").disabled = false;
  }
});
el("export").addEventListener("click", () => {
  const r = (mode === "demo" ? cases[active] : imported)[phase];
  const blob = new Blob([JSON.stringify(r, null, 2) + "\n"], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob),
    a = document.createElement("a");
  a.href = url;
  a.download =
    "simtrail-" +
    String(unpack(r).run_id || "check").replace(/[^a-zA-Z0-9_-]/g, "_") +
    ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
translate();
if (loopback) {
  fetch("/api/status", { signal: AbortSignal.timeout(2500) })
    .then((response) => (response.ok ? response.json() : null))
    .then((data) => {
      if (data?.mode === "local" && data.checkup === true) {
        local = true;
        showPending();
        draw();
      }
    })
    .catch(() => {});
}
msg(t("loading"));
fetch("./demo.json")
  .then((r) => {
    if (!r.ok) throw new Error();
    return r.json();
  })
  .then((data) => {
    if (
      data.schema !== "simtrail.checkup-demo/1" ||
      !Array.isArray(data.cases) ||
      !data.cases.length
    )
      throw new Error();
    for (const item of data.cases) {
      unpack(item.before);
      if (item.after) unpack(item.after);
    }
    recipe = data.recipe || null;
    recipeHash = data.recipe_sha256 || null;
    cases = data.cases;
    active = Math.max(
      0,
      cases.findIndex((s) => s.after),
    );
    if (mode === "demo") msg();
    translate();
    if (mode === "demo") draw(true);
  })
  .catch(() => {
    if (mode === "demo") msg(t("loadError"));
  });
