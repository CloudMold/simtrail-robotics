"use strict";
const readingFields = ["instrument_id", "value", "unit", "t_ns"];
function rowKey(setup, phase, support) {
  return JSON.stringify([setup, phase, support]);
}
function error(text) {
  throw new Error(text);
}
function exact(obj, keys) {
  return (
    obj !== null &&
    typeof obj === "object" &&
    !Array.isArray(obj) &&
    Object.keys(obj).length === keys.length &&
    keys.every((k) => Object.hasOwn(obj, k))
  );
}
function validText(s, limit = 256) {
  return (
    s === null ||
    (typeof s === "string" &&
      s !== "" &&
      s.trim() === s &&
      [...s].length <= limit &&
      !/[\u0000-\u001f\u007f-\u009f]/.test(s))
  );
}
function portable(s) {
  return (
    s === null ||
    (validText(s, 4096) &&
      !/[:\\]/.test(s) &&
      s.split("/").every((v) => v !== "" && v !== "." && v !== ".."))
  );
}
function stamp(s) {
  if (s === null) return true;
  if (
    typeof s !== "string" ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,9})?)?(?:Z|[+-]\d\d:\d\d)$/.test(
      s,
    )
  )
    return false;
  const day = s.slice(0, 10),
    normalized = new Date(day + "T00:00:00Z");
  return (
    !s.startsWith("0000-") &&
    Number.isFinite(normalized.getTime()) &&
    normalized.toISOString().slice(0, 10) === day &&
    Number(s.slice(11, 13)) < 24 &&
    Number.isFinite(Date.parse(s))
  );
}
function validateValue(key, value) {
  if (value === null) return true;
  if (typeof value !== "string") return false;
  if (key === "instrument_id") return validText(value);
  if (key === "unit") return ["mg", "g", "kg"].includes(value);
  if (key === "value")
    return /^-?(?:0|[1-9]\d{0,15})(?:\.\d{1,9})?$/.test(value);
  return (
    /^(?:0|[1-9]\d{0,18})$/.test(value) && BigInt(value) < 9223372036854775808n
  );
}
function validate(entry, packet, tr) {
  const form = packet.form;
  const ids = new Set(packet.setup_ids);
  const supports = new Set(packet.supports.map((s) => s.id));
  const phases = ["tare", "loaded", "zero_after"];
  const refs = ["placement_ref", "conditions_ref", "footprint_ref"];

  const bad = tr("数据包格式不正确。", "Invalid entry format.");
  const foreign = tr(
    "采集编号、登记或摆位与此页面不符。",
    "The acquisition, registration or placement does not match this page.",
  );
  if (
    !exact(entry, ["schema", "worksheet", "readings"]) ||
    entry.schema !== "simtrail.weighing-entry/1"
  )
    error(bad);
  const w = entry.worksheet;
  if (
    !exact(w, [
      "schema",
      "registration_sha256",
      "acquisition_id",
      "operator_id",
      "recorded_at",
      "recording_method",
      "format",
      "raw_ref",
      "setups",
    ])
  )
    error(bad);
  if (
    w.acquisition_id !== form.acquisition_id ||
    w.registration_sha256 !== form.registration_sha256 ||
    w.raw_ref !== form.raw_ref
  )
    error(foreign);
  if (
    w.schema !== form.schema ||
    w.format !== "json" ||
    w.recording_method !== "operator_transcription"
  )
    error(bad);
  if (!validText(w.operator_id))
    error(
      tr(
        "请核对操作员编号，或留空保存草稿。",
        "Check the operator ID or leave it blank for a draft.",
      ),
    );
  if (!stamp(w.recorded_at))
    error(
      tr(
        "请按实际开始记录填写有效的日期、时间及时区，或留空保存草稿。",
        "Use the actual start date, time and timezone, or leave it blank for a draft.",
      ),
    );
  if (!Array.isArray(w.setups) || w.setups.length !== ids.size) error(foreign);
  const seenSetups = new Set();
  for (const s of w.setups) {
    if (
      !exact(s, ["setup_id", ...refs]) ||
      !ids.has(s.setup_id) ||
      seenSetups.has(s.setup_id)
    )
      error(foreign);
    seenSetups.add(s.setup_id);
    for (const k of refs)
      if (!portable(s[k]))
        error(
          s.setup_id +
            " · " +
            k +
            " · " +
            tr(
              "请使用证据根目录内的相对路径。",
              "Use a relative path inside the evidence root.",
            ),
        );
  }
  if (
    !Array.isArray(entry.readings) ||
    entry.readings.length !== ids.size * supports.size * phases.length
  )
    error(foreign);
  const seenRows = new Set();
  for (const r of entry.readings) {
    if (
      !exact(r, [
        "acquisition_id",
        "run_id",
        "unit_id",
        "setup_id",
        "phase",
        "support_id",
        ...readingFields,
      ])
    )
      error(bad);
    const id = rowKey(r.setup_id, r.phase, r.support_id);
    if (
      r.acquisition_id !== form.acquisition_id ||
      r.run_id !== packet.run_id ||
      r.unit_id !== packet.unit_id ||
      !ids.has(r.setup_id) ||
      !supports.has(r.support_id) ||
      !phases.includes(r.phase) ||
      seenRows.has(id)
    )
      error(foreign);
    seenRows.add(id);
    for (const k of readingFields)
      if (!validateValue(k, r[k]))
        error(
          [r.setup_id, r.phase, r.support_id, k].join(" · ") +
            " · " +
            tr(
              "该值的格式无效。读数用十进制文本，时刻用实测非负整数纳秒，未知请留空。",
              "Invalid format. Use decimal text for readings and observed nonnegative integer nanoseconds for time, or leave unknown fields empty.",
            ),
        );
  }
}
function parseDraft(raw, tr) {
  const data = JSON.parse(raw);
  // JSON.parse accepts duplicate keys; keep an ambiguous saved record out of the form.
  const objects = [];
  const tokens = raw.matchAll(/"(?:\\[\s\S]|[^"\\])*"|[{}\[\]]/g);
  for (const match of tokens) {
    const token = match[0];
    if (token === "{") objects.push(new Set());
    else if (token === "[") objects.push(null);
    else if (token === "}" || token === "]") objects.pop();
    else {
      let next = match.index + token.length;
      while (/^[\x20\t\n\r]$/.test(raw[next] ?? "")) next++;
      if (raw[next] !== ":") continue;
      const keys = objects.at(-1),
        key = JSON.parse(token);
      if (keys.has(key))
        error(
          tr(
            "草稿含重复 JSON 键，请核对原文件。",
            "The draft contains a duplicate JSON key. Check the original file.",
          ),
        );
      keys.add(key);
    }
  }
  return data;
}
