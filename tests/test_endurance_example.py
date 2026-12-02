import hashlib
import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from simtrail.endurance_report import render

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/endurance"


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.fragments = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        assert "src" not in dict(attrs)

    def handle_data(self, text):
        self.fragments.append(text)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("endurance") / "fixture"
    subprocess.run(
        [sys.executable, str(EXAMPLE / "generate.py"), str(folder)],
        capture_output=True,
        check=True,
    )
    return folder


def test_nonzero_baseline_is_not_an_event_and_a_gap_does_not_pass(demo):
    from simtrail.endurance_evidence import replay_endurance

    reports = {}
    for name in ("complete", "gap", "increment"):
        root = demo / name
        sha = lambda ref, root=root: hashlib.sha256(
            (root / ref).read_bytes()
        ).hexdigest()
        actual = replay_endurance(
            "index.json",
            expected_index_sha256=sha("index.json"),
            expected_registration_sha256=sha("registration.json"),
            evidence_root=root,
        )
        assert actual == json.loads((root / "report.json").read_text())
        assert actual["physical_status"] == "INCONCLUSIVE"
        reports[name] = actual
        counter = next(row for row in actual["channels"] if row["id"] == "rejects")
        assert counter["first_value"] == 13
    assert len({(r["start_ns"], r["end_ns"]) for r in reports.values()}) == 1
    assert [reports[n]["status"] for n in ("complete", "gap", "increment")] == [
        "PASS",
        "INCONCLUSIVE",
        "FAIL",
    ]
    assert reports["complete"]["coverage"]["covered_ns"] == 24_000_000_000
    assert reports["gap"]["coverage"]["covered_ns"] == 12_000_000_000
    base = reports["gap"]["start_ns"]
    assert [base + 4_000_000_000, base + 16_000_000_000] in reports["gap"]["coverage"][
        "gaps"
    ]
    rise = next(c for c in reports["increment"]["channels"] if c["id"] == "rejects")
    assert any(
        e["start_ns"] == base + 8_000_000_000
        and e["end_ns"] == base + 12_000_000_000
        and e["value"] == 2
        for e in rise["events"]
    )
    assert (demo / "example.html").read_bytes() == (
        EXAMPLE / "example.html"
    ).read_bytes()


def test_printable_channels_show_ranges_and_escape_original_fields(demo):
    report = json.loads((demo / "increment/report.json").read_text())
    report["channels"][0]["definition"] = '<img src="https://example.invalid">'
    for lang, notes in [
        ("zh", ["8 – 12 s", "13 / 15", "两次采样之间", "计数起点"]),
        ("en", ["8 – 12 s", "13 / 15", "between samples", "baseline"]),
    ]:
        html = render(report, language=lang)
        page = Page(html)
        text = "".join(page.fragments)
        assert not {"script", "iframe", "link", "form", "img"}.intersection(page.tags)
        assert (
            all(n in text for n in notes)
            and report["channels"][0]["definition"] in text
        )
        assert "@media print" in html
    with pytest.raises(ValueError):
        render({"schema": "other"})


def test_missing_capture_does_not_turn_into_a_zero_gap_claim(demo):
    from simtrail.endurance_evidence import build_endurance

    root = demo / "complete"
    pin = hashlib.sha256((root / "registration.json").read_bytes()).hexdigest()
    _, report = build_endurance(
        "registration.json",
        None,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id="fictional-complete",
    )
    html = render(report, language="en")
    assert report["status"] == "INCONCLUSIVE"
    assert (
        "Time bounds unavailable" in html
        and "Unknown</strong><span>Uncovered intervals" in html
    )
    assert "<svg" not in html
