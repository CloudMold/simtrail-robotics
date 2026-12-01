# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow==11.3.0"]
# ///
"""Render the README comparison from measured Duck Lab trials.

Run: uv run --script scripts/render_duck_cover.py
The schematic follows recorded body/link positions. All displayed times and
angles are sampled from the JSON; the camera tracks each torso horizontally.
"""

import argparse
from bisect import bisect_right
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
W, H = 920, 394
S = 2
INK, MUTED, LINE = "#142f37", "#516770", "#c4d0cd"
FLOOR, GREEN, ORANGE = "#f1f3eb", "#147564", "#b74629"


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    fallback = "/System/Library/Fonts/Supplemental/Arial" + (
        " Bold.ttf" if bold else ".ttf"
    )
    for path in (name, fallback):
        try:
            return ImageFont.truetype(path, size * S)
        except OSError:
            pass
    return ImageFont.load_default(size * S)


FONTS = {
    (n, b): font(n, b)
    for n, b in [(13, True), (13, False), (15, False), (21, True), (30, True)]
}


class Canvas:
    def __init__(self):
        self.image = Image.new("RGB", (W * S, H * S), "#fafbf6")
        self.draw = ImageDraw.Draw(self.image)

    def line(self, pts, color, width=1):
        self.draw.line(
            [(round(x * S), round(y * S)) for x, y in pts], color, int(width * S)
        )

    def disk(self, pt, radius, color):
        x, y = pt
        self.draw.ellipse(
            tuple(
                round(n * S) for n in (x - radius, y - radius, x + radius, y + radius)
            ),
            fill=color,
        )

    def poly(self, pts, fill):
        self.draw.polygon([(round(x * S), round(y * S)) for x, y in pts], fill)

    def rect(self, box, fill):
        self.draw.rectangle(tuple(round(n * S) for n in box), fill)

    def label(self, x, y, text, size, fill=INK, bold=False, anchor="la"):
        self.draw.text(
            (x * S, y * S), text, fill=fill, font=FONTS[size, bold], anchor=anchor
        )


def mul(q, p):
    a, b, c, d = q
    w, x, y, z = p
    return (
        a * w - b * x - c * y - d * z,
        a * x + b * w + c * z - d * y,
        a * y - b * z + c * w + d * x,
        a * z + b * y - c * x + d * w,
    )


def inverse(q):
    return (q[0], -q[1], -q[2], -q[3])


def offset(at, q, xyz):
    v = mul(mul(q, (0, *xyz)), inverse(q))
    return tuple(at[i] + v[i + 1] for i in range(3))


def draw_duck(c, cx, frame, rest):
    p = frame["points"]
    torso = p["trunk"]
    scale = 465

    def project(v):
        x, y, z = v[0] - torso[0], v[1] - torso[1], v[2]
        return (
            cx + scale * (0.88 * x + 0.48 * y),
            306 + scale * (0.12 * x - 0.20 * y - z),
        )

    def seg(a, b, col, width):
        c.line((project(a), project(b)), col, width)

    def box(at, q, center, sizes, colors):
        # Draw the six cuboid faces back-to-front in the orthographic camera.
        verts = []
        for i in range(8):
            local = tuple(
                center[j] + sizes[j] * (0.5 if i & (1 << j) else -0.5) for j in range(3)
            )
            verts.append(offset(at, q, local))
        faces = [
            ([0, 2, 6, 4], colors[0]),
            ([1, 5, 7, 3], colors[1]),
            ([0, 4, 5, 1], colors[2]),
            ([2, 3, 7, 6], colors[3]),
            ([0, 1, 3, 2], colors[0]),
            ([4, 6, 7, 5], colors[4]),
        ]

        def depth(face):
            return sum(
                0.48 * verts[i][0] - 0.88 * verts[i][1] + 0.23 * verts[i][2]
                for i in face[0]
            )

        for ids, col in sorted(faces, key=depth):
            c.poly([project(verts[i]) for i in ids], col)

    q = frame["trunk_quat"]
    hq = mul(mul(frame["head_quat"], inverse(rest["head_quat"])), rest["trunk_quat"])
    body_palette = ["#547578", "#25464a", "#517171", "#7a9896", "#a4bab0"]
    shell_palette = ["#b98321", "#e4af34", "#e5ae33", "#f3c54a", "#ffe082"]
    face_palette = ["#183239", "#182e34", "#20383d", "#375457", "#304c50"]

    def leg(side, far):
        points = [p[f"{side}_{part}"] for part in ("hip", "knee", "ankle", "foot")]
        for a, b in zip(points, points[1:]):
            seg(a, b, "#6b827d" if far else "#193e43", 9)
            seg(a, b, "#acc0b2" if far else "#6c8b86", 4)
        for joint in points[:3]:
            c.disk(project(joint), 5, "#627c75" if far else "#17393d")
            c.disk(project(joint), 2, "#cad5bb")
        foot = points[-1]
        # The links and contact position are measured; pad geometry is illustrative.
        x, y = project(foot)
        c.poly(
            [
                (x - 10, y - 2),
                (x + 9, y - 1),
                (x + 17, y + 4),
                (x + 13, y + 7),
                (x - 9, y + 5),
            ],
            "#ad8434" if far else "#d59c2e",
        )

    # Distinct bearings let the far and near legs overlap naturally.
    sides = sorted(
        ("left", "right"),
        key=lambda s: 0.48 * p[s + "_hip"][0] - 0.88 * p[s + "_hip"][1],
    )
    for side in sides:
        seg(torso, p[side + "_hip"], "#355353", 8)
    leg(sides[0], True)
    seg(torso, p["head"], "#1d3b41", 11)
    seg(torso, p["head"], "#719190", 5)
    box(torso, q, (0, 0, 0.025), (0.09, 0.10, 0.074), body_palette)
    leg(sides[1], False)
    head = p["head"]
    for lateral in (-0.038, 0.038):
        seg(
            offset(head, hq, (-0.015, lateral, 0.029)),
            offset(head, hq, (-0.024, lateral, 0.058)),
            INK,
            3,
        )
        c.disk(project(offset(head, hq, (-0.024, lateral, 0.058))), 2.6, ORANGE)
    box(head, hq, (0, 0, 0), (0.088, 0.124, 0.069), shell_palette)
    box(head, hq, (0.045, 0, 0), (0.009, 0.115, 0.049), face_palette)
    for lateral in (-0.030, 0.030):
        seg(
            offset(head, hq, (0.051, lateral, -0.007)),
            offset(head, hq, (0.051, lateral, 0.007)),
            "#ffd36a",
            4,
        )
    box(head, hq, (0.051, 0, -0.026), (0.021, 0.073, 0.009), shell_palette)


