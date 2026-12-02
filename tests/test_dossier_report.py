from html.parser import HTMLParser

import pytest

from simtrail.dossier_report import render


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.fragments = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        assert not any(attr in ("src", "href", "onclick") for attr, _ in attrs)

    def handle_data(self, text):
        self.fragments.append(text)


def row(key, status, source="hardware", use="required"):
    return {
        "id": key,
        "label": key,
        "status": status,
        "source": source,
        "use": use,
        "owner": "Fixture operator",
        "action": "Repeat acquisition for " + key,
        "reason": "method_pending",
        "stage": "incoming",
        "scope": "unit",
        "pending_reason": None,
        "binding": None,
        "evidence": {},
        "chain": [],
    }


def example():
    passed = row("sensor-check", "PASS")
    failed = row("axis-check", "FAIL")
    failed.update(
        record_id="f" * 64,
        selected_status="FAIL",
        station_status="FAIL",
        reason="selected_check_failed",
        evidence={
            "evidence_ref": "before/raw.json",
            "evidence_sha256": "a" * 64,
            "value_provenance": "matched_attachment_json",
        },
        chain=[
            {
                "record_id": "d" * 64,
                "run_id": "first",
                "captured_at": "2026-01-01T00:00:00Z",
                "kind": "initial",
                "status": "FAIL",
                "station_status": "FAIL",
            },
            {
                "record_id": "f" * 64,
                "run_id": "later",
                "parent_id": "d" * 64,
                "captured_at": "2026-01-02T00:00:00Z",
                "kind": "retest",
                "status": "FAIL",
                "station_status": "FAIL",
                "action_note": "Replaced spacer & remeasured.",
            },
        ],
    )
    return {
        "schema": "simtrail.dossier-report/1",
        "model": "Fictional bench",
        "unit_id": "sample-A",
        "firmware": {"mode": "exact", "value": "fw-a"},
        "configuration": "fixture-variant",
        "hardware_revision": "revision-B",
        "status": "BLOCKED",
        "physical_status": "BLOCKED",
        "plan_sha256": "1" * 64,
        "configuration_sha256": "2" * 64,
        "configuration_requirement_id": "axis-check",
        "by_source": {"hardware": {"PASS": 1, "FAIL": 1, "INCONCLUSIVE": 1}},
        "readiness_reasons": ["required_failure"],
        "requirements": [
            passed,
            row("awaiting-part", "INCONCLUSIVE"),
            failed,
            row("digital-required", "INCONCLUSIVE", "digital-design"),
            row("sim-ref", "FAIL", "synthetic", "reference"),
        ],
    }


@pytest.mark.parametrize(
    "lang,labels",
    [
        (
            "zh",
            [
                "暂缓交审 · 已有异常",
                "数字设计必检项",
                "合成演练旁证",
                "实物必检项已核实符合",
                "读数已与原始 JSON",
            ],
        ),
        (
            "en",
            [
                "Blocked by a failed check",
                "Required design checks",
                "Supporting synthetic evidence",
                "Hardware checks verified and passed",
                "Readings matched to the bound field",
            ],
        ),
    ],
)
def test_offline_review_preserves_history_and_physical_coverage(lang, labels):
    report = example()
    html = render(report, language=lang)
    parsed = Page(html)
    assert not {"script", "iframe", "img", "form", "link"}.intersection(parsed.tags)
    text = "".join(parsed.fragments)
    for literal in [
        *labels,
        "sample-A",
        "revision-B",
        "fw-a",
        "1 / 3",
        "before/raw.json",
        "a" * 64,
        "f" * 64,
        "d" * 64,
        "Replaced spacer & remeasured.",
        "Repeat acquisition for awaiting-part",
        "2" * 64,
    ]:
        assert literal in text
    assert (
        text.index("axis-check")
        < text.index("awaiting-part")
        < text.index("sensor-check")
    )
    assert text.index("first") < text.index("later")
    assert "@media print" in html and "default-src 'none'" in html


def test_report_strings_are_text_and_unexpected_local_paths_are_never_linked():
    report = example()
    check = report["requirements"][2]
    check["label"] = '<img src="http://example.invalid/">'
    check["evidence"]["evidence_ref"] = "/private/local/path/file.bin"
    html = render(report)
    page = Page(html)
    assert "img" not in page.tags and check["label"] in "".join(page.fragments)
    assert check["evidence"]["evidence_ref"] not in html
    for kwargs in [({"schema": "wrong"}, {}), (report, {"language": "unsupported"})]:
        with pytest.raises(ValueError):
            render(kwargs[0], **kwargs[1])


def test_documented_installed_piece_and_human_review_are_explicit():
    report = example()
    report["requirements"] = [row("installed-config", "PASS")]
    report["status"] = report["physical_status"] = "READY_FOR_HUMAN_REVIEW"
    report["readiness_reasons"] = ["human_review_required"]
    report["by_source"]["hardware"] = {"PASS": 1, "FAIL": 0, "INCONCLUSIVE": 0}
    part = {
        "part_id": "fixture-arm",
        "piece_id": "tag-7",
        "lot_id": "lot-a",
        "side": "left",
    }
    report["requirements"][0]["evidence"] = {
        "value_provenance": "matched_attachment_json",
        "as_built": {
            "status": "PASS",
            "reason": "documented_slots_match",
            "slots": [
                {
                    "slot_id": "slot-west",
                    "expected": part,
                    "observed": part,
                    "status": "PASS",
                    "installed_photo": {"ref": "images/west.png", "sha256": "b" * 64},
                    "issues": [],
                }
            ],
        },
    }
    page = Page(render(report, language="en"))
    text = "".join(page.fragments)
    assert "Ready for human review" in text and "review and sign" in text
    assert "slot-west" in text and "tag-7 → tag-7" in text and "images/west.png" in text
    assert "b" * 64 in text and "release approved" not in text.lower()


def test_zero_registered_physical_items_do_not_display_zero_over_zero():
    report = example()
    report["requirements"] = [row("math-check", "FAIL", "synthetic", "required")]
    report["by_source"]["hardware"] = {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0}
    report["physical_status"] = "HOLD"
    text = "".join(Page(render(report)).fragments)
    assert "0 / 0" not in text and "设计或合成必检出现异常" in text
    assert "合成演练必检项" in text
