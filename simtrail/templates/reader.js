"use strict";
const packet = JSON.parse(document.getElementById("packet").textContent);
const $ = (id) => document.getElementById(id);
const events = ["stimulus", "response"];
const work = packet.cases.map(() => ({
  frame: 0,
  viewed: new Set(),
  marks: {},
  confirmed: false,
}));
const labels = {
  zh: {
    title: "独立判读工作单",
    intro:
      "按画面记录刺激和响应首次出现在哪一帧。完成后导出个人结果，交给本轮组织者。",
    stimulus: "刺激",
    response: "响应",
    annotations: "标记首次出现的画面",
    markFrame: "标记当前帧",
    unknown: "无法判读",
    previousFrame: "上一帧",
    nextFrame: "下一帧",
    play: "逐帧播放（8 帧/秒）",
    pause: "暂停",
    previousCase: "上一组",
    nextCase: "确认并查看下一组",
    confirm: "确认这组",
    confirmed: "已确认",
    handoff: "交付本轮判读",
    download: "导出个人结果 JSON",
    reader: "读者",
    round: "轮次",
    case: "盲码",
    group: "组",
    frame: "帧",
    seen: "已查看",
    unset: "未标记",
    completed: "已确认",
    hint: "看完全部帧并分别标记两项。画面不足以判断时，请选择「无法判读」。",
    zero: "首帧之前缺少对照画面。此标记会保留，供汇总时判为证据不足。",
    reversed: "响应标记早于刺激标记，请复核所选画面。",
    saved: "已生成本轮 JSON。请把下载的文件交给组织者。",
    seek: "选择画面帧",
    image: "当前观察帧。可用左右方向键逐帧查看。",
    definitions: "事件定义",
    done: "本轮各组均已确认，可以导出。",
  },
  en: {
    title: "Independent frame review",
    intro:
      "Identify the first visible stimulus and response in each sequence. Export your own results and return them to the organizer.",
    stimulus: "Stimulus",
    response: "Response",
    annotations: "Mark the first visible frame",
    markFrame: "Mark current frame",
    unknown: "Cannot determine",
    previousFrame: "Previous frame",
    nextFrame: "Next frame",
    play: "Play at 8 frames/s",
    pause: "Pause",
    previousCase: "Previous case",
    nextCase: "Confirm and continue",
    confirm: "Confirm this case",
    confirmed: "Confirmed",
    handoff: "Return this round",
    download: "Export personal results (JSON)",
    reader: "Reader",
    round: "Round",
    case: "Blind code",
    group: "Case",
    frame: "Frame",
    seen: "Viewed",
    unset: "Unmarked",
    completed: "Confirmed",
    hint: "View every frame and mark both events. Choose “Cannot determine” when the frames do not establish an onset.",
    zero: "Frame zero has no preceding frame. This mark is retained as insufficient evidence in the analysis.",
    reversed:
      "The response mark precedes the stimulus. Review your frame selection.",
    saved:
      "The JSON file is ready. Return the downloaded file to the organizer.",
    seek: "Select a frame",
    image:
      "Current review frame. Use the left and right arrow keys to step through frames.",
    definitions: "Event definitions",
    done: "All cases are confirmed. You can export this round.",
  },
};
let lang = "zh";
let position = 0;
let timer = null;
let dirty = false;
let exportedId = null;
const t = (key) => labels[lang][key];
const current = () => work[position];
const sequence = () => packet.cases[position];
const frameLabel = (n) => t("frame") + " " + n;
const canvas = $("image");
const ctx = canvas.getContext("2d", { alpha: false });
let imageBuffer;

