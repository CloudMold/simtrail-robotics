import { drawDuck, drawSpark } from "./draw.js";

const copy = {
  zh: {
    fast: "起跑挑战",
    gate: "回归报告",
    title: "机器鸭平衡挑战",
    deck: "同一只双足鸭，同一套步态策略。只把惯性传感器的读数延后，它还能走稳吗？",
    download: "下载实验数据 ↓",
    command: "目标前进速度",
    knob: "IMU 读数延迟",
    schematic: "按仿真遥测重建的示意图",
    tilt: "机身倾角",
    dist: "水平位移",
    height: "机身高度",
    spark: "倾角随时间的变化",
    question: "猜猜哪一组先失稳？",
    guessHint: "选好延迟，做个预测，再看同一时刻的两组姿态。",
    neither: "同时或均未跌倒",
    skip: "直接揭晓 ↗",
    reset: "重新预测",
    correct: "猜对了。",
    wrong: "再看一眼实测结果。",
    both: "两组在观察时段内均未触发跌倒条件。",
    same: "两组同时触发跌倒条件。",
    first: "组先触发跌倒条件。",
    fell: "触发跌倒",
    finished: "全程未倒",
    until: "首次跌倒",
    nofall: "全程未倒",
    jump: "定位首次跌倒",
    fullGrid: "查看全部速度与延迟组合",
    tableCaption: "单元格显示首次跌倒时刻。通过表示完成本次观察。",
    complete: "通过",
    axis: "速度 / 延迟",
    trace: "倾角轨迹 · 虚线",
    methods: "实验方法与复现",
    code: "复现实验 ↗",
    modelSrc: "公开机体 ↗",
    policySrc: "步态权重 ↗",
    play: "播放",
    pause: "暂停",
    time: "仿真时间",
    speed: "回放速度",
    err: "实验数据无法加载。请刷新页面或直接查看 JSON。",
    loading: "正在加载实验…",
    method: (d) =>
      "MuJoCo 在相同试验设置下运行公开的 Open Duck Mini V2 步态模型。每组最多 " +
      d.duration_s +
      " 个仿真秒，只改变陀螺仪和加速度计读数的延迟。选择不同速度后会切换到对应的独立试验。",
    rule: (f) =>
      "每 20 ms 检查机身姿态。首次发现相对竖直方向的倾角达到 " +
      f.tilt_deg +
      "° 或高度低于 " +
      f.height_m +
      " m 即停止该组试验。",
    pic: "机器鸭测量姿态",
    invalid: "数据结构无效",
  },
  en: {
    fast: "Sprint challenge",
    gate: "Regression report",
    title: "Will the duck fall?",
    deck: "One biped, one walking policy. Delay its inertial sensor readings and see how long it stays upright.",
    download: "Download trial data ↓",
    command: "Commanded forward speed",
    knob: "IMU observation delay",
    schematic: "Schematic from simulation telemetry",
    tilt: "Body tilt",
    dist: "Displacement",
    height: "Body height",
    spark: "Body tilt over time",
    question: "Which run loses balance first?",
    guessHint:
      "Choose two delays, make a prediction, then compare the same moment.",
    neither: "Tie or neither",
    skip: "Reveal outcome ↗",
    reset: "Guess again",
    correct: "Correct. ",
    wrong: "Check the recorded outcome. ",
    both: "Neither run crossed a fall threshold during the observation window.",
    same: "Both runs crossed a fall threshold at the same time.",
    first: " crosses a fall threshold first.",
    fell: "Fall recorded",
    finished: "No fall in trial",
    until: "First fall",
    nofall: "No fall recorded",
    jump: "Jump to first fall",
    fullGrid: "Inspect all speed and delay combinations",
    tableCaption:
      "Cells show the first fall time. Pass means the observation window was completed.",
    complete: "Pass",
    axis: "Speed / delay",
    trace: "Tilt trace · dashed",
    methods: "Method and reproduction",
    code: "Reproduce this trial ↗",
    modelSrc: "Public body model ↗",
    policySrc: "Policy weights ↗",
    play: "Play",
    pause: "Pause",
    time: "Simulation time",
    speed: "Playback speed",
    err: "Could not load the trial. Refresh the page or inspect its JSON.",
    loading: "Loading the experiment…",
    method: (d) =>
      "The public Open Duck Mini V2 walking policy runs in MuJoCo for up to " +
      d.duration_s +
      " simulated seconds per trial. The pair uses the same commanded speed and settings while the gyroscope and accelerometer observations are delayed. A speed change selects a separate experiment.",
    rule: (f) =>
      "The simulation checks every 20 ms and stops when tilt from vertical reaches " +
      f.tilt_deg +
      "° or body height drops below " +
      f.height_m +
      " m.",
    pic: "Measured duck pose",
    invalid: "Invalid experiment data",
  },
};
const el = (id) => document.getElementById(id);
const query = new URLSearchParams(location.search);
let lang = query.get("lang") === "en" ? "en" : "zh";
const tr = (key) => copy[lang][key];
let data = null,
  available = [],
  runs = [],
  cards = [],
  clock = 0,
  playing = false,
  previous = null,
  animation = 0,
  revealed = false,
  prediction = null;
