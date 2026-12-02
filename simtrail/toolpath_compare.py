"""Compare ordered printer instructions in two local, semicolon-commented G-code files."""

import hashlib
import re
from itertools import zip_longest
from pathlib import Path

from .quality_evidence import _pinned_attachment

MAX_FILE = 512 * 1024 * 1024
MAX_LINE = 1024 * 1024
MAX_LAYERS = 25_000
# Keep the complete original command in the digest, including its line number or checksum.
COMMAND = re.compile(
    r"(?:N[0-9]+[ \t]*)?([GMT])([0-9]+)(\.[0-9]+)?(?=[A-Za-z \t*]|$)",
    re.ASCII | re.IGNORECASE,
)
WORD = re.compile(r"[A-Za-z][ \t]*[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", re.ASCII)
CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")


def _instruction(text):
    """A semicolon inside a double-quoted operand belongs to that operand."""
    if '"' not in text:
        return text.partition(";")[0].strip(" \t")
    quoted = escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char == ";":
            return text[:index].strip(" \t")
    if quoted:
        raise ValueError("Unclosed quoted operand.")
    return text.strip(" \t")


def _motion(command, match):
    family, number, subcode = match.groups()
    if (
        family.upper() != "G"
        or (number.lstrip("0") or "0") not in ("0", "1", "2", "3")
        or subcode
    ):
        return False
    # Feed-only settings and comments containing coordinate letters are not motion evidence.
    tail = command[match.end() :]
    checksum = tail.find("*")
    if checksum >= 0:
        if not re.fullmatch(r"\*[0-9]+[ \t]*", tail[checksum:]):
            raise ValueError("Unsupported checksum format on movement instruction.")
        tail = tail[:checksum]
    pos, has_axis = 0, False
    while pos < len(tail):
        if tail[pos] in " \t":
            pos += 1
            continue
        word = WORD.match(tail, pos)
        if not word:
            raise ValueError("Unsupported movement parameter syntax.")
        has_axis |= tail[pos].upper() in "XYZE"
        pos = word.end()
    return has_axis


class _Scan:
    def __init__(self):
        self.raw = hashlib.sha256()
        self.commands = hashlib.sha256()
        self.lines = self.count = self.moves = 0
        self.layers = []
        self.segment_hash = hashlib.sha256()
        self.segment_count = 0
        self.marker = None
        self.preamble = None

    def _segment(self):
        return {
            "instruction_count": self.segment_count,
            "instructions_sha256": self.segment_hash.hexdigest(),
        }

    def _close_segment(self):
        if self.marker is None:
            self.preamble = self._segment()
        else:
            self.layers.append(
                {
                    "layer_index": len(self.layers),
                    "marker_line": self.marker,
                    **self._segment(),
                }
            )

    def instructions(self, stream):
        consumed = 0
        while raw := stream.readline(MAX_LINE + 1):
            consumed += len(raw)
            if len(raw) > MAX_LINE or consumed > MAX_FILE:
                raise ValueError("G-code exceeds the per-line or per-file size limit.")
            self.raw.update(raw)
            self.lines += 1
            if raw.endswith(b"\n"):
                raw = raw[:-1].removesuffix(b"\r")
            if self.lines == 1:
                raw = raw.removeprefix(b"\xef\xbb\xbf")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(
                    f"Line {self.lines} is not UTF-8 text G-code."
                ) from exc
            if CONTROL.search(text):
                raise ValueError(
                    f"Binary or unsupported control character at line {self.lines}."
                )
            if text.strip(" \t") == ";LAYER_CHANGE":
                self._close_segment()
                if len(self.layers) >= MAX_LAYERS:
                    raise ValueError("Layer count exceeds the local comparison limit.")
                self.marker = self.lines
                self.segment_hash = hashlib.sha256()
                self.segment_count = 0
                continue
            try:
                instruction = _instruction(text)
                if not instruction:
                    continue
                parsed = COMMAND.match(instruction)
                if not parsed:
                    raise ValueError("Expected a single printer G/M/T instruction.")
                is_move = _motion(instruction, parsed)
            except ValueError as exc:
                raise ValueError(f"Line {self.lines}: {exc}") from exc
            self.moves += int(is_move)
            normalized = instruction.encode("utf-8") + b"\n"
            self.commands.update(normalized)
            self.segment_hash.update(normalized)
            self.count += 1
            self.segment_count += 1
            yield self.lines, instruction
        self._close_segment()
        if not self.moves:
            raise ValueError(
                "No supported G0/G1/G2/G3 movement with an axis coordinate."
            )

    def report(self):
        return {
            "sha256": self.raw.hexdigest(),
            "instructions_sha256": self.commands.hexdigest(),
            "total_lines": self.lines,
            "instruction_count": self.count,
            "motion_instruction_count": self.moves,
            "layer_markers": len(self.layers),
            "layer_status": "MARKED" if self.layers else "UNKNOWN",
            "layer_summaries": self.layers if self.layers else None,
            "preamble": self.preamble if self.layers else None,
        }


def _snippet(item, offset):
    if item is None:
        return None
    line, instruction = item
    start = max(0, min(offset - 50, len(instruction) - 150))
    stop = start + 150
    return {
        "line": line,
        "text": ("…" if start else "")
        + instruction[start:stop]
        + ("…" if stop < len(instruction) else ""),
        "truncated": bool(start or stop < len(instruction)),
    }


def compare(left, right):
    """Return byte fingerprints and a literal comparison of complete ordered command streams."""
    paths = [Path(path).resolve(strict=True) for path in (left, right)]
    a, b = _Scan(), _Scan()
    difference = None
    with (
        _pinned_attachment(paths[0].parent, paths[0].name) as (ls, left_size),
        _pinned_attachment(paths[1].parent, paths[1].name) as (rs, right_size),
    ):
        if max(left_size, right_size) > MAX_FILE:
            raise ValueError("G-code exceeds the per-file size limit.")
        for number, (x, y) in enumerate(
            zip_longest(a.instructions(ls), b.instructions(rs)), 1
        ):
            if (
                difference is not None
                or x is not None
                and y is not None
                and x[1] == y[1]
            ):
                continue
            offset = 0
            if x is not None and y is not None:
                offset = next(
                    (i for i, (xc, yc) in enumerate(zip(x[1], y[1])) if xc != yc),
                    min(len(x[1]), len(y[1])),
                )
            difference = {
                "instruction_index": number,
                "column": offset + 1,
                "left": _snippet(x, offset),
                "right": _snippet(y, offset),
            }
    return {
        "schema": "simtrail.toolpath-comparison/1",
        "result": "IDENTICAL" if difference is None else "DIFFERENT",
        "instructions_equal": difference is None,
        "left": a.report(),
        "right": b.report(),
        "first_difference": difference,
    }
