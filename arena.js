// Orthographic projection of the recorded world. All planar coordinates are in metres.
const COLORS = { blue: '#386d91', amber: '#b77616', home: '#4f765e' };

export function frameAt(frames, t) {
  let lo = 0,
    hi = frames.length - 1;
  while (lo < hi) {
    const m = Math.ceil((lo + hi) / 2);
    if (frames[m].t <= t) lo = m;
    else hi = m - 1;
  }
  const a = frames[lo],
    b = frames[Math.min(frames.length - 1, lo + 1)];
  const f = a.t === b.t ? 0 : Math.min(1, Math.max(0, (t - a.t) / (b.t - a.t)));
  const turn = Math.atan2(Math.sin(b.yaw - a.yaw), Math.cos(b.yaw - a.yaw));
  return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, yaw: a.yaw + turn * f, index: lo };
}

export function drawArena(canvas, episode, time, labels, follow = false) {
  const c = canvas.getContext('2d');
  if (!c) return;
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const pixelW = Math.round(width * dpr),
    pixelH = Math.round(height * dpr);
  if (canvas.width !== pixelW || canvas.height !== pixelH) {
    canvas.width = pixelW;
    canvas.height = pixelH;
  }
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.clearRect(0, 0, width, height);
  const bg = c.createLinearGradient(0, 0, width, height);
  bg.addColorStop(0, '#e8ede3');
  bg.addColorStop(1, '#f3f3e7');
  c.fillStyle = bg;
  c.fillRect(0, 0, width, height);
  if (!episode) return;
  const { world, frames } = episode;
  const [xmin, ymin, xmax, ymax] = world.bounds;
  const floor = [
    [xmin, ymin],
    [xmax, ymin],
    [xmax, ymax],
    [xmin, ymax],
  ];
  const ax = 0.9,
    ay = 0.43,
    bx = 0.21,
    by = -0.44,
    zScale = 0.8;
  const flat = floor.map(([x, y]) => [ax * x + ay * y, bx * x + by * y]);
  const range = (dim) => Math.max(...flat.map((p) => p[dim])) - Math.min(...flat.map((p) => p[dim]));
  const margin = width < 450 ? 27 : 44;
  const frame = frameAt(frames, time);
  const scale = Math.min((width - 2 * margin) / range(0), (height - 50) / range(1)) * (follow ? 2.5 : 1);
  const focusX = follow ? frame.x : (xmax + xmin) / 2,
    focusY = follow ? frame.y : (ymax + ymin) / 2;
  const cx = width / 2 - (ax * focusX + ay * focusY) * scale;
  const cy = height / 2 - (bx * focusX + by * focusY) * scale;
  const p = (x, y, z = 0) => [
    cx + scale * (ax * x + ay * y),
    cy + scale * (bx * x + by * y - zScale * z),
  ];

  function polygon(points, fill, stroke, lw = 1) {
    c.beginPath();
    points.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
    c.closePath();
    if (fill) {
      c.fillStyle = fill;
      c.fill();
    }
    if (stroke) {
      c.strokeStyle = stroke;
      c.lineWidth = lw;
      c.stroke();
    }
  }
  function line(points, color, lw, dash = []) {
    if (points.length < 2) return;
    c.beginPath();
    points.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
    c.strokeStyle = color;
    c.lineWidth = lw;
    c.lineJoin = 'round';
    c.lineCap = 'round';
    c.setLineDash(dash);
    c.stroke();
    c.setLineDash([]);
  }
  function box(base, bottom, top, palette) {
    const low = base.map(([x, y]) => p(x, y, bottom)),
      high = base.map(([x, y]) => p(x, y, top));
    const faces = base.map((_, i) => {
      const j = (i + 1) % 4;
      return {
        depth: low[i][1] + low[j][1],
        pts: [low[i], low[j], high[j], high[i]],
        fill: palette[1 + (i % 2)],
      };
    });
    for (const face of faces.sort((a, b) => a.depth - b.depth)) polygon(face.pts, face.fill);
    polygon(high, palette[0]);
  }
  function rect(x, y, w, h, yaw = 0) {
    const co = Math.cos(yaw),
      si = Math.sin(yaw);
    return [
      [-w / 2, -h / 2],
      [w / 2, -h / 2],
      [w / 2, h / 2],
      [-w / 2, h / 2],
    ].map(([a, b]) => [x + a * co - b * si, y + a * si + b * co]);
  }
  function label(x, y, value, ink) {
    c.font = '600 11px system-ui,sans-serif';
    const w = c.measureText(value).width + 11;
    const sx = Math.max(1, Math.min(width - w - 1, x - w / 2));
    c.fillStyle = '#fafbf2ef';
    c.fillRect(sx, y - 12, w, 17);
    c.fillStyle = ink;
    c.textAlign = 'center';
    c.fillText(value, sx + w / 2, y);
  }
  const poly = floor.map(([x, y]) => p(x, y));
  c.save();
  c.shadowColor = '#65716150';
  c.shadowBlur = 13;
  c.shadowOffsetY = 6;
  polygon(poly, '#d3dacb');
  c.restore();
  box(floor, -0.07, 0, ['#f6f7ea', '#c3cebd', '#b7c5b2']);
  const span = Math.max(xmax - xmin, ymax - ymin),
    grid = span / 16;
  for (let n = 1; n < 16; n++) {
    const x = xmin + n * grid,
      y = ymin + n * grid;
    const ink = n % 4 === 0 ? '#c8d0be' : '#dfe4d4';
    if (x < xmax) line([p(x, ymin), p(x, ymax)], ink, n % 4 === 0 ? 1 : 0.65);
    if (y < ymax) line([p(xmin, y), p(xmax, y)], ink, n % 4 === 0 ? 1 : 0.65);
  }
  polygon(poly, null, '#acbba6', 1);
  let activeRoute;
  for (const event of episode.route_events || []) {
    if (event.t > time) break;
    activeRoute = event;
  }
  if (activeRoute) {
    const origin = frameAt(frames, activeRoute.t);
    line(
      [p(origin.x, origin.y, 0.015), ...activeRoute.waypoints.map(([x, y]) => p(x, y, 0.015))],
      '#5b8092',
      1.8,
      [4, 4],
    );
  }
  const trail = [];
  const stride = Math.max(1, Math.floor(frame.index / 1100));
  for (let i = 0; i <= frame.index; i += stride) trail.push(p(frames[i].x, frames[i].y, 0.025));
  trail.push(p(frame.x, frame.y, 0.025));
  line(trail, '#e45d33', 3);
  const objects = [];
  for (const block of world.obstacles) {
    const base = rect(block.x, block.y, block.w, block.h);
    objects.push({
      depth: p(block.x, block.y)[1],
      draw() {
        polygon(
          base.map(([x, y]) => p(x + 0.07, y - 0.06)),
          '#62786228',
        );
        box(base, 0, 0.3, ['#96a99a', '#667f71', '#778e7e']);
        polygon(
          base.map(([x, y]) => p(x, y, 0.3)),
          null,
          '#9fb2a0',
          0.75,
        );
      },
    });
  }
  for (const [key, location] of Object.entries(world.landmarks)) {
    const [x, y] = location,
      [px, py] = p(x, y),
      color = COLORS[key];
    c.save();
    c.translate(px, py);
    c.scale(1, 0.72);
    c.beginPath();
    c.arc(0, 0, 0.21 * scale, 0, 2 * Math.PI);
    c.fillStyle = color + '22';
    c.fill();
    c.strokeStyle = color;
    c.lineWidth = 1.4;
    c.stroke();
    c.restore();
    objects.push({
      depth: py,
      draw() {
        const base = rect(x, y, 0.1, 0.1);
        box(base, 0, 0.11, [color, color, '#526a59']);
        line([p(x, y, 0.11), p(x, y, 0.34)], color, 1.6);
        const top = p(x, y, 0.34);
        polygon([top, [top[0] + 11, top[1] + 3], [top[0], top[1] + 7]], color);
      },
    });
  }
  objects.push({
    depth: p(frame.x, frame.y)[1],
    draw() {
      const { x, y, yaw } = frame;
      const dog = episode.robot === 'go2';
      const wide = episode.robot === 'rover-wide',
        length = dog ? 0.47 : 0.34,
        breadth = dog ? 0.19 : wide ? 0.36 : 0.25;
      const co = Math.cos(yaw),
        si = Math.sin(yaw);
      const relative = (u, v) => [x + u * co - v * si, y + u * si + v * co];
      const base = rect(x, y, length, breadth, yaw);
      polygon(
        base.map(([a, b]) => p(a + 0.03, b - 0.025)),
        '#35493b36',
      );
      const joints = frames[frame.index].joints_rad;
      for (const fx of [-1, 1])
        for (const fy of [-1, 1]) {
          const [u, v] = relative(fx * length * 0.31, fy * breadth * 0.51);
          if (dog && joints) {
            const leg = (fx > 0 ? 0 : 2) + (fy > 0 ? 1 : 0);
            const [roll, thigh, calf] = joints.slice(leg * 3, leg * 3 + 3);
            const rootX = fx * length * 0.31,
              rootY = fy * breadth * 0.51;
            const knee = relative(rootX - 0.16 * Math.sin(thigh), rootY + 0.06 * Math.sin(roll));
            const foot = relative(
              rootX - 0.16 * (Math.sin(thigh) + Math.sin(thigh + calf)),
              rootY + 0.12 * Math.sin(roll),
            );
            const kneeZ = 0.29 - 0.16 * Math.cos(thigh);
            const footZ = kneeZ - 0.16 * Math.cos(thigh + calf);
            line(
              [p(u, v, 0.29), p(...knee, kneeZ), p(...foot, footZ)],
              '#283d33',
              Math.max(2, 0.034 * scale),
            );
          } else {
            box(rect(u, v, dog ? 0.055 : 0.1, dog ? 0.04 : 0.055, yaw), 0.01, dog ? 0.23 : 0.095, [
              '#46524a',
              '#24312a',
              '#37483c',
            ]);
          }
        }
      const bodyZ = dog ? 0.21 : 0.075,
        bodyTop = dog ? 0.32 : 0.18;
      box(base, bodyZ, bodyTop, ['#f87442', '#c24a2c', '#dd5934']);
      const center = relative(-0.02, 0);
      box(rect(center[0], center[1], length * 0.48, breadth * 0.64, yaw), bodyTop, bodyTop + 0.045, [
        '#33483c',
        '#1a2d23',
        '#273b2f',
      ]);
      const nose = relative(length * 0.4, 0);
      line(
        [p(...nose, bodyTop + 0.012), p(...relative(length * 0.48, 0), bodyTop + 0.012)],
        '#fff5d4',
        2,
      );
    },
  });
  objects.sort((a, b) => a.depth - b.depth).forEach((o) => o.draw());
  for (const [key, [x, y]] of Object.entries(world.landmarks)) {
    const [lx, ly] = p(x, y, 0.38);
    if (lx >= 0 && lx < width && ly > 0 && ly < height)
      label(lx, Math.max(16, ly - 6), labels[key], COLORS[key]);
  }
}
