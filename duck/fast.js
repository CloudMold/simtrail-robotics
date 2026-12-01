import { drawDuck } from "./draw.js";

const words = {
  zh: {
    detective: "盲诊室",
    delayLab: "延迟实验",
    navigation: "导航实验室",
    title: "机器鸭起跑挑战",
    deck: "两只鸭收到同一条前进指令。谁先跑出 10 厘米，谁能在终场走得更远？",
    download: "下载实验数据 ↓",
    command: "速度指令",
    race: "前进距离",
    score: "这一档的成绩",
    controller: "控制器",
    response: "首达 10 cm",
    meter: "首达 1 m",
    windowSpeed: "全窗实效速度",
    ending: "终止状态",
    methods: "方法与复现",
    source: "项目与复现命令 ↗",
    old: "打开原版延迟实验 →",
    baseline: "原控制器",
    candidate: "增强控制器",
    pos: "向前位移",
    tilt: "机身倾角",
    height: "机身高度",
    pose: "按测得姿态重建",
    loading: "正在加载实验…",
    error: "速度实验数据未能加载。请刷新页面或下载 JSON。",
    wait: "未起跑",
    moving: "回放中",
    stopped: "跌倒",
    finished: "完成观察",
    missing: "未达到",
    play: "播放",
    pause: "暂停",
    simTime: "仿真时间",
    replaySpeed: "回放速度",
    conditions: (lag, secs) =>
      "IMU 反馈延迟 " + lag + " ms · 同场 " + secs + " 秒",
    range: (lo, hi) =>
      "共用刻度 " + lo.toFixed(1) + " 至 " + hi.toFixed(1) + " m",
    holdoutTitle: "未参与调参的速度与延迟",
    lag: "IMU 延迟",
    holdoutStats: (a, b, n) =>
      "完成全程：原控制器 " +
      a +
      "/" +
      n +
      "，增强控制器 " +
      b +
      "/" +
      n +
      "。各格为全窗实效速度和终止状态。",
    stepTitle: "途中加速要等多久？",
    switch: "速度指令切换",
    switchAt: "换档时刻",
    development: "开发",
    holdout: "留出",
    stepTask:
      "从加速指令发出计时，与同控制器的恒速对照比较。速度增量连续五次达到 0.02 m/s 时，报告其中首次响应时间。测量窗口为 0.20 s。每格同时标出加速试验的终止状态。",
    method: (d) =>
      "两组使用相同的公开步态权重与相同的指令。IMU 反馈统一延迟 " +
      d.delay_ms +
      " ms，增强控制器用关节和触地状态估计惯性信号，从静止起步的前 0.60 s 将内部速度输入提高 30%；途中加速时直接跟随目标指令。物理仿真记录躯干的实际前进位移。画面根据每组测得的姿态重建。虚线对应 0.10 m 和 1 m。",
    note: (d) =>
      "首达时间从指令起点计。全窗实效速度用最终向前位移除以 " +
      d.duration_s +
      " 秒，提前跌倒也按同一时长计分。",
  },
  en: {
    detective: "Fault lab",
    delayLab: "Delay experiment",
    navigation: "Navigation lab",
    title: "Duck sprint challenge",
    deck: "Both ducks get the same command. Who covers the first 10 cm sooner, and who gets farther by the finish?",
    download: "Download trial data ↓",
    command: "Forward command",
    race: "Forward displacement",
    score: "Results at this command",
    controller: "Controller",
    response: "First 10 cm",
    meter: "First metre",
    windowSpeed: "Full-window speed",
    ending: "Outcome",
    methods: "Method and reproduction",
    source: "Project and reproduction ↗",
    old: "Open the delay experiment →",
    baseline: "Baseline",
    candidate: "Enhanced",
    pos: "Forward travel",
    tilt: "Body tilt",
    height: "Body height",
    pose: "Measured pose · schematic",
    loading: "Loading the sprint experiment…",
    error: "Could not load sprint data. Refresh or download the JSON.",
    wait: "Start",
    moving: "Replaying",
    stopped: "Fell",
    finished: "Completed",
    missing: "Not reached",
    play: "Play",
    pause: "Pause",
    simTime: "Simulation time",
    replaySpeed: "Replay speed",
    conditions: (lag, secs) =>
      "IMU delay " + lag + " ms · " + secs + " s trial",
    range: (lo, hi) =>
      "Shared scale " + lo.toFixed(1) + " to " + hi.toFixed(1) + " m",
    holdoutTitle: "Held-out speeds and delays",
    lag: "IMU delay",
    holdoutStats: (a, b, n) =>
      "Completed trials: baseline " +
      a +
      "/" +
      n +
      ", enhanced " +
      b +
      "/" +
      n +
      ". Cells show full-window speed and terminal state.",
    stepTitle: "Response to an acceleration command",
    switch: "Command change",
    switchAt: "Switch time",
    development: "Development",
    holdout: "Holdout",
    stepTask:
      "Time from the command to the first of five consecutive samples at least 0.02 m/s faster than the same controller at constant speed. The measurement window is 0.20 s. Each cell also reports how the accelerating run ended.",
    method: (d) =>
      "Each run uses the same public policy weights and requested speed. Both receive IMU observations " +
      d.delay_ms +
      " ms late. The enhanced controller estimates inertial signals from joint and contact state and applies a 30% internal command boost only for the first 0.60 s of a standing start. Subsequent speed changes use the requested command directly. The replay uses measured body poses. Dashed lines mark 0.10 m and 1 m.",
    note: (d) =>
      "Gate times start at the command. Full-window speed divides final forward travel by " +
      d.duration_s +
      " s, even when a fall ends a run early.",
  },
};
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
let language = params.get("lang") === "en" ? "en" : "zh";
const tr = (key) => words[language][key];
const sides = ["baseline", "candidate"];
const cards = [],
  lanes = [];
