import hashlib
import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from simtrail.tool_contract_report import render

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/tool-contract"


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.fragments = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        assert not any(k in ("onclick", "onload", "src") for k, _ in attrs)

    def handle_data(self, text):
        self.fragments.append(text)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("tool-contract") / "fixture"
    result = subprocess.run(
        [sys.executable, str(EXAMPLE / "generate.py"), str(root)],
        check=True,
        text=True,
        capture_output=True,
    )
    assert json.loads(result.stdout) == json.loads((root / "summary.json").read_text())
    return root


def test_frozen_prompt_cases_are_the_denominator_and_wrong_intent_stays_structurally_valid(
    demo,
):
    from simtrail.tool_contract_evidence import replay_tool_contract

    def sha(ref):
        return hashlib.sha256((demo / ref).read_bytes()).hexdigest()

    r = replay_tool_contract(
        "index.json",
        expected_index_sha256=sha("index.json"),
        expected_registration_sha256=sha("registration.json"),
        evidence_root=demo,
    )
    assert r == json.loads((demo / "report.json").read_text())
    assert (
        r["expected_cases"],
        r["valid_cases"],
        r["invalid_cases"],
        r["inconclusive_cases"],
    ) == (6, 2, 3, 1)
    assert (r["minimum_valid"], r["maximum_valid"]) == (2, 3)
    assert r["source"] == "synthetic" and r["release_status"] == "INCONCLUSIVE"
    rows = {c["case_id"]: c for c in r["cases"]}
    assert (
        rows["two-lookups"]["call_count"] == 2
        and rows["two-lookups"]["status"] == "VALID"
    )
    assert sum((c["call_count"] or 0) for c in rows.values()) == 7
    assert (
        rows["wrong-type"]["call_count"] == 2
        and rows["wrong-type"]["status"] == "INVALID"
    )
    assert rows["semantic-miss"]["status"] == "VALID"
    assert rows["no-response"]["status"] == "INCONCLUSIVE"
    assert any(x["instance_path"] == "/quantity" for x in rows["wrong-type"]["issues"])
    assert any(x["instance_path"] == "/sku" for x in rows["missing-field"]["issues"])
    assert any(x["tool"] == "look_up_card" for x in rows["unknown-tool"]["issues"])
    assert not (demo / "records/no-response/response.json").exists()
    assert (demo / "example.html").read_bytes() == (
        EXAMPLE / "example.html"
    ).read_bytes()


def test_printable_diagnostic_fields_are_escaped_and_cases_remain_visible(demo):
    r = json.loads((demo / "report.json").read_text())
    invalid = next(c for c in r["cases"] if c["case_id"] == "unknown-tool")
    invalid["issues"][0]["tool"] = '<img src="https://example.invalid/overrides">'
    for lang, notes in [
        ("zh", ["结构合格题", "答题意图"]),
        ("en", ["Confirmed valid", "Intent"]),
    ]:
        html = render(r, language=lang)
        page = Page(html)
        assert not {"script", "iframe", "img", "link", "form"}.intersection(page.tags)
        text = "".join(page.fragments)
        assert all(n in text for n in notes) and invalid["issues"][0]["tool"] in text
        assert "missing-no-response" not in text
        assert "integer" in text and "string" in text
        assert "records/wrong-type/request.json" in text
        assert "/quantity" in text and "/sku" in text and "no-response" in text
        assert "2 / 6" in text and "2 – 3" in text and "@media print" in html
    with pytest.raises(ValueError):
        render({"schema": "other"})
