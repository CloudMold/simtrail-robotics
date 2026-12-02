"use strict";
const packet = JSON.parse(document.getElementById("packet").textContent);
const form = packet.form;
const $ = (id) => document.getElementById(id);
const tr = (zh, en) => (packet.language === "en" ? en : zh);
const phrases = {
  identity: tr("核对工位与本次采集", "Check the station and acquisition"),
  layout: tr("查看登记秤位图", "Show registered scale layout"),
  operator: tr("实际操作员编号", "Actual operator ID"),
  recorded: tr(
    "实际采集开始时间（含时区）",
    "Actual acquisition start, with timezone",
  ),
  resume: tr("恢复本次进度", "Resume this acquisition"),
  resumeHint: tr(
    "选择同一采集编号此前下载的 entry.json",
    "Select a previous entry.json for this acquisition",
  ),
  save: tr("保存取数记录", "Save this transcript"),
  saveHint: tr(
    "下载 entry.json，存入本次证据目录后用 weighing record --entry 交回工位。未填项目以空值保存，可在此页重新载入。",
    "Save entry.json under the evidence root and return it with weighing record --entry. Empty fields remain null. Reopen the download here to continue.",
  ),
  archive: tr(
    "已归档记录发生更正时，保留旧版本和原件，另存更正记录并生成新索引。同一采集编号的重复导出只对应同一次采集。",
    "Keep the original and the prior version after archiving. Save corrections separately and create a new index. Repeated exports with this acquisition ID refer to the same acquisition.",
  ),
  download: tr("下载 entry.json", "Download entry.json"),
  print: tr("打印已填记录", "Print entered readings"),
};
for (const tag of document.querySelectorAll("[data-i]"))
  tag.textContent = phrases[tag.dataset.i];
$("subtitle").textContent = tr(
  "本地手工转录 · operator_transcription",
  "Local operator transcription · operator_transcription",
);
$("guidance").textContent = tr(
  "按原始秤显示填写实际仪器、读数和单位。t_ns 是仪器或采集器实测的单调时钟读数，相对实际采集开始，单位为纳秒；无原始时刻就留空。每次卸载重摆使用本包分别登记的摆位。",
  "Transcribe the instrument actually used, displayed value and unit. t_ns is the observed monotonic time in nanoseconds relative to the actual acquisition start. Leave it empty when the original time is unavailable. Use a separate registered setup after unloading and repositioning.",
);
const phases = new Map([
  ["tare", tr("加载前空载", "Pre-load tare")],
  ["loaded", tr("加载稳定读数", "Loaded reading")],
  ["zero_after", tr("卸载后复零", "Post-load zero")],
]);
const refs = new Map([
  ["placement_ref", tr("本摆位照片相对路径", "Placement image reference")],
  [
    "conditions_ref",
    tr("本摆位工况 JSON 相对路径", "Condition JSON reference"),
  ],
  [
    "footprint_ref",
    tr("本摆位足底接触 JSON 相对路径", "Footprint JSON reference"),
  ],
]);
const rows = new Map(),
  setupInputs = new Map();
const printFields = [];
let dirty = false,
  currentLoad = 0;
