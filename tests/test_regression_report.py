import json
from html.parser import HTMLParser

from simtrail.report import write_report


class ReportData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.inside = dict(attrs).get("id") == "comparison-data"

    def handle_endtag(self, tag):
        if tag == "script":
            self.inside = False

    def handle_data(self, text):
        if self.inside:
            self.chunks.append(text)


def test_report_embeds_comparison_and_track_samples_without_interpreting_labels(tmp_path):
    frames = [{"t": 0, "x": -1, "y": 0, "joints_rad": [0.1] * 12}]
    intervention = {"t": 1.5, "end_t": 1.8, "outcome": "rejoined"}
    run = {"world": {"bounds": [-2, -2, 2, 2]}, "frames": frames, "tracking": {"events": [intervention]}}
    replay = tmp_path / "trial.json"
    replay.write_text(json.dumps(run))
    side = {"record": replay.name, "planner": "external:my-planner", "planner_source": {"revision": "rev-01"}}
    label = "A </script><b> B"
    report = {"cases": [{"baseline": side, "candidate": side, "reasons": [label]}]}
    write_report(tmp_path, report)

    html = (tmp_path / "index.html").read_text()
    assert label not in html
    parser = ReportData()
    parser.feed(html)
    case, = json.loads("".join(parser.chunks))["cases"]
    assert case["reasons"] == [label]
    assert case["baseline"]["trace"] == [[0, -1, 0]]
    assert case["candidate"]["interventions"] == [intervention]
    assert case["candidate"]["planner_source"] == {"revision": "rev-01"}
    assert "joints_rad" not in case["candidate"]
