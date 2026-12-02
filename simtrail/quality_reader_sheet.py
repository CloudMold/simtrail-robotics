"""Build a self-contained, offline worksheet for one blinded reader and round."""

import base64
import binascii
import hashlib
import json
import re
from pathlib import Path
from string import Template

TEMPLATES = Path(__file__).with_name("templates")
PACKET_FIELDS = {
    "schema",
    "plan_sha256",
    "reader_id",
    "round_number",
    "stimulus_definition",
    "response_definition",
    "cases",
}


def _fields(item, expected):
    if not isinstance(item, dict) or set(item) != expected:
        raise ValueError("Unexpected fields in blind reader packet.")


def _integer(value, lower, upper):
    return type(value) is int and lower <= value <= upper


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _validate(packet):
    # The worksheet may be distributed to readers. Only their blind identifiers,
    # definitions, relative times and gray pixels are allowed across this boundary.
    _fields(packet, PACKET_FIELDS)
    if (
        packet["schema"] != "simtrail.reader-packet/1"
        or not isinstance(packet["plan_sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", packet["plan_sha256"])
        or not all(
            _text(packet[k])
            for k in ("reader_id", "stimulus_definition", "response_definition")
        )
        or not _integer(packet["round_number"], 1, 16)
        or not isinstance(packet["cases"], list)
        or not 1 <= len(packet["cases"]) <= 64
    ):
        raise ValueError("Invalid blind reader packet.")
    tokens = set()
    total_bytes = 0
    for case in packet["cases"]:
        _fields(case, {"case_token", "width", "height", "frames"})
        width, height, frames = case["width"], case["height"], case["frames"]
        if (
            not isinstance(case["case_token"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", case["case_token"])
            or case["case_token"] in tokens
            or not all(_integer(v, 1, 8192) for v in (width, height))
            or width * height > 2_097_152
            or not isinstance(frames, list)
            or not 3 <= len(frames) <= 2048
        ):
            raise ValueError("Invalid blind case or frame dimensions.")
        tokens.add(case["case_token"])
        pixels = width * height
        total_bytes += pixels * len(frames)
        if total_bytes > 64 * 1024 * 1024:
            raise ValueError("Blind reader packet exceeds the pixel limit.")
        previous = -1
        for frame in frames:
            _fields(frame, {"elapsed_ns", "gray8_b64"})
            ns, encoded = frame["elapsed_ns"], frame["gray8_b64"]
            if type(ns) is not int or ns <= previous or (previous == -1 and ns != 0):
                raise ValueError(
                    "Expected relative frame times, starting at zero and increasing."
                )
            previous = ns
            if not isinstance(encoded, str) or len(encoded) != 4 * ((pixels + 2) // 3):
                raise ValueError("Invalid gray8 pixel count.")
            try:
                data = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("Invalid gray8 pixels.") from exc
            if len(data) != pixels:
                raise ValueError("Invalid gray8 pixel count.")


def _content_hash(text):
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode(
        "ascii"
    )


def render(packet):
    """Return one HTML document from a verified quality_readers.reader_packet."""
    _validate(packet)
    css = (TEMPLATES / "reader.css").read_text(encoding="utf-8")
    js = (TEMPLATES / "reader.js").read_text(encoding="utf-8")
    layout = Template((TEMPLATES / "reader.html").read_text(encoding="utf-8"))
    data = json.dumps(packet, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return layout.substitute(
        style=css,
        script=js,
        style_hash=_content_hash(css),
        script_hash=_content_hash(js),
        packet=data.replace("<", r"\u003c"),
    )
