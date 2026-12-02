import hashlib
import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from simtrail import weighing_evidence
from simtrail.weighing_report import render, worksheet

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/static-weighing"


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.editable = []
        self.forms = []
        self.text = []
        self.feed(html)

    def handle_data(self, s):
        self.text.append(s)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        properties = dict(attrs)
        assert not {"src", "onload", "onclick", "href"}.intersection(properties)
        if "contenteditable" in properties:
            self.editable.append((tag, properties["contenteditable"]))


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    output = tmp_path_factory.mktemp("weighing-example") / "runs"
    result = subprocess.run(
        [sys.executable, str(EXAMPLE / "generate.py"), str(output)],
        check=True,
        text=True,
        capture_output=True,
    )
    assert json.loads(result.stdout) == {
        "centered": "PASS",
        "offset": "FAIL",
        "incomplete": "INCONCLUSIVE",
    }
    return output


def test_equal_net_load_different_load_distribution_and_repeated_placements(fixture):
    for name in ("centered", "offset", "incomplete"):
        p = fixture / name

        def sha(ref, folder=p):
            return hashlib.sha256((folder / ref).read_bytes()).hexdigest()

        r = weighing_evidence.replay_weighing(
            "index.json",
            expected_index_sha256=sha("index.json"),
            expected_registration_sha256=sha("registration.json"),
            evidence_root=p,
        )
        assert (
            r == json.loads((p / "report.json").read_text())
            and r["physical_status"] == "INCONCLUSIVE"
        )
        assert len(r["setups"]) == 2
        first = r["setups"][0]["report"]
        last = r["setups"][1]["report"]
        assert first["mass"]["value_mg"] == last["mass"]["value_mg"] == 720000
        assert first["projection"]["x_um"] == (13000 if name == "offset" else -2000)
        assert first["projection"]["y_um"] == 4000
        assert r["setups"][1]["setup_id"] != r["setups"][0]["setup_id"]
        assert len(set(r["placement_pixel_sha256s"])) == 2
        if name == "incomplete":
            assert (
                last["mass"]["interval_mg"] is None
                and last["supports"][-1]["zero_after_mg"] is None
            )
            assert r["status"] == "INCONCLUSIVE"
        else:
            assert first["mass"]["interval_mg"] == [715200, 724800]
    assert (fixture / "example.html").read_bytes() == (
        EXAMPLE / "example.html"
    ).read_bytes()


def test_working_sheet_has_empty_readings_and_plot_keeps_independent_footprint(fixture):
    folder = fixture / "centered"
    raw = (folder / "registration.json").read_bytes()
    form = worksheet(raw)
    parsed = Page(form)
    assert not {"script", "iframe", "link", "img", "form"}.intersection(parsed.tags)
    assert 'class="foot"' not in form and 'class="cop"' not in form
    assert form.count('class="sensor"') == 4
    assert sum(tag == "td" for tag, _ in parsed.editable) == 24
    assert hashlib.sha256(raw).hexdigest() in form
    report = json.loads((folder / "report.json").read_text())
    zh = render(report)
    en = render(report, language="en")
    for html in (zh, en):
        doc = Page(html)
        for marker in (
            'class="foot"',
            'class="sensor"',
            'class="cop"',
            'class="range"',
        ):
            assert marker in html
        assert len(doc.editable) == 0 and "@media print" in html
    assert "未观测质心高度" in zh and "does not measure centre-of-mass height" in en
    assert "715.2 … 724.8" in zh
    report["setups"][0]["report"]["footprint"]["frame_id"] = "other"
    assert render(report).count('class="foot"') == 1
    report["unit_id"] = '<img src="x">'
    assert "img" not in Page(render(report)).tags
    with pytest.raises(ValueError):
        render({"schema": "other"})


def test_pending_receipt_has_no_fictitious_projection_and_cad_is_a_reference(fixture):
    root = fixture / "centered"
    pin = hashlib.sha256((root / "registration.json").read_bytes()).hexdigest()
    _, pending = weighing_evidence.build_weighing(
        "registration.json",
        None,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id="synthetic-centered",
    )
    html = render(pending)
    assert pending["status"] == "INCONCLUSIVE" and "尚无可核对的摆位实测" in html
    assert 'class="cop"' not in html and 'class="range"' not in html

    report = json.loads((root / "report.json").read_text())
    item = report["setups"][0]["report"]["footprint"]
    item.update(kind="cad-reference", verified=False, observation_verified=False)
    html = render(report)
    assert 'class="foot reference"' in html and "CAD 参考轮廓" in html


def test_import_shortfall_locates_source_line_and_missing_scale():
    from simtrail.weighing_report import Page as ReportPage
    from simtrail.weighing_report import _instrument_import

    item = {
        "source": {"ref": "received/logger.csv"},
        "mapping": {"ref": "scale-map.json"},
        "status": "VERIFIED",
        "coverage": {
            "source_records": 23,
            "matched": 22,
            "expected": 24,
            "duplicates": [],
            "incomplete": [],
            "missing": [
                {"setup_id": "second", "phase": "zero_after", "support_id": "NW"}
            ],
        },
        "diagnostics": [
            {"source_row": 17, "field": "t_ns", "code": "missing_source_value"}
        ],
        "diagnostics_truncated": False,
    }
    text = " ".join(Page(_instrument_import(ReportPage("zh"), item)).text)
    for word in (
        "received/logger.csv",
        "22 / 24",
        "17",
        "原格为空",
        "zero_after",
        "NW",
    ):
        assert word in text
    item["status"] = "UNVERIFIED"
    text = " ".join(Page(_instrument_import(ReportPage("zh"), item)).text)
    assert "未能用原件复算" in text and "22 / 24" not in text