def plot_panel(c, trial, cx, shown, threshold):
    frames = trial["frames"]
    k = max(0, bisect_right([f["t"] for f in frames], shown + 1e-8) - 1)
    f = frames[k]
    start, end = cx - 209, cx + 209
    c.rect((start, 98, end, 327), FLOOR)
    # Grid remains anchored to world distance although each camera follows its duck.
    drift = (f["points"]["trunk"][0] * 465 * 0.88) % 32
    c.line([(start, 307), (end, 307)], "#8da59c")
    for x in range(round(start + 32 - drift), int(end), 32):
        c.line([(x, 307), (x - 4, 314)], "#c0cec1")
    draw_duck(c, cx, f, frames[0])
    c.label(start + 12, 111, f"{trial['delay_ms']:g} ms", 21, bold=True)
    c.label(start + 12, 143, "IMU delay", 13, MUTED)
    stopped = threshold is not None and shown + 1e-8 >= threshold
    c.label(
        end - 12,
        112,
        "FALL" if stopped else "RUNNING",
        13,
        ORANGE if stopped else GREEN,
        True,
        "ra",
    )
    c.label(start + 3, 338, f"Time  {f['t']:.2f} s", 15)
    c.label(end - 3, 338, f"Torso tilt  {f['tilt_deg']:.1f}°", 15, INK, False, "ra")


def compose(left, right, fall_left, fall_right, t):
    c = Canvas()
    c.label(30, 14, "SIMTRAIL  /  DUCK LAB", 13, GREEN, True)
    c.label(30, 38, "Will this robot duck stay on its feet?", 30, bold=True)
    c.label(890, 52, "MuJoCo simulation", 15, MUTED, False, "ra")
    c.line([(30, 86), (890, 86)], LINE)
    plot_panel(c, left, 239, t, fall_left)
    plot_panel(c, right, 681, t, fall_right)
    c.line([(30, 366), (890, 366)], LINE)
    c.label(30, 374, "Schematic replay of measured body & leg positions", 13, MUTED)
    c.label(
        890,
        374,
        f"Same policy  /  {left['speed_mps']:g} m/s command",
        13,
        MUTED,
        False,
        "ra",
    )
    return c.image.resize((W, H), Image.Resampling.LANCZOS)


def render(data, output, speed):
    trials = sorted(
        (v for v in data["trials"] if math.isclose(v["speed_mps"], speed)),
        key=lambda t: t["delay_ms"],
    )
    if len(trials) < 2:
        raise ValueError("Expected at least two conditions at the same speed.")

    def fall(t):
        return t["fall_s"]

    left = trials[0]
    right = next((t for t in trials[1:] if fall(t) is not None), trials[-1])
    end = min(
        max(left["frames"][-1]["t"], right["frames"][-1]["t"]),
        (fall(right) + 1 if fall(right) is not None else right["frames"][-1]["t"]),
    )
    n = min(96, max(2, math.ceil(end * 10)))
    images = [
        compose(left, right, fall(left), fall(right), end * i / n) for i in range(n + 1)
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    delay = max(60, round(1000 * end / n))
    # Sharing the palette avoids full-frame repaint and color shimmer in GIF.
    palette = images[0].quantize(colors=128)
    images = [im.quantize(palette=palette, dither=Image.Dither.NONE) for im in images]
    images[0].save(
        output,
        save_all=True,
        append_images=images[1:],
        duration=[650] + [delay] * (n - 1) + [1450],
        loop=0,
        optimize=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, default=ROOT / "simtrail/web/duck/trial.json"
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "docs/images/duck-challenge.gif"
    )
    parser.add_argument("--speed", type=float, default=0.12)
    args = parser.parse_args()
    render(json.loads(args.source.read_text()), args.out, args.speed)
