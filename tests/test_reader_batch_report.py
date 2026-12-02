"""End-to-end public batch examples and offline report boundaries."""

import hashlib
import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from simtrail.reader_batch_report import render

EXAMPLE = (
    Path(__file__).resolve().parents[1] / "examples" / "reader-batch" / "generate.py"
)


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.text = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)

    def handle_data(self, data):
        self.text.append(data)


@pytest.fixture(scope="module")
def scenarios(tmp_path_factory):
    folder = tmp_path_factory.mktemp("batch-report") / "fixtures"
    result = subprocess.run(
        [sys.executable, str(EXAMPLE), str(folder)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == json.loads(
        (folder / "summary.json").read_text()
    )
    return folder


def test_twenty_scheduled_trials_have_eighty_readings_and_distinct_ranks(scenarios):
    read = lambda name: json.loads((scenarios / name / "report.json").read_text())
    p90, p95 = read("p90-complete"), read("p95-overlap")
    assert p90["eligible_trials"] == p95["expected_trials"] == 20
    assert sum(row["scored_reads"] for row in p90["trials"]) == 80
    assert (p90["rank"], p95["rank"]) == (18, 19)
    assert p90["frame"]["upper_ns"] == 50_000_000
    assert p90["adjusted"]["upper_ns"] == 52_000_000
    assert p90["adjusted"]["status"] == "PASS"
    assert p95["frame"]["lower_ns"] == 60_000_000
    assert p95["frame"]["upper_ns"] == 80_000_000
    assert p95["adjusted"]["status"] == "INCONCLUSIVE"
    assert p90["physical"]["status"] == p95["physical"]["status"] == "INCONCLUSIVE"
    assert read("p90-unbounded")["adjusted"]["status"] == "INCONCLUSIVE"
    missing = read("p90-missing")
    assert (missing["eligible_trials"], missing["expected_trials"]) == (19, 20)
    assert missing["status"] == "INCONCLUSIVE"
    assert any(
        row["case_id"] == "trial-20" and row["reason"] == "missing_trial"
        for row in missing["trials"]
    )
    for name, literals in [
        (
            "p90-complete",
            ["80 / 80", "20 / 20", "18 / 20", "28 – 52", "Synthetic replay"],
        ),
        ("p95-overlap", ["19 / 20", "60 – 80", "trial-19", "Frame interval crosses"]),
        ("p90-missing", ["19 / 20", "trial-20", "Acquisition missing"]),
        ("p90-unbounded", ["未知 / Unknown", "timing error bound is missing"]),
    ]:
        directory = scenarios / name
        registration = (directory / "registration.json").read_bytes()
        assert (
            hashlib.sha256(registration).hexdigest()
            == (directory / "registration.sha256").read_text().strip()
        )
        page = Page((directory / "report.html").read_text())
        text = "".join(page.text)
        assert all(s in text for s in literals)
        if name != "p90-missing":
            assert "Frame lower bound exceeds the deadline" in text
        assert not set(page.tags).intersection(
            {"script", "iframe", "link", "img", "form"}
        )


def test_render_escapes_identity_and_reports_coverage(scenarios):
    report = json.loads((scenarios / "p90-missing/report.json").read_text())
    report["unit_id"] = '</p><img src="external"/>'
    html = render(report)
    assert report["unit_id"] not in html
    page = Page(html)
    assert "img" not in page.tags
    assert report["unit_id"] in "".join(page.text)
    with pytest.raises(ValueError):
        render({"schema": "other"})
