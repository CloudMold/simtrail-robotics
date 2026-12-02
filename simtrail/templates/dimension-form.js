"use strict";
const packet = JSON.parse(document.getElementById("packet").textContent);
const $ = (id) => document.getElementById(id);
const fields = packet.template;
const sections = [];
let dirty = false;
let editVersion = 0;

function node(tag, text) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  return item;
}
function facts(list, pairs) {
  for (const [k, v] of pairs)
    list.append(node("dt", k), node("dd", v ?? "待确认"));
}
function input(labelText, type = "text") {
  const label = node("label", labelText);
  const control = node("input");
  control.type = type;
  control.autocomplete = "off";
  label.append(control);
  return [label, control];
}
function addSetup() {
  const root = node("section");
  root.className = "divider";
  const title = node("h3", "摆位 " + (sections.length + 1));
  root.append(title);
  const grid = node("div");
  grid.className = "grid";
  const [idLabel, id] = input("实际摆位编号");
  const unitLabel = node("label", "本次量具读数单位"),
    unit = node("select");
  unit.append(
    new Option("请选择", ""),
    new Option("毫米（mm）", "mm"),
    new Option("英寸（in）", "in"),
  );
  unitLabel.append(unit);
  const [refLabel, ref] = input("摆位照片相对路径"),
    [fileLabel, file] = input("选择原始摆位照片", "file");
  ref.placeholder = "photos/…";
  file.accept = "image/png,image/jpeg,.png,.jpg,.jpeg";
  grid.append(idLabel, unitLabel, refLabel, fileLabel);
  root.append(grid);
  const rows = [];
  for (const axis of packet.axes) {
    const name = axis.axis.toUpperCase(),
      group = node("div");
    function addReading() {
      const pair = node("div");
      pair.className = "grid reading";
      const [valueLabel, value] = input(name + " 轴原始读数"),
        [ridLabel, rid] = input(name + " 轴读数编号");
      value.inputMode = "decimal";
      value.setAttribute("spellcheck", "false");
      pair.append(valueLabel, ridLabel);
      group.append(pair);
      rows.push({ axis: axis.axis, value, rid });
      return value;
    }
    addReading();
    const extra = node("button", "本摆位追加 " + name + " 轴读数");
    extra.type = "button";
    extra.addEventListener("click", () => addReading().focus());
    root.append(group, extra);
  }
  $("setups").append(root);
  sections.push({ id, unit, ref, file, rows });
  return id;
}
function message(text, bad = false) {
  $("message").textContent = text;
  $("message").classList.toggle("error", bad);
}
function fail(control, text) {
  control.focus();
  throw new Error(text);
}
function field(control, label, limit = 96) {
  const value = control.value.trim();
  if (!value) fail(control, "请填写" + label + "。");
  if ([...value].length > limit)
    fail(control, label + "最长 " + limit + " 个字符。");
  if (/[\u0000-\u001f\u007f]/.test(value))
    fail(control, label + "含控制字符。");
  return value;
}
function match(control, registered, label) {
  const value = field(control, label, 256);
  if (registered != null && value !== registered)
    fail(
      control,
      label + "与已登记的 " + registered + " 不一致，请核对实物和工作单。",
    );
  return value;
}
function relative(ref) {
  return (
    ref.length > 0 &&
    !/[:\\\u0000-\u001f\u007f]/.test(ref) &&
    ref.split("/").every((s) => s !== "" && s !== "." && s !== "..")
  );
}
async function placement(section, seen) {
  const ref = section.ref.value.trim(),
    file = section.file.files[0];
  if (!file && !ref) return null;
  if (!file) fail(section.file, "请选择与相对路径对应的原始摆位照片。");
  if (!relative(ref) || ref.split("/").at(-1) !== file.name)
    fail(
      section.ref,
      "请输入证据目录内的相对路径，末尾文件名应与所选照片一致。",
    );
  const data = await file.arrayBuffer(),
    b = new Uint8Array(data);
  const png = [137, 80, 78, 71, 13, 10, 26, 10].every((v, i) => v === b[i]);
  const jpeg = b[0] === 255 && b[1] === 216 && b[2] === 255;
  if (!png && !jpeg)
    fail(section.file, "请使用带原始图像内容的 PNG 或 JPEG 文件。");
  const hash = Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
    (n) => n.toString(16).padStart(2, "0"),
  ).join("");
  if (seen.has(hash))
    fail(section.file, "不同摆位选择了相同照片，请使用对应摆位的原始照片。");
  seen.add(hash);
  return { ref, sha256: hash };
}
function nonempty(section) {
  return (
    section.id.value.trim() ||
    section.unit.value ||
    section.ref.value.trim() ||
    section.file.files.length ||
    section.rows.some((r) => r.value.value.trim() || r.rid.value.trim())
  );
}
async function collect() {
  const unit_id = match($("unit"), packet.unit_id, "母机或装配单元编号");
  const piece_id = match($("piece"), packet.piece_id, "零件序列号");
  const lot_id = match($("lot"), packet.lot_id, "实物批次号");
  if (packet.instrument_id === null)
    fail(
      $("instrument"),
      "本单尚未冻结实际量具编号，请由负责方登记量具并重新生成工作单。",
    );
  const instrument_id = field($("instrument"), "实际量具编号");
  if (packet.instrument_id !== null && instrument_id !== packet.instrument_id)
    fail($("instrument"), "实际量具与计划不一致，请核对仪器和工作单。");
  const operator_id = field($("operator"), "操作员编号", 256);
  const recorded_at = field($("recorded"), "实际测量时间");
  if (
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)$/.test(
      recorded_at,
    ) ||
    !Number.isFinite(Date.parse(recorded_at))
  )
    fail($("recorded"), "请填写实际测量时间以及 Z 或 ±hh:mm 时区。");
  const datePart = recorded_at.slice(0, 10);
  const utcDate = new Date(datePart + "T00:00:00Z");
  if (
    !Number.isFinite(utcDate.getTime()) ||
    utcDate.toISOString().slice(0, 10) !== datePart
  )
    fail($("recorded"), "实际测量日期不存在，请核对年月日。");
  const data = {
    ...fields,
    unit_id,
    piece_id,
    lot_id,
    run_id: packet.run_id,
    instrument_id,
    recorded_at,
    readings: [],
  };
  const observed = [],
    setups = new Set(),
    ids = new Set(),
    photos = new Set(),
    coverage = new Map(packet.axes.map((a) => [a.axis, 0]));
  for (const section of sections.filter(nonempty)) {
    const axesInSetup = new Set();
    const setup_id = field(section.id, "本次摆位编号");
    if (setups.has(setup_id.toLowerCase()))
      fail(section.id, "请为不同摆位填写不同编号。");
    setups.add(setup_id.toLowerCase());
    const measured = section.rows.filter(
      (r) => r.value.value.trim() || r.rid.value.trim(),
    );
    for (const row of measured) {
      const value = field(row.value, row.axis.toUpperCase() + " 轴实测值");
      if (!/^(?:0|[1-9]\d{0,15})(?:\.\d{1,16})?$/.test(value))
        fail(row.value, "请输入非负十进制读数，例如 12.04。");
      const reading_id = field(row.rid, "本次读数编号");
      if (ids.has(reading_id.toLowerCase()))
        fail(row.rid, "读数编号重复，请核对原始记录。");
      ids.add(reading_id.toLowerCase());
      if (!section.unit.value)
        fail(section.unit, "请选择本次量具的实际读数单位。");
      const [whole, fraction = ""] = value.split(".");
      const scaled =
        BigInt(whole + fraction) *
        BigInt(section.unit.value === "mm" ? 1000000 : 25400000);
      const denominator = 10n ** BigInt(fraction.length);
      if (
        scaled % denominator !== 0n ||
        scaled / denominator > 9223372036854775807n
      )
        fail(
          row.value,
          "读数须能在量程内精确换算成整数纳米，请核对单位和小数位。",
        );
      data.readings.push({
        axis: row.axis,
        setup_id,
        reading_id,
        value,
        unit: section.unit.value,
      });
      axesInSetup.add(row.axis);
    }
    for (const axis of axesInSetup) coverage.set(axis, coverage.get(axis) + 1);
    if (!measured.length)
      fail(
        section.rows[0].value,
        "该摆位没有读数。请记录已测轴，未进行的摆位可全部留空。",
      );
    observed.push({ setup_id, placement: await placement(section, photos) });
  }
  const gaps = packet.axes
    .filter((a) => coverage.get(a.axis) < a.min_setups)
    .map(
      (a) =>
        a.axis.toUpperCase() +
        " " +
        coverage.get(a.axis) +
        "/" +
        a.min_setups +
        " 次",
    );
  const missingPhotos = observed.filter((s) => s.placement === null).length;
  if (missingPhotos) gaps.push(missingPhotos + " 个摆位缺照片");
  return {
    document: {
      schema: "simtrail.dimensional-acquisition/1",
      registration_sha256: packet.registration_sha256,
      lot_id,
      operator_id,
      recorded_at,
      method: "operator_worksheet",
      capture: data,
      setups: observed,
    },
    gaps,
  };
}
function save(value) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2) + "\n"], {
      type: "application/json",
    }),
  );
  const link = node("a");
  link.href = url;
  link.download = "acquisition.json";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