let record,
  runs = [],
  clock = 0,
  playing = false,
  last,
  animation,
  scale;
const set = (node, selector, value) => {
  node.querySelector(selector).textContent = value;
};
const seconds = (s) =>
  Number.isFinite(s) ? s.toFixed(2) + " s" : tr("missing");
const fmt = (v, unit) => v.toFixed(2) + " " + unit;
function valid(data) {
  const finite = Number.isFinite;
  const point = (arr, length) =>
    Array.isArray(arr) && arr.length === length && arr.every(finite);
  const keys = [
    "trunk",
    "head",
    ...["left", "right"].flatMap((side) =>
      ["hip", "knee", "ankle", "foot"].map((part) => side + "_" + part),
    ),
  ];
  if (
    !finite(data.duration_s) ||
    data.duration_s <= 0 ||
    !finite(data.delay_ms) ||
    !Array.isArray(data.trials) ||
    data.trials.length < 2
  )
    return false;
  for (const run of data.trials) {
    if (
      !sides.includes(run.controller) ||
      !finite(run.speed_mps) ||
      !finite(run.forward_m) ||
      !finite(run.end_s) ||
      run.end_s > data.duration_s ||
      !["fell", "finished"].includes(run.outcome) ||
      !(run.first_gate_s === null || finite(run.first_gate_s)) ||
      !(run.first_meter_s === null || finite(run.first_meter_s)) ||
      !Array.isArray(run.frames) ||
      !run.frames.length ||
      !run.frames.every(
        (f, i) =>
          finite(f.t) &&
          (!i || f.t > run.frames[i - 1].t) &&
          finite(f.tilt_deg) &&
          point(f.trunk_quat, 4) &&
          point(f.head_quat, 4) &&
          keys.every((k) => point(f.points?.[k], 3)),
      )
    )
      return false;
  }
  return [...new Set(data.trials.map((r) => r.speed_mps))].every((v) =>
    sides.every(
      (side) =>
        data.trials.filter((r) => r.speed_mps === v && r.controller === side)
          .length === 1,
    ),
  );
}
function build() {
  for (const [i, side] of sides.entries()) {
    const card = $("trial-card").content.firstElementChild.cloneNode(true);
    set(card, ".letter", i ? "B" : "A");
    cards.push(card);
    $("pair").append(card);
    const lane = document.createElement("div");
    lane.className = "lane";
    lane.style.setProperty("--tint", i ? "#9d4f27" : "#29715d");
    const name = document.createElement("span");
    const track = document.createElement("div");
    track.className = "lane-track";
    for (const cls of [
      "lane-line",
      "lane-gate gate-start",
      "lane-gate gate-metre",
      "lane-dot",
    ]) {
      const child = document.createElement("span");
      child.className = cls;
      track.append(child);
    }
    const meter = document.createElement("span");
    meter.className = "lane-meter";
    lane.append(name, track, meter);
    lanes.push(lane);
    $("lanes").append(lane);
  }
}
function copy() {
  document.documentElement.lang = language === "en" ? "en" : "zh-CN";
  document.title = tr("title") + " · SimTrail";
  for (const el of document.querySelectorAll("[data-i]"))
    el.textContent = tr(el.dataset.i);
  $("lang").textContent = language === "zh" ? "English" : "中文";
  $("load").textContent = $("load").dataset.error ? tr("error") : tr("loading");
  $("timeline").setAttribute("aria-label", tr("simTime"));
  $("speed").setAttribute("aria-label", tr("replaySpeed"));
  if (!record) return;
  $("conditions").textContent = tr("conditions")(
    record.delay_ms,
    record.duration_s,
  );
  $("protocol").textContent = tr("method")(record);
  $("metric-note").textContent = tr("note")(record);
  for (const [i, side] of sides.entries()) {
    const card = cards[i];
    set(card, ".side-name", tr(side));
    set(card, ".distance-label", tr("pos"));
    set(card, ".tilt-label", tr("tilt"));
    set(card, ".height-label", tr("height"));
    set(card, ".schematic", tr("pose"));
    card
      .querySelector("canvas")
      .setAttribute("aria-label", tr(side) + " · " + tr("pose"));
    lanes[i].firstChild.textContent = tr(side);
  }
  const stepped = record.step_response;
  if (Array.isArray(stepped)) {
    const byStep = new Map();
    for (const result of stepped) {
      const key = [
        result.split,
        result.step_at_s,
        result.from_mps,
        result.to_mps,
      ].join("/");
      if (!byStep.has(key)) byStep.set(key, {});
      byStep.get(key)[result.controller] = result;
    }
    const pairs = [...byStep.values()].filter(
      (pair) => pair.baseline && pair.candidate,
    );
    $("step-panel").hidden = !pairs.length;
    $("step-task").textContent = tr("stepTask");
    $("step-metrics").replaceChildren(
      ...pairs.map((pair) => {
        const row = document.createElement("tr");
        const b = pair.baseline;
        for (const val of [
          tr(b.split) +
            " · " +
            b.from_mps.toFixed(2) +
            " → " +
            b.to_mps.toFixed(2) +
            " m/s",
          seconds(b.step_at_s),
          ...sides.map(
            (side) =>
              seconds(pair[side].response_s) + " · " + outcome(pair[side]),
          ),
        ]) {
          const cell = document.createElement("td");
          cell.textContent = val;
          row.append(cell);
        }
        return row;
      }),
    );
  }
  if (Array.isArray(record.holdout) && record.holdout.length) {
    const byCase = new Map();
    for (const trial of record.holdout) {
      const key = [trial.speed_mps, trial.delay_ms].join("/");
      if (!byCase.has(key)) byCase.set(key, {});
      byCase.get(key)[trial.controller] = trial;
    }
    const pairs = [...byCase.values()].filter((p) => p.baseline && p.candidate);
    $("holdout").hidden = pairs.length === 0;
    $("holdout-stats").textContent = tr("holdoutStats")(
      ...sides.map(
        (s) => pairs.filter((p) => p[s].outcome === "finished").length,
      ),
      pairs.length,
    );
    $("holdout-rows").replaceChildren(
      ...pairs.map((pair) => {
        const row = document.createElement("tr");
        for (const val of [
          fmt(pair.baseline.speed_mps, "m/s"),
          pair.baseline.delay_ms + " ms",
          ...sides.map(
            (s) =>
              (pair[s].forward_m / record.duration_s).toFixed(3) +
              " m/s · " +
              outcome(pair[s]),
          ),
        ]) {
          const cell = document.createElement("td");
          cell.textContent = val;
          row.append(cell);
        }
        return row;
      }),
    );
  }
  renderResults();
  draw();
}
function outcome(run) {
  return run.outcome === "fell"
    ? tr("stopped") + " · " + seconds(run.end_s)
    : tr("finished");
}
function renderResults() {
  $("summary").replaceChildren(
    ...runs.map((run) => {
      const row = document.createElement("tr");
      const fields = [
        tr(run.controller),
        seconds(run.first_gate_s),
        seconds(run.first_meter_s),
        (run.forward_m / record.duration_s).toFixed(3) + " m/s",
        outcome(run),
      ];
      for (const [i, value] of fields.entries()) {
        const cell = document.createElement(i ? "td" : "th");
        cell.textContent = value;
        if (!i) cell.scope = "row";
        if (value === tr("missing")) cell.className = "missing";
        if (i === 4 && run.outcome === "fell") cell.className = "fell";
        row.append(cell);
      }
      return row;
    }),
  );
  $("axis-label").textContent = tr("range")(scale[0], scale[1]);
}
function percent(value) {
  return (100 * (value - scale[0])) / (scale[1] - scale[0]);
}
function sample(run, t) {
  let lo = 0,
    hi = run.frames.length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (run.frames[mid].t <= t) lo = mid;
    else hi = mid - 1;
  }
  return run.frames[lo];
}
function draw() {
  if (!runs.length) return;
  $("timeline").value = clock;
  $("time").textContent = seconds(clock);
  $("duration").textContent = seconds(record.duration_s);
  $("play").textContent = playing ? "Ⅱ" : "▶";
  $("play").setAttribute("aria-label", tr(playing ? "pause" : "play"));
  const zero = percent(0);
  runs.forEach((r, i) => {
    const f = sample(r, clock),
      init = r.frames[0];
    const dx = f.points.trunk[0] - init.points.trunk[0];
    drawDuck(cards[i].querySelector(".duck"), f, init);
    set(cards[i], ".distance", fmt(dx, "m"));
    set(cards[i], ".tilt", f.tilt_deg.toFixed(1) + "°");
    set(cards[i], ".height", fmt(f.points.trunk[2], "m"));
    set(
      cards[i],
      ".outcome",
      clock >= r.end_s ? outcome(r) : tr(clock === 0 ? "wait" : "moving"),
    );
    const lane = lanes[i],
      pct = percent(dx);
    lane.querySelector(".lane-dot").style.left = pct + "%";
    const line = lane.querySelector(".lane-line");
    line.style.left = Math.min(zero, pct) + "%";
    line.style.width = Math.abs(pct - zero) + "%";
    lane.querySelector(".gate-start").style.left =
      percent(record.distance_gate_m) + "%";
    lane.querySelector(".gate-metre").style.left = percent(1) + "%";
    lane.querySelector(".lane-meter").textContent = fmt(dx, "m");
  });
}
function halt() {
  playing = false;
  last = null;
  cancelAnimationFrame(animation);
}
function tick(now) {
  if (!playing) return;
  if (last != null)
    clock = Math.min(
      record.duration_s,
      clock + Math.min(0.25, (now - last) / 1000) * Number($("speed").value),
    );
  last = now;
  if (clock >= record.duration_s) halt();
  draw();
  if (playing) animation = requestAnimationFrame(tick);
}
function play() {
  if (clock >= record.duration_s) clock = 0;
  playing = true;
  last = null;
  draw();
  animation = requestAnimationFrame(tick);
}
function select(speed) {
  halt();
  clock = 0;
  runs = sides.map((side) =>
    record.trials.find((r) => r.speed_mps === speed && r.controller === side),
  );
  const xs = runs.flatMap((r) =>
    r.frames.map((f) => f.points.trunk[0] - r.frames[0].points.trunk[0]),
  );
  scale = [
    Math.floor(Math.min(0, ...xs) * 10) / 10,
    Math.ceil(Math.max(1.01, ...xs) * 10) / 10,
  ];
  $("timeline").max = record.duration_s;
  copy();
}
$("velocity").onchange = () => select(Number($("velocity").value));
$("timeline").oninput = () => {
  halt();
  clock = Number($("timeline").value);
  draw();
};
$("play").onclick = () => {
  if (playing) {
    halt();
    draw();
  } else play();
};
$("lang").onclick = () => {
  language = language === "zh" ? "en" : "zh";
  copy();
};
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    halt();
    draw();
  }
});
async function load() {
  copy();
  try {
    const response = await fetch("./fast.json");
    if (!response.ok) throw Error("HTTP " + response.status);
    const data = await response.json();
    if (!valid(data)) throw Error("Invalid speed trial");
    record = data;
    build();
    const speeds = [...new Set(data.trials.map((r) => r.speed_mps))].sort(
      (a, b) => a - b,
    );
    for (const s of speeds) {
      const o = document.createElement("option");
      o.value = s;
      o.textContent = s.toFixed(2) + " m/s";
      $("velocity").append(o);
    }
    const speed = speeds.includes(data.default_speed_mps)
      ? data.default_speed_mps
      : speeds[0];
    $("velocity").value = speed;
    $("load").hidden = true;
    $("experiment").hidden = false;
    select(speed);
    if (
      !document.hidden &&
      !matchMedia("(prefers-reduced-motion: reduce)").matches
    )
      play();
    new ResizeObserver(draw).observe($("pair"));
  } catch (error) {
    console.error(error);
    $("load").dataset.error = "true";
    $("load").hidden = false;
    $("load").textContent = tr("error");
    $("experiment").hidden = true;
  }
}
load();
