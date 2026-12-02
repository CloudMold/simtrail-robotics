import hashlib
import json
import re

import pytest

from simtrail import dimensional
from simtrail.dimension_form import render

PLAN = {
    "schema": "simtrail.dimensional-plan/1",
    "profile": "fictional-spacer",
    "part_id": "bar",
    "hardware_revision": "demo",
    "side": "center",
    "fixture_id": "jig-A",
    "fixture_revision": "1",
    "instrument_id": "G-1",
    "source": "synthetic",
    "cad": {
        "ref": "reference/bar.stl",
        "sha256": "1" * 64,
        "unit": "mm",
        "axis_scale": {"x": "1", "y": "1", "z": "1"},
    },
    "uncertainty_nm": 1000,
    "axes": [
        {
            "axis": "x",
            "lower_nm": 9000000,
            "upper_nm": 11000000,
            "min_setups": 2,
            "basis": "Fictional approved span",
            "measurement_instruction": "Measure between the two end faces along the jig X arrow.",
        }
    ],
}
REG = {
    "schema": "simtrail.dimensional-registration/1",
    "run_id": "demo-run",
    "unit_id": "demo-assembly",
    "lot_id": "lot-2",
    "piece_id": "bar-20",
    "plan": PLAN,
    "dispatch": None,
    "tolerance_approval": None,
    "calibration": None,
}


def extract(html):
    return json.loads(
        re.search(
            r'<script type="application/json" id="packet">(.*?)</script>',
            html,
            re.DOTALL,
        )[1]
    )


def test_blank_worksheet_pins_exact_registration_and_preserves_measurement_instruction():
    raw = json.dumps(REG, indent=2).encode()
    html = render(raw)
    p = extract(html)
    assert p["registration_sha256"] == hashlib.sha256(raw).hexdigest()
    assert p["template"] == dimensional.template(PLAN)
    assert p["template"]["readings"] == [] and p["template"]["recorded_at"] is None
    assert p["axes"][0]["lower_mm"] == "9" and p["axes"][0]["upper_mm"] == "11"
    assert p["axes"][0]["instruction"] == PLAN["axes"][0]["measurement_instruction"]
    assert 'type="application/json"' in html and "connect-src 'none'" in html
    assert not re.search(r"<(?:script|img|link)\b[^>]*\b(?:src|href)\s*=", html)
    assert "crypto.subtle.digest" in html


def test_unknown_tolerances_remain_blank_and_embedded_fields_are_text():
    reg = json.loads(json.dumps(REG))
    reg["plan"]["axes"][0].update(
        lower_nm=None, upper_nm=None, measurement_instruction="</script><img src=x>"
    )
    html = render(json.dumps(reg).encode())
    p = extract(html)
    assert p["axes"][0]["lower_mm"] is None and p["axes"][0]["upper_mm"] is None
    assert "</script><img" not in html
    assert p["axes"][0]["instruction"] == "</script><img src=x>"
    with pytest.raises(ValueError):
        render(b'{"schema": "unknown"}')
