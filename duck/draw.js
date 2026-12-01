const palette = {
  shell: "#d9daca",
  light: "#f2f3e6",
  shade: "#9ca99b",
  dark: "#283832",
  joint: "#48534a",
  silver: "#b3b9a7",
  yellow: "#ffd05a",
  orange: "#ee933c",
};
const add = (a, b) => a.map((v, i) => v + b[i]);
function rotate([w, x, y, z], [a, b, c]) {
  const tx = 2 * (y * c - z * b),
    ty = 2 * (z * a - x * c),
    tz = 2 * (x * b - y * a);
  return [
    a + w * tx + y * tz - z * ty,
    b + w * ty + z * tx - x * tz,
    c + w * tz + x * ty - y * tx,
  ];
}
function measuredRotation(q, initial, v) {
  return rotate(
    q,
    rotate([initial[0], -initial[1], -initial[2], -initial[3]], v),
  );
}
function surface(canvas) {
  const w = canvas.clientWidth,
    h = canvas.clientHeight;
  const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
  if (
    canvas.width !== Math.round(w * pixelRatio) ||
    canvas.height !== Math.round(h * pixelRatio)
  ) {
    canvas.width = Math.round(w * pixelRatio);
    canvas.height = Math.round(h * pixelRatio);
  }
  const g = canvas.getContext("2d");
  g.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
  g.clearRect(0, 0, w, h);
  return { w, h, g };
}
export function drawDuck(canvas, frame, initial) {
  const { w, h, g } = surface(canvas);
  if (!w || !h) return;
  const p = frame.points,
    center = p.trunk;
  const scale = Math.min(h / 0.56, w / 0.5);
  const project = ([x, y, z]) => [
    w * 0.5 + scale * (0.84 * (x - center[0]) - 0.54 * (y - center[1])),
    h * 0.85 +
      scale * (0.18 * (x - center[0]) + 0.28 * (y - center[1]) - 0.94 * z),
  ];
  const depth = ([x, y, z]) => 0.51 * x + 0.8 * y + 0.33 * z;
  const sky = g.createLinearGradient(0, 0, w, h);
  sky.addColorStop(0, "#20453e");
  sky.addColorStop(1, "#142a26");
  g.fillStyle = sky;
  g.fillRect(0, 0, w, h);
  function line(a, b, color, width) {
    g.beginPath();
    g.moveTo(...project(a));
    g.lineTo(...project(b));
    g.strokeStyle = color;
    g.lineWidth = width;
    g.lineCap = "round";
    g.stroke();
  }
  const dx = Math.floor(center[0] * 10) / 10,
    dy = Math.floor(center[1] * 10) / 10;
  for (let i = -12; i <= 12; i++) {
    line([dx + i / 10, dy - 1, 0], [dx + i / 10, dy + 1, 0], "#35534a", 0.65);
    line([dx - 1, dy + i / 10, 0], [dx + 1, dy + i / 10, 0], "#35534a", 0.65);
  }
  const ground = project([center[0], center[1], 0]);
  g.fillStyle = "rgba(0,0,0,.24)";
  g.beginPath();
  g.ellipse(...ground, 0.13 * scale, 0.034 * scale, 0, 0, Math.PI * 2);
  g.fill();
  const parts = [];
  function box(c, size, orient, colors) {
    const vertices = Array.from({ length: 8 }, (_, i) =>
      add(
        c,
        orient(size.map((len, axis) => ((i & (1 << axis) ? 1 : -1) * len) / 2)),
      ),
    );
    const faces = [
      [[0, 2, 6, 4], colors[2]],
      [[1, 3, 7, 5], colors[1]],
      [[0, 1, 5, 4], colors[2]],
      [[2, 3, 7, 6], colors[0]],
      [[0, 1, 3, 2], colors[2]],
      [[4, 5, 7, 6], colors[1]],
    ];
    for (const [ids, color] of faces) {
      const points = ids.map((i) => vertices[i]);
      parts.push({
        z: points.reduce((s, v) => s + depth(v), 0) / 4,
        draw: () => {
          g.beginPath();
          g.moveTo(...project(points[0]));
          for (const v of points.slice(1)) g.lineTo(...project(v));
          g.closePath();
          g.fillStyle = color;
          g.fill();
          g.strokeStyle = "rgba(25,43,34,.3)";
          g.lineWidth = 0.6;
          g.stroke();
        },
      });
    }
  }
  function rod(a, b, r, color) {
    parts.push({
      z: (depth(a) + depth(b)) / 2,
      draw: () => {
        line(a, b, "#27392f", Math.max(2, r * scale + 2));
        line(a, b, color, Math.max(1, r * scale));
      },
    });
  }
  function joint(pos, r, color) {
    parts.push({
      z: depth(pos) + 0.002,
      draw: () => {
        const [x, y] = project(pos);
        g.fillStyle = palette.dark;
        g.beginPath();
        g.arc(x, y, r * scale, 0, Math.PI * 2);
        g.fill();
        g.fillStyle = color;
        g.beginPath();
        g.arc(x, y, 0.63 * r * scale, 0, Math.PI * 2);
        g.fill();
      },
    });
  }
  const trunk = (v) =>
    measuredRotation(frame.trunk_quat, initial.trunk_quat, v);
  const head = (v) => measuredRotation(frame.head_quat, initial.head_quat, v);
  const T = (v) => add(center, trunk(v));
  const H = (v) => add(p.head, head(v));
  for (const leg of ["right", "left"]) {
    const hip = p[leg + "_hip"],
      knee = p[leg + "_knee"],
      ankle = p[leg + "_ankle"],
      foot = p[leg + "_foot"];
    rod(hip, knee, 0.028, palette.shell);
    rod(knee, ankle, 0.022, palette.silver);
    rod(ankle, foot, 0.016, palette.joint);
    joint(hip, 0.018, palette.orange);
    joint(knee, 0.016, palette.joint);
    joint(ankle, 0.013, palette.joint);
    box(foot, [0.095, 0.033, 0.013], trunk, [
      palette.orange,
      palette.yellow,
      "#a6672d",
    ]);
  }
  rod(T([0.012, 0, 0.025]), p.head, 0.023, palette.silver);
  box(T([0, 0, 0.015]), [0.115, 0.105, 0.071], trunk, [
    palette.shell,
    palette.light,
    palette.shade,
  ]);
  box(T([-0.039, 0, 0.043]), [0.054, 0.086, 0.027], trunk, [
    palette.joint,
    palette.dark,
    "#1b3129",
  ]);
  box(H([0, 0, 0.003]), [0.093, 0.134, 0.073], head, [
    palette.shell,
    palette.light,
    palette.shade,
  ]);
  box(H([0.048, 0, 0.008]), [0.012, 0.121, 0.05], head, [
    palette.dark,
    "#2b3c35",
    "#1d2d25",
  ]);
  for (const side of [-1, 1]) {
    box(H([0.055, side * 0.032, 0.011]), [0.006, 0.02, 0.02], head, [
      "#ffb735",
      "#ffe7a0",
      "#b97a25",
    ]);
    const at = H([-0.027, side * 0.041, 0.038]),
      tip = H([-0.042, side * 0.049, 0.071]);
    rod(at, tip, 0.005, palette.yellow);
  }
  box(H([0.052, 0, -0.027]), [0.025, 0.046, 0.012], head, [
    palette.orange,
    palette.yellow,
    "#a0652a",
  ]);
  parts.sort((a, b) => a.z - b.z);
  for (const item of parts) item.draw();
}
export function drawSpark(canvas, run, t, range, limit, revealed, maximum) {
  const { w, h, g } = surface(canvas),
    pad = 7;
  const x = (s) => pad + ((w - 2 * pad) * s) / range;
  const y = (v) => h - 5 - ((h - 10) * v) / maximum;
  g.strokeStyle = "#cdd4c9";
  g.lineWidth = 1;
  g.setLineDash([3, 4]);
  g.beginPath();
  g.moveTo(pad, y(limit));
  g.lineTo(w - pad, y(limit));
  g.stroke();
  g.setLineDash([]);
  g.beginPath();
  run.frames.forEach((f, i) => {
    if (!revealed && f.t > t) return;
    if (i === 0) g.moveTo(x(f.t), y(f.tilt_deg));
    else g.lineTo(x(f.t), y(f.tilt_deg));
  });
  g.strokeStyle = "#738a78";
  g.lineWidth = 1.3;
  g.stroke();
  g.strokeStyle = "#c36430";
  g.beginPath();
  g.moveTo(x(Math.min(t, run.end_s)), 3);
  g.lineTo(x(Math.min(t, run.end_s)), h - 3);
  g.stroke();
}
