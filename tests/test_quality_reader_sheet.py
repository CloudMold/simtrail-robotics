import base64
import hashlib
import json
import re
from html.parser import HTMLParser

import pytest

from simtrail.quality_reader_sheet import render


def packet():
    return {
        "schema": "simtrail.reader-packet/1",
        "plan_sha256": "1" * 64,
        "reader_id": "observer-A",
        "round_number": 1,
        "stimulus_definition": "First activation of the indicator",
        "response_definition": "First change of the flag",
        "cases": [
            {
                "case_token": "a" * 64,
                "width": 2,
                "height": 1,
                "frames": [
                    {
                        "elapsed_ns": t,
                        "gray8_b64": base64.b64encode(bytes(values)).decode(),
                    }
                    for t, values in [(0, [0, 0]), (37, [255, 0]), (55, [255, 255])]
                ],
            }
        ],
    }


class Contents(HTMLParser):
    def __init__(self):
        super().__init__()
        self.attrs = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.extend(attrs)


def test_render_works_offline_and_escapes_untrusted_definitions():
    original = packet()
    payload = '</script><img src="https://example.invalid/tracker" onerror="alert(1)">'
    original["stimulus_definition"] = payload
    html = render(original)
    doc = Contents()
    doc.feed(html)
    assert doc.tags.count("script") == 2
    assert not set(doc.tags) & {"iframe", "img", "link", "form"}
    assert all(name not in {"src", "href", "onerror"} for name, _ in doc.attrs)
    assert payload not in html
    data = re.search(
        r'<script type="application/json" id="packet">(.*?)</script>', html, re.DOTALL
    )
    assert json.loads(data[1]) == original
    assert "default-src 'none'" in html and "connect-src 'none'" in html
    for tag in ("script", "style"):
        source = re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1].encode()
        digest = base64.b64encode(hashlib.sha256(source).digest()).decode()
        assert f"{tag}-src 'sha256-{digest}'" in html


@pytest.mark.parametrize("level", ["top", "case", "frame"])
def test_private_extensions_do_not_enter_blind_sheet(level):
    p = packet()
    level_value = {"top": p, "case": p["cases"][0], "frame": p["cases"][0]["frames"][0]}
    level_value[level]["canonical_scene_name"] = "bench repair"
    with pytest.raises(ValueError, match="Unexpected fields"):
        render(p)


@pytest.mark.parametrize(
    "field,value",
    [
        ("gray8_b64", "%%%%"),
        ("gray8_b64", "YQ=="),
        ("elapsed_ns", -1),
        ("elapsed_ns", 55),
    ],
)
def test_damaged_frame_is_rejected_before_issuing_a_worksheet(field, value):
    p = packet()
    p["cases"][0]["frames"][1][field] = value
    with pytest.raises(ValueError):
        render(p)