$("export").addEventListener("click", async () => {
  if ($("export").disabled) return;
  $("export").disabled = true;
  const startVersion = editVersion;
  try {
    const { document: data, gaps } = await collect();
    if (editVersion !== startVersion)
      throw new Error("导出时填写内容发生变化，请复核后重新导出。");
    save(data);
    dirty = false;
    message(
      "已生成 acquisition.json。" +
        (gaps.length ? "当前待补：" + gaps.join("，") + "。" : "") +
        "请将 JSON 与原图交给本机工位核验。",
    );
  } catch (e) {
    message(e.message, true);
  } finally {
    $("export").disabled = false;
  }
});
$("add").addEventListener("click", () => addSetup().focus());
$("now").addEventListener("click", () => {
  ++editVersion;
  $("recorded").value = new Date().toISOString();
  dirty = true;
});
document.addEventListener("input", () => {
  ++editVersion;
  dirty = true;
  message("");
});
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
facts($("plan"), [
  ["零件 / 侧别", fields.part_id + " / " + fields.side],
  ["母机或装配单元", packet.unit_id],
  ["实物序列号", packet.piece_id],
  ["生产批次", packet.lot_id],
  ["本次采集编号", packet.run_id],
  [
    "治具",
    (fields.fixture_id ?? "待确认") +
      " / " +
      (fields.fixture_revision ?? "待确认"),
  ],
  ["登记量具", packet.instrument_id],
  ["图纸模型", packet.cad_ref],
  ["数据来源", fields.source === "synthetic" ? "合成示例" : "实物采集"],
]);
facts($("digests"), [
  ["尺寸计划 SHA-256", fields.plan_sha256],
  ["注册原件 SHA-256", packet.registration_sha256],
]);
for (const a of packet.axes) {
  const box = node("section");
  box.className = "divider";
  box.append(
    node(
      "h3",
      a.axis.toUpperCase() + " 轴 · 至少 " + a.min_setups + " 次独立摆位",
    ),
  );
  box.append(
    node(
      "p",
      a.instruction ||
        "请按冻结图纸和治具确定该轴的两端外表面；接触点不明确时，先请负责方确认。",
    ),
  );
  const limits = node(
    "p",
    "已登记下限 " +
      (a.lower_mm ?? "待确认") +
      " / 上限 " +
      (a.upper_mm ?? "待确认") +
      " mm。依据：" +
      (a.basis || "待确认"),
  );
  limits.className = "note";
  box.append(limits);
  $("axis-guide").append(box);
}
addSetup();
