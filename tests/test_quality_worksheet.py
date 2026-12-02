import json
from html.parser import HTMLParser
from pathlib import Path

import pytest

from simtrail import cli, quality
from simtrail.quality_worksheet import render

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/private-station/plan.json"


class Sheet(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.attrs = []
        self.text = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.extend(attrs)

    def handle_data(self, data):
        self.text.append(data)


def test_worksheet_preserves_exact_plan_rules_and_unresolved_fields():
    plan = json.loads(EXAMPLE.read_text())
    numeric, boolean = plan["checks"]
    numeric.update(
        stat="p95", lower={"inclusive": False, "value": -2.125}, min_samples=41
    )
    boolean.update(expected=False)
    plan["checks"].append(
        {
            "id": "bench.clearance",
            "label": "装配间隙",
            "source": "synthetic",
            "basis": "批准图纸后确认",
            "kind": "unresolved",
        }
    )
    parsed = Sheet(render(plan))
    text = "".join(parsed.text)
    for value in [
        "p95 > -2.125, ≤ 2 deg",
        "nearest-rank p95",
        "Minimum samples · 41",
        "False",
        "Minimum samples · 1",
        "装配间隙",
        "批准图纸后确认",
        "INCONCLUSIVE",
        "Open question / owner",
        quality.plan_digest(plan),
        "Fixture ID / revision",
        "Run ID",
        "Prior record ID for retest",
        "Date, time and offset",
        "Operator",
        "Raw readings in acquisition order",
        "Attachment path or reference",
        "separate release decision",
    ]:
        assert value in text
    for rule in plan["checks"]:
        assert rule["basis"] in text and rule["id"] in text
    assert parsed.tags.count("article") == len(plan["checks"])
    assert "pass" not in text.lower()


@pytest.mark.parametrize(
    "source,badge",
    [
        ("digital-design", "数字设计文件"),
        ("hardware", "实物测量"),
        ("synthetic", "合成示例"),
    ],
)
def test_worksheet_is_static_and_treats_plan_fields_as_text(source, badge):
    plan = json.loads(EXAMPLE.read_text())
    markup = '<img src="https://invalid.example/a" onerror="alert(1)">'
    plan.update(profile=markup, fixture_id=markup)
    for rule in plan["checks"]:
        rule.update(source=source, label=markup, basis=markup)
    html = render(plan)
    doc = Sheet(html)
    assert badge in "".join(doc.text) and markup in "".join(doc.text)
    assert not {"img", "iframe", "a", "script", "link", "form"}.intersection(doc.tags)
    assert not any(name in ("src", "href", "onerror") for name, value in doc.attrs)
    assert markup not in html
    assert "@media print" in html


def test_worksheet_can_be_printed_from_stdout_or_a_new_file(tmp_path, capsys):
    plan = tmp_path / "plan.json"
    data = json.loads(EXAMPLE.read_text())
    data["checks"] = [
        {
            "id": "io.response",
            "kind": "boolean",
            "source": "hardware",
            "label": "Response",
            "basis": "Bench test",
            "expected": True,
            "evidence_pointer": "/responded_by_deadline",
            "evidence_schema": "simtrail.timing-summary/1",
            "observation_ms": 35,
        }
    ]
    plan.write_text(json.dumps(data))
    args = ["intake", "worksheet", "--plan", str(plan)]
    assert cli.main(args) == 0
    html = capsys.readouterr().out
    assert (
        "<!doctype html>" in html
        and "35 ms" in html
        and "simtrail.timing-summary/1" in html
    )
    assert "/responded_by_deadline" in html
    out = tmp_path / "sheet.html"
    assert cli.main(args + ["--out", str(out)]) == 0
    assert out.read_text() == html
    assert cli.main(args + ["--out", str(plan)]) == 2
    assert json.loads(plan.read_text()) == data
    plan.write_text("{}")
    missing = tmp_path / "bad.html"
    assert cli.main(args + ["--out", str(missing)]) == 2
    assert not missing.exists()