function stop() {
  if (timer !== null) clearTimeout(timer);
  timer = null;
  $("play").textContent = t("play");
}
function drawFrame() {
  const cs = sequence(),
    model = current(),
    frame = cs.frames[model.frame];
  if (
    !imageBuffer ||
    canvas.width !== cs.width ||
    canvas.height !== cs.height
  ) {
    canvas.width = cs.width;
    canvas.height = cs.height;
    imageBuffer = ctx.createImageData(cs.width, cs.height);
  }
  const bytes = atob(frame.gray8_b64);
  for (let i = 0, j = 0; i < bytes.length; i++, j += 4) {
    const gray = bytes.charCodeAt(i);
    imageBuffer.data[j] = gray;
    imageBuffer.data[j + 1] = gray;
    imageBuffer.data[j + 2] = gray;
    imageBuffer.data[j + 3] = 255;
  }
  ctx.putImageData(imageBuffer, 0, 0);
  if (!document.hidden) model.viewed.add(model.frame);
  $("seek").max = cs.frames.length - 1;
  $("seek").value = model.frame;
  const time = (frame.elapsed_ns / 1e6).toLocaleString(lang, {
    maximumFractionDigits: 6,
  });
  $("frame-info").textContent =
    frameLabel(model.frame) +
    " / " +
    (cs.frames.length - 1) +
    " · " +
    time +
    " ms";
  $("viewed").textContent =
    t("seen") + " " + model.viewed.size + " / " + cs.frames.length;
  $("prev-frame").disabled = model.frame === 0;
  $("next-frame").disabled = model.frame === cs.frames.length - 1;
  drawMarks();
}
function drawMarks() {
  const model = current();
  const marked = events.every((e) => Object.hasOwn(model.marks, e));
  for (const event of events) {
    const value = model.marks[event];
    $(event + "-choice").textContent =
      value === undefined
        ? t("unset")
        : value === null
          ? t("unknown")
          : frameLabel(value);
    $("mark-" + event).setAttribute(
      "aria-pressed",
      String(value === model.frame),
    );
    $("unknown-" + event).setAttribute("aria-pressed", String(value === null));
  }
  const completeView = model.viewed.size === sequence().frames.length;
  const { stimulus, response } = model.marks;
  let hint = "hint";
  if (stimulus === 0 || response === 0) hint = "zero";
  else if (
    Number.isInteger(stimulus) &&
    Number.isInteger(response) &&
    response < stimulus
  )
    hint = "reversed";
  $("annotation-hint").textContent = t(hint);
  $("confirm").disabled =
    !completeView ||
    !marked ||
    (model.confirmed && position === work.length - 1);
  $("confirm").textContent = t(
    position < work.length - 1
      ? "nextCase"
      : model.confirmed
        ? "confirmed"
        : "confirm",
  );
  const total = work.filter((m) => m.confirmed).length;
  $("overall").textContent = t("completed") + " " + total + " / " + work.length;
  $("export").disabled = total !== work.length;
}
function openCase(focus = false) {
  stop();
  $("case-title").textContent = t("case") + " " + sequence().case_token;
  $("case-progress").textContent =
    t("group") + " " + (position + 1) + " / " + work.length;
  $("back-case").disabled = position === 0;
  drawFrame();
  if (focus) $("case-title").focus();
}
function setFrame(n) {
  stop();
  current().frame = Math.max(0, Math.min(sequence().frames.length - 1, n));
  drawFrame();
}
function playback() {
  if (timer !== null) {
    stop();
    return;
  }
  if (current().frame === sequence().frames.length - 1) setFrame(0);
  const advance = () => {
    if (document.hidden || current().frame === sequence().frames.length - 1) {
      stop();
      return;
    }
    current().frame++;
    drawFrame();
    if (current().frame === sequence().frames.length - 1) stop();
    else timer = setTimeout(advance, 125);
  };
  $("play").textContent = t("pause");
  timer = setTimeout(advance, 125);
}
function mark(event, value) {
  stop();
  if (current().marks[event] === value) return;
  current().marks[event] = value;
  current().confirmed = false;
  dirty = true;
  exportedId = null;
  $("message").textContent = "";
  drawMarks();
}
function translate() {
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  document.title = t("title") + " · SimTrail";
  document.querySelectorAll("[data-i]").forEach((n) => {
    n.textContent = t(n.dataset.i);
  });
  $("language").textContent = lang === "zh" ? "English" : "中文";
  $("assignment").textContent =
    t("reader") +
    " " +
    packet.reader_id +
    " · " +
    t("round") +
    " " +
    packet.round_number;
  $("stimulus-definition").textContent = packet.stimulus_definition;
  $("response-definition").textContent = packet.response_definition;
  document
    .querySelector(".definitions")
    .setAttribute("aria-label", t("definitions"));
  $("image").setAttribute("aria-label", t("image"));
  $("seek").setAttribute("aria-label", t("seek"));
  $("message").textContent = exportedId ? t("saved") : "";
  openCase();
}
$("language").addEventListener("click", () => {
  lang = lang === "zh" ? "en" : "zh";
  translate();
});
$("seek").addEventListener("input", () => setFrame(Number($("seek").value)));
$("prev-frame").addEventListener("click", () => setFrame(current().frame - 1));
$("next-frame").addEventListener("click", () => setFrame(current().frame + 1));
$("play").addEventListener("click", playback);
canvas.addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    setFrame(current().frame + (e.key === "ArrowLeft" ? -1 : 1));
  }
});
for (const event of events) {
  $("mark-" + event).addEventListener("click", () =>
    mark(event, current().frame),
  );
  $("unknown-" + event).addEventListener("click", () => mark(event, null));
}
$("confirm").addEventListener("click", () => {
  if ($("confirm").disabled) return;
  stop();
  current().confirmed = true;
  if (position < work.length - 1) {
    position++;
    openCase(true);
  } else {
    drawMarks();
    if (!$("export").disabled) {
      $("message").textContent = t("done");
      $("export").focus();
    }
  }
});
$("back-case").addEventListener("click", () => {
  if (position > 0) {
    position--;
    openCase(true);
  }
});
$("export").addEventListener("click", () => {
  if (!work.every((m) => m.confirmed)) return;
  exportedId ??= crypto.randomUUID();
  const result = {
    schema: "simtrail.reader-sheet/1",
    plan_sha256: packet.plan_sha256,
    reader_id: packet.reader_id,
    round_number: packet.round_number,
    session_id: exportedId,
    annotations: work.map((m, i) => ({
      case_token: packet.cases[i].case_token,
      stimulus_frame: m.marks.stimulus,
      response_frame: m.marks.response,
    })),
  };
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(result, null, 2) + "\n"], {
      type: "application/json",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download =
    "simtrail-reader-r" + packet.round_number + "-" + exportedId + ".json";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  dirty = false;
  $("message").textContent = t("saved");
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stop();
  else drawFrame();
});
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
translate();
