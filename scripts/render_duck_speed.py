# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow==11.3.0"]
# ///
"""Render a two-lane race from recorded duck poses on a common time and distance axis.

Run: uv run --script scripts/render_duck_speed.py
"""

import argparse
import itertools
import json
import math
from bisect import bisect_right
from pathlib import Path

from PIL import Image, ImageDraw
from render_duck_cover import (
    GREEN,
    INK,
    MUTED,
    ORANGE,
    ROOT,
    Canvas,
    S,
    draw_duck,
    font,
)

WIDTH, HEIGHT = 880, 502
START, END = 85, WIDTH - 75
TYPE = {
    (size, bold): font(size, bold)
    for size, bold in (
        (17, False),
        (20, False),
        (24, True),
        (31, True),
    )
}


class Sheet(Canvas):
    def __init__(self):
        self.image = Image.new("RGB", (WIDTH * S, HEIGHT * S), "#faf9f4")
        self.draw = ImageDraw.Draw(self.image)

    def text(self, x, y, label, size, *, color=INK, bold=False, anchor="la"):
        self.draw.text(
            (x * S, y * S), label, fill=color, font=TYPE[size, bold], anchor=anchor
        )


class DuckPose:
    """Translate the existing telemetry puppet to its actual spot on this lane."""

    def __init__(self, sheet, x, floor, scale):
        self.sheet, self.x, self.floor, self.scale = sheet, x, floor, scale

    def at(self, p):
        return self.x + p[0] * self.scale, self.floor + (p[1] - 306) * self.scale

    def line(self, pts, color, width=1):
        self.sheet.line([self.at(p) for p in pts], color, max(1, width * self.scale))

    def disk(self, pt, radius, color):
        self.sheet.disk(self.at(pt), radius * self.scale, color)

    def poly(self, pts, color):
        self.sheet.poly([self.at(p) for p in pts], color)


def displacement(run, pose):
    return pose["points"]["trunk"][0] - run["frames"][0]["points"]["trunk"][0]


def race_frame(runs, time, scales, limit):
    sheet = Sheet()
    sheet.text(26, 12, "Open Duck Mini   /   The acceleration test", 31, bold=True)
    sheet.text(
        27,
        55,
        f"Command {runs[0]['speed_mps']:.2f} m/s    ·    IMU delay {runs[0]['delay_ms']} ms",
        20,
    )
    sheet.text(WIDTH - 27, 55, f"Simulation   {time:.1f} s", 20, anchor="ra")
    floor_scale, body_scale = scales
    for run, floor, tag, color in zip(
        runs, (240, 429), ("Original", "Candidate"), (ORANGE, GREEN)
    ):
        frames = run["frames"]
        sample = max(0, bisect_right([f["t"] for f in frames], time + 1e-8) - 1)
        frame = frames[sample]
        meters = displacement(run, frame)
        x = START + meters * floor_scale
        label_y = floor - 150
        sheet.rect((18, label_y - 2, WIDTH - 18, floor + 11), "#f0f2e9")
        sheet.rect((18, label_y - 2, 24, label_y + 25), color)
        sheet.text(34, label_y - 1, tag, 24, bold=True)
        gate = run["first_gate_s"]
        gate_label = "10 cm not reached" if gate is None else f"10 cm in {gate:.2f} s"
        sheet.text(210, label_y + 3, gate_label, 20)
        fallen = run["fall_s"] is not None and time + 1e-8 >= run["fall_s"]
        metric = f"Fall at {run['fall_s']:.2f} s    " if fallen else ""
        sheet.text(
            WIDTH - 35,
            label_y - 1,
            f"{metric}{meters:.2f} m",
            24,
            bold=True,
            color=color,
            anchor="ra",
        )
        sheet.line([(START - 32, floor), (WIDTH - 35, floor)], "#a3b2a6", 2)
        for j in range(math.floor(limit * 10) + 1):
            xx = START + j / 10 * floor_scale
            sheet.line(
                [(xx, floor), (xx, floor + (8 if j % 5 == 0 else 4))], "#98a99d", 1
            )
            if j % 5 == 0 and floor == 429:
                sheet.text(xx, floor + 13, f"{j / 10:g} m", 20, anchor="ma")
        sheet.line([(START, floor + 3), (x, floor + 3)], color, 4)
        draw_duck(DuckPose(sheet, x, floor - 3, body_scale), 0, frame, frames[0])
    sheet.text(
        27,
        HEIGHT - 30,
        "Measured forward displacement   ·   MuJoCo pose reconstruction",
        17,
        color=MUTED,
    )
    return sheet.image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)


def render(data, output):
    speed, delay = data["default_speed_mps"], data["delay_ms"]
    chosen = {}
    for run in data["trials"]:
        if run["speed_mps"] == speed and run["delay_ms"] == delay:
            if run["controller"] in chosen:
                raise ValueError("Ambiguous controller recording")
            chosen[run["controller"]] = run
    runs = [chosen["baseline"], chosen["candidate"]]
    furthest = max(displacement(run, frame) for run in runs for frame in run["frames"])
    limit = max(1.0, math.ceil((furthest + 0.07) * 2) / 2)
    floor_scale = (END - START) / limit
    body_scale = min(0.61, floor_scale / (465 * 0.88))
    duration = data["duration_s"]
    times = {round(i / 10, 2) for i in range(int(duration * 10) + 1)}
    times.update(run["fall_s"] for run in runs if run["fall_s"] is not None)
    times = sorted(times)
    images = [race_frame(runs, t, (floor_scale, body_scale), limit) for t in times]
    palette = images[0].quantize(colors=128)
    images = [im.quantize(palette=palette, dither=Image.Dither.NONE) for im in images]
    delays = [
        max(10, round((b - a) * 100) * 10) for a, b in itertools.pairwise(times)
    ] + [1500]
    delays[0] += 450
    output.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(
        output,
        save_all=True,
        append_images=images[1:],
        loop=0,
        duration=delays,
        optimize=True,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--source", type=Path, default=ROOT / "simtrail/web/duck/fast.json"
    )
    cli.add_argument("--out", type=Path, default=ROOT / "docs/images/duck-speed.gif")
    args = cli.parse_args()
    render(json.loads(args.source.read_text(encoding="utf-8")), args.out)
