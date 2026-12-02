"""Prepared page identity, offline integrity, and the browser's saved-entry contract."""

import base64
import hashlib
import json
import re
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
from test_weighing_evidence import make_station

from simtrail.cli import main
from simtrail.weighing_entry import render

DATA_JS = (
    Path(__file__).resolve().parents[1] / "simtrail/templates/weighing-entry-data.js"
)


def packet(html):
    return json.loads(
        re.search(
            r'<script type="application/json" id="packet">(.*?)</script>',
            html,
            re.DOTALL,
        )[1]
    )


@pytest.fixture
def prepared(tmp_path):
    reg, pin, _ = make_station(tmp_path, source="synthetic")
    dest = tmp_path / "capture"
    assert (
        main(
            [
                "weighing",
                "prepare",
                "--registration",
                str(tmp_path / "reg-r1.json"),
                "--expect-registration-sha256",
                pin,
                "--evidence-root",
                str(tmp_path),
                "--out",
                str(dest),
            ]
        )
        == 0
    )
    return (
        reg,
        json.loads((dest / "worksheet.json").read_text()),
        (dest / "entry.html").read_text(),
    )


def test_offline_page_is_bound_to_prepare_and_has_no_measurement_defaults(prepared):
    reg, f, html = prepared
    p = packet(html)
    assert p["form"] == {
        k: f[k] for k in ("schema", "registration_sha256", "acquisition_id", "raw_ref")
    }
    assert p["setup_ids"] == [s["setup_id"] for s in f["setups"]]
    assert p["supports"] == [
        {"id": s["id"], "expected_instrument": reg["instruments"][s["id"]]}
        for s in reg["supports"]
    ]
    assert "readings" not in p and "recorded_at" not in p and "operator_id" not in p
    assert "connect-src 'none'" in html and "@media print" in html
    for tag in ("script", "style"):
        body = re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1]
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{digest}'" in html
    assert not re.search(r"<(?:img|script|iframe|link)\b[^>]*\b(?:src|href)\s*=", html)
    unsafe = '</script><img src="https://example.invalid">'
    other = {**reg, "frame_id": unsafe}
    safe = render(other, f, language="en")
    assert unsafe not in safe and packet(safe)["frame_id"] == unsafe
    assert '<html lang="en">' in safe
    with pytest.raises(ValueError):
        render(reg, {**f, "acquisition_id": "invalid"})
    with pytest.raises(ValueError):
        render(reg, {**f, "setups": [f["setups"][0], f["setups"][0]]})


@pytest.mark.skipif(
    shutil.which("node") is None,
    reason="Node is needed to run the browser's pure validation functions.",
)
def test_actual_browser_validator_keeps_missing_values_and_rejects_foreign_or_ambiguous_drafts(
    prepared,
):
    reg, form, html = prepared
    p = packet(html)
    f = {
        **form,
        "format": "json",
        "operator_id": "operator A",
        "recorded_at": "2026-02-04T10:00:00+08:00",
        "recording_method": "operator_transcription",
    }
    rows = [
        {
            "acquisition_id": form["acquisition_id"],
            "unit_id": reg["unit_id"],
            "run_id": reg["run_id"],
            "setup_id": sid,
            "phase": phase,
            "support_id": support["id"],
            "t_ns": None,
            "instrument_id": None,
            "unit": None,
            "value": None,
        }
        for sid in p["setup_ids"]
        for phase in ("tare", "loaded", "zero_after")
        for support in p["supports"]
    ]
    rows[0].update(
        t_ns="9007199254740993",
        value="6.400",
        unit="g",
        instrument_id="observed instrument",
    )
    base = {"schema": "simtrail.weighing-entry/1", "worksheet": f, "readings": rows}
    good = json.dumps(base, separators=(",", ":"))
    draft = deepcopy(base)
    draft["worksheet"].update(operator_id=None, recorded_at=None)
    reordered = deepcopy(base)
    reordered["readings"].reverse()
    bad = []
    for key, value in (
        ("raw_ref", "other/readings.csv"),
        ("registration_sha256", "0" * 64),
        ("acquisition_id", "other"),
        ("recording_method", "instrument_export"),
        ("recorded_at", "2026-02-30T12:00:00Z"),
    ):
        changed = deepcopy(base)
        changed["worksheet"][key] = value
        bad.append(json.dumps(changed))
    for key, value in (
        ("t_ns", 9007199254740993),
        ("t_ns", "9223372036854775808"),
        ("phase", "new_phase"),
        ("support_id", "other support"),
        ("value", "not observed"),
    ):
        changed = deepcopy(base)
        changed["readings"][0][key] = value
        bad.append(json.dumps(changed))
    duplicate = deepcopy(base)
    duplicate["readings"][1] = duplicate["readings"][0]
    foreign = deepcopy(base)
    foreign["worksheet"]["setups"][0]["footprint_ref"] = "../elsewhere.json"
    bad.extend(
        [
            json.dumps(duplicate),
            json.dumps(foreign),
            good.replace('"value":null', '"value":"2","value":null', 1),
        ]
    )
    js = r"""
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const api=vm.runInNewContext(fs.readFileSync(process.argv[1],"utf8")+"\n({parseDraft,validate})");
const t=(zh,en)=>en;
function read(raw){const value=api.parseDraft(raw,t);api.validate(value,input.packet,t);return value}
for(const raw of input.accept){assert.equal(JSON.stringify(read(raw)),JSON.stringify(JSON.parse(raw)))}
for(const raw of input.reject){assert.throws(()=>read(raw))}
"""
    subprocess.run(
        ["node", "-e", js, str(DATA_JS)],
        input=json.dumps(
            {
                "packet": p,
                "accept": [good, json.dumps(draft), json.dumps(reordered)],
                "reject": bad,
            }
        ),
        text=True,
        capture_output=True,
        check=True,
    )