function node(tag, text) {
  const elem = document.createElement(tag);
  if (text !== undefined) elem.textContent = text;
  return elem;
}
function message(text, error = false) {
  $("message").textContent = text;
  $("message").classList.toggle("error", error);
}
function facts(label, value) {
  $("facts").append(node("dt", label), node("dd", value ?? "—"));
}
facts(tr("设备 / 运行", "Unit / run"), packet.unit_id + " / " + packet.run_id);
facts(
  tr("治具 / 修订 / 坐标系", "Fixture / revision / frame"),
  [packet.fixture_id, packet.fixture_revision, packet.frame_id].join(" / "),
);
facts(tr("证据来源", "Evidence source"), packet.source);
facts(tr("采集编号", "Acquisition ID"), form.acquisition_id);
facts(tr("登记 SHA-256", "Registration SHA-256"), form.registration_sha256);
function printable(control, parent) {
  const copy = node("span");
  copy.className = "print-value";
  parent.append(copy);
  printFields.push([control, copy]);
}
for (const id of ["operator", "recorded"]) printable($(id), $(id).parentNode);
function setupView(id) {
  const group = node("section"),
    head = node("h2", tr("摆位 ", "Setup ") + id);
  const inputs = new Map();
  group.append(head);
  const links = node("div");
  links.className = "grid";
  for (const [name, label] of refs) {
    const tag = node("label", label),
      control = node("input");
    control.autocomplete = "off";
    control.spellcheck = false;
    control.dataset.setup = id;
    control.dataset.ref = name;
    tag.append(control);
    printable(control, tag);
    links.append(tag);
    inputs.set(name, control);
  }
  group.append(
    links,
    node(
      "p",
      tr(
        "原件路径从本次证据根目录起算。原件尚未取得时留空。",
        "Paths are relative to the evidence root. Leave missing originals empty.",
      ),
    ),
  );
  setupInputs.set(id, inputs);
  const columns = [
    tr("秤位 / 登记仪器", "Scale / registered instrument"),
    tr("实际仪器编号", "Actual instrument ID"),
    tr("原始读数", "Displayed value"),
    tr("实际单位", "Unit"),
    tr("实测 t_ns", "Observed t_ns"),
  ];
  for (const [phase, label] of phases) {
    const table = node("table"),
      headRow = node("tr");
    for (const title of columns) {
      const th = node("th", title);
      th.scope = "col";
      headRow.append(th);
    }
    table.createTHead().append(headRow);
    const body = table.createTBody();
    for (const support of packet.supports) {
      const line = node("tr"),
        name = node("th", support.id);
      name.scope = "row";
      name.append(
        node(
          "small",
          support.expected_instrument ?? tr("仪器待登记", "Instrument pending"),
        ),
      );
      line.append(name);
      line.dataset.setup = id;
      line.dataset.support = support.id;
      line.dataset.phase = phase;
      const values = new Map();
      for (const [i, key] of readingFields.entries()) {
        const cell = node("td");
        cell.dataset.label = columns[i + 1];
        const control = node(key === "unit" ? "select" : "input");
        if (key === "unit") {
          control.append(new Option("—", ""));
          for (const unit of ["mg", "g", "kg"])
            control.append(new Option(unit, unit));
        } else {
          control.autocomplete = "off";
          control.spellcheck = false;
          if (key !== "instrument_id")
            control.inputMode = key === "value" ? "decimal" : "numeric";
        }
        control.dataset.field = key;
        control.setAttribute(
          "aria-label",
          [id, label, support.id, columns[i + 1]].join(" · "),
        );
        cell.append(control);
        printable(control, cell);
        line.append(cell);
        values.set(key, control);
      }
      body.append(line);
      rows.set(rowKey(id, phase, support.id), {
        id,
        phase,
        support: support.id,
        values,
      });
    }
    group.append(node("h3", label), table);
  }
  $("setups").append(group);
}
for (const id of packet.setup_ids) setupView(id);
function updatePrint() {
  for (const [control, copy] of printFields)
    copy.textContent = control.value || " ";
}
window.addEventListener("beforeprint", updatePrint);
$("print").addEventListener("click", () => {
  updatePrint();
  window.print();
});
document.addEventListener("input", (e) => {
  if (e.target !== $("draft")) {
    dirty = true;
    message("");
  }
});
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
const nullable = (value) => (value === "" ? null : value);
function buildEntry() {
  const setups = Array.from(setupInputs, ([id, fields]) => ({
    setup_id: id,
    ...Object.fromEntries(
      Array.from(fields, ([k, c]) => [k, nullable(c.value)]),
    ),
  }));
  const readings = Array.from(rows.values(), (row) => ({
    acquisition_id: form.acquisition_id,
    run_id: packet.run_id,
    unit_id: packet.unit_id,
    setup_id: row.id,
    phase: row.phase,
    support_id: row.support,
    ...Object.fromEntries(
      Array.from(row.values, ([k, c]) => [k, nullable(c.value)]),
    ),
  }));
  return {
    schema: "simtrail.weighing-entry/1",
    worksheet: {
      ...form,
      operator_id: nullable($("operator").value),
      recorded_at: nullable($("recorded").value),
      recording_method: "operator_transcription",
      format: "json",
      setups,
    },
    readings,
  };
}
function apply(entry) {
  const w = entry.worksheet;
  $("operator").value = w.operator_id ?? "";
  $("recorded").value = w.recorded_at ?? "";
  for (const s of w.setups)
    for (const [k, control] of setupInputs.get(s.setup_id))
      control.value = s[k] ?? "";
  for (const r of entry.readings)
    for (const [k, control] of rows.get(
      rowKey(r.setup_id, r.phase, r.support_id),
    ).values)
      control.value = r[k] ?? "";
  updatePrint();
}
$("download").addEventListener("click", () => {
  try {
    const entry = buildEntry();
    validate(entry, packet, tr);
    const raw = new Blob([JSON.stringify(entry) + "\n"], {
      type: "application/json",
    });
    const url = URL.createObjectURL(raw),
      a = node("a");
    a.href = url;
    a.download = "entry.json";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    dirty = false;
    const incomplete = entry.readings.filter((r) =>
      readingFields.some((k) => r[k] === null),
    ).length;
    const missingRefs = entry.worksheet.setups.reduce(
      (n, s) => n + [...refs.keys()].filter((k) => s[k] === null).length,
      0,
    );
    message(
      tr(
        "已生成 entry.json。未填完整的读数行 ",
        "entry.json is ready. Incomplete reading rows: ",
      ) +
        incomplete +
        tr("，待补原件路径 ", "; missing original references: ") +
        missingRefs +
        "." +
        (entry.worksheet.operator_id === null ||
        entry.worksheet.recorded_at === null
          ? tr(
              " 这是进度草稿，交回工位前须按原始记录补齐操作员和实际开始时间。",
              " This is a draft. Complete the operator and actual start from the originals before recording it.",
            )
          : ""),
    );
  } catch (e) {
    message(e.message, true);
  }
});
$("draft").addEventListener("change", async () => {
  const token = ++currentLoad,
    input = $("draft"),
    file = input.files[0];
  if (!file) return;
  try {
    if (file.size > 16 * 1024 * 1024)
      error(
        tr(
          "文件过大，请选择本页导出的 JSON。",
          "File too large. Select an entry exported by this page.",
        ),
      );
    const entry = parseDraft(await file.text(), tr);
    if (token !== currentLoad) return;
    validate(entry, packet, tr);
    if (
      dirty &&
      !window.confirm(
        tr(
          "载入文件将替换本页尚未下载的修改，是否继续？",
          "Loading this file replaces the changes not yet downloaded. Continue?",
        ),
      )
    )
      return;
    apply(entry);
    dirty = false;
    message(
      tr(
        "已载入本次采集进度。",
        "This acquisition's saved progress is loaded.",
      ),
    );
  } catch (e) {
    if (token === currentLoad)
      message(
        e instanceof SyntaxError
          ? tr("无法读取有效的 JSON 文件。", "The file is not valid JSON.")
          : e.message,
        true,
      );
  } finally {
    if (token === currentLoad) input.value = "";
  }
});