function setText(root, selector, value) {
  root.querySelector(selector).textContent = value;
}
function option(value, text) {
  const o = document.createElement("option");
  o.value = value;
  o.textContent = text;
  return o;
}
function validate(d) {
  const validPoint = (v, n) =>
    Array.isArray(v) && v.length === n && v.every(Number.isFinite);
  if (
    !Array.isArray(d?.trials) ||
    d.trials.length < 2 ||
    !Number.isFinite(d.duration_s) ||
    !Number.isFinite(d.fall?.tilt_deg) ||
    !Number.isFinite(d.fall?.height_m)
  )
    throw Error("invalid experiment dimensions");
  const keys = [
    "trunk",
    "head",
    ...["left", "right"].flatMap((side) =>
      ["hip", "knee", "ankle", "foot"].map((part) => side + "_" + part),
    ),
  ];
  for (const r of d.trials) {
    if (
      ![r.end_s, r.speed_mps, r.delay_ms].every(Number.isFinite) ||
      !["finished", "fell"].includes(r.outcome) ||
      !Array.isArray(r.frames) ||
      !r.frames.length
    )
      throw Error("invalid experiment run");
    if (
      (r.outcome === "fell" && !Number.isFinite(r.fall_s)) ||
      (r.outcome === "finished" && r.fall_s !== null)
    )
      throw Error("invalid terminal state");
    if (
      !r.frames.every(
        (f, i) =>
          Number.isFinite(f.t) &&
          Number.isFinite(f.tilt_deg) &&
          (!i || f.t > r.frames[i - 1].t) &&
          validPoint(f.trunk_quat, 4) &&
          validPoint(f.head_quat, 4) &&
          keys.every((k) => validPoint(f.points?.[k], 3)),
      )
    )
      throw Error("invalid measured frame");
  }
}
function setLanguage(to) {
  lang = to;
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  document.title = tr("title") + " · SimTrail";
  for (const node of document.querySelectorAll("[data-i]"))
    node.textContent = tr(node.dataset.i);
  el("lang").textContent = lang === "zh" ? "English" : "中文";
  el("timeline").setAttribute("aria-label", tr("time"));
  el("speed").setAttribute("aria-label", tr("speed"));
  if (data) {
    cards.forEach((card, i) => {
      setText(card, ".knob", tr("knob"));
      setText(card, ".schematic", tr("schematic"));
      setText(card, ".tilt-label", tr("tilt"));
      setText(card, ".dist-label", tr("dist"));
      setText(card, ".height-label", tr("height"));
      card.querySelector(".condition").ariaLabel =
        String.fromCharCode(65 + i) + " · " + tr("knob");
      card.querySelector(".duck").ariaLabel = tr("pic");
      card.querySelector(".spark").ariaLabel = tr("spark");
    });
    cards.forEach((card) =>
      setText(
        card,
        ".sparkcaption",
        tr("trace") + " " + data.fall.tilt_deg + "°",
      ),
    );
    renderTable();
    el("method").textContent = tr("method")(data);
    el("rule").textContent = tr("rule")(data.fall);
    renderAnswer();
    draw();
  } else {
    el("load").textContent = el("load").dataset.failed
      ? tr("err")
      : tr("loading");
  }
}
function renderTable() {
  const speeds = [...new Set(data.trials.map((r) => r.speed_mps))].sort(
    (a, b) => a - b,
  );
  const delays = [...new Set(data.trials.map((r) => r.delay_ms))].sort(
    (a, b) => a - b,
  );
  const row = document.createElement("tr");
  function cell(parent, tag, value, scope) {
    const el = document.createElement(tag);
    el.textContent = value;
    if (scope) el.scope = scope;
    parent.append(el);
    return el;
  }
  cell(row, "th", tr("axis"), "col");
  for (const delay of delays) cell(row, "th", delay + " ms", "col");
  el("tableHead").replaceChildren(row);
  el("tableBody").replaceChildren();
  for (const speed of speeds) {
    const r = document.createElement("tr");
    cell(r, "th", speed.toFixed(2) + " m/s", "row");
    for (const delay of delays) {
      const trial = data.trials.find(
        (x) => x.delay_ms === delay && x.speed_mps === speed,
      );
      const item = cell(
        r,
        "td",
        !trial
          ? "—"
          : trial.fall_s === null
            ? tr("complete")
            : trial.fall_s.toFixed(2) + " s",
      );
      if (trial?.outcome === "fell") item.className = "is-fall";
    }
    el("tableBody").append(r);
  }
  el("tableCaption").textContent = tr("tableCaption");
}
function sample(run, t) {
  const frames = run.frames;
  let lo = 0,
    hi = frames.length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (frames[mid].t <= t + 0.000001) lo = mid;
    else hi = mid - 1;
  }
  return frames[lo];
}
function draw() {
  if (!runs.length) return;
  const end = Math.max(...runs.map((r) => r.end_s));
  el("timeline").max = end;
  el("timeline").value = clock;
  el("time").value = clock.toFixed(2) + " s";
  el("duration").textContent = "/ " + end.toFixed(1) + " s";
  el("play").setAttribute("aria-label", tr(playing ? "pause" : "play"));
  el("play").textContent = playing ? "Ⅱ" : "▶";
  runs.forEach((r, i) => {
    const frame = sample(r, clock),
      initial = r.frames[0],
      card = cards[i];
    const p = frame.points.trunk,
      o = initial.points.trunk;
    drawDuck(card.querySelector(".duck"), frame, initial);
    drawSpark(
      card.querySelector(".spark"),
      r,
      clock,
      end,
      data.fall.tilt_deg,
      revealed,
      Math.max(data.fall.tilt_deg, ...runs.map((trial) => trial.max_tilt_deg)),
    );
    setText(card, ".tilt", frame.tilt_deg.toFixed(1) + "°");
    setText(card, ".height", p[2].toFixed(2) + " m");
    setText(
      card,
      ".distance",
      Math.hypot(p[0] - o[0], p[1] - o[1]).toFixed(2) + " m",
    );
    setText(
      card,
      ".outcome",
      revealed || clock >= r.end_s
        ? tr(r.outcome === "fell" ? "fell" : "finished")
        : "",
    );
  });
}
function halt() {
  playing = false;
  previous = null;
  cancelAnimationFrame(animation);
}
function tick(now) {
  if (!playing) return;
  if (previous !== null)
    clock +=
      Math.min(0.18, (now - previous) / 1000) * Number(el("speed").value);
  previous = now;
  const end = Math.max(...runs.map((r) => r.end_s));
  if (clock >= end) {
    clock = end;
    halt();
  }
  draw();
  if (playing) animation = requestAnimationFrame(tick);
}
function start() {
  if (clock >= Number(el("timeline").max)) clock = 0;
  playing = true;
  previous = null;
  animation = requestAnimationFrame(tick);
  draw();
}
function firstFall() {
  const [a, b] = runs.map((r) => r.fall_s ?? Infinity);
  return a === b ? "tie" : a < b ? "0" : "1";
}
function renderAnswer() {
  el("choices").hidden = revealed;
  el("answer").hidden = !revealed;
  el("guessHint").hidden = revealed;
  if (!revealed) return;
  const expected = firstFall();
  const prefix =
    prediction === null
      ? ""
      : tr(prediction === expected ? "correct" : "wrong");
  let msg =
    expected === "tie"
      ? runs[0].fall_s === null
        ? tr("both")
        : tr("same")
      : String.fromCharCode(65 + Number(expected)) + tr("first");
  const summary = runs
    .map(
      (r, i) =>
        String.fromCharCode(i + 65) +
        " · " +
        r.delay_ms +
        " ms · " +
        (r.fall_s === null
          ? tr("nofall")
          : tr("until") + " " + r.fall_s.toFixed(2) + " s"),
    )
    .join("  /  ");
  el("answer").replaceChildren(
    document.createTextNode(prefix + msg + "  " + summary + " "),
  );
  const earliest = Math.min(...runs.map((r) => r.fall_s ?? Infinity));
  if (Number.isFinite(earliest)) {
    const jump = document.createElement("button");
    jump.type = "button";
    jump.textContent = tr("jump");
    jump.onclick = () => {
      halt();
      clock = earliest;
      draw();
    };
    el("answer").append(jump);
  }
  const retry = document.createElement("button");
  retry.type = "button";
  retry.className = "retry";
  retry.textContent = tr("reset");
  retry.onclick = () => {
    resetComparison();
    draw();
  };
  el("answer").append(retry);
}
function resetComparison() {
  halt();
  clock = 0;
  revealed = false;
  prediction = null;
  renderAnswer();
}
function refresh(speed) {
  available = data.trials
    .filter((r) => r.speed_mps === speed)
    .sort((a, b) => a.delay_ms - b.delay_ms);
  if (available.length < 2) throw Error("A/B requires at least two delays");
  runs = [available[0], available.at(-1)];
  cards.forEach((card, i) => {
    const select = card.querySelector(".condition");
    select.replaceChildren(
      ...available.map((r) => option(r.delay_ms, r.delay_ms + " ms")),
    );
    select.value = runs[i].delay_ms;
    select.onchange = () => {
      const j = 1 - i,
        prior = runs[i];
      runs[i] = available.find((r) => r.delay_ms === Number(select.value));
      if (runs[j] === runs[i]) {
        runs[j] = prior;
        cards[j].querySelector(".condition").value = prior.delay_ms;
      }
      resetComparison();
      draw();
    };
  });
  resetComparison();
  setLanguage(lang);
}
async function init() {
  setLanguage(lang);
  try {
    const response = await fetch("./trial.json");
    if (!response.ok) throw Error("HTTP " + response.status);
    const trial = await response.json();
    validate(trial);
    data = trial;
    for (const [link, key] of [
      ["source", "open_duck_mini_v2_backlash.xml"],
      ["policy", "BEST_WALK_ONNX_2.onnx"],
    ]) {
      const original = data.source?.[key]?.url;
      if (
        typeof original === "string" &&
        original.startsWith("https://raw.githubusercontent.com/")
      ) {
        const [org, repo, rev, ...path] = new URL(original).pathname
          .slice(1)
          .split("/");
        el(link).href =
          "https://github.com/" + [org, repo, "blob", rev, ...path].join("/");
      }
    }
    cards = ["A", "B"].map((mark) => {
      const card = el("trial-card").content.firstElementChild.cloneNode(true);
      setText(card, ".letter", mark);
      el("pair").append(card);
      return card;
    });
    const speeds = [...new Set(data.trials.map((r) => r.speed_mps))].sort(
      (a, b) => a - b,
    );
    el("velocity").replaceChildren(
      ...speeds.map((n) => option(n, n.toFixed(2) + " m/s")),
    );
    el("velocity").value = speeds.includes(data.default_speed_mps)
      ? data.default_speed_mps
      : speeds[0];
    el("velocity").onchange = () => refresh(Number(el("velocity").value));
    el("load").hidden = true;
    el("experiment").hidden = false;
    refresh(Number(el("velocity").value));
    new ResizeObserver(draw).observe(el("pair"));
  } catch (err) {
    console.error(err);
    el("load").dataset.failed = "true";
    el("load").hidden = false;
    el("load").textContent = tr("err");
    el("experiment").hidden = true;
  }
}
el("lang").onclick = () => setLanguage(lang === "zh" ? "en" : "zh");
el("play").onclick = () => {
  if (playing) {
    halt();
    draw();
  } else start();
};
el("timeline").oninput = () => {
  halt();
  clock = Number(el("timeline").value);
  draw();
};
for (const btn of el("choices").querySelectorAll("button"))
  btn.onclick = () => {
    revealed = true;
    prediction = btn.dataset.guess ?? null;
    renderAnswer();
    draw();
  };
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    halt();
    draw();
  }
});
init();
