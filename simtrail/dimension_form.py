"""A standalone operator worksheet for one preidentified physical piece."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from string import Template

from . import dimensional, dimensional_evidence
from .intake import parse_input
from .quality_reader_sheet import _content_hash


def _millimetres(nanometres):
    return (
        None
        if nanometres is None
        else format(Decimal(nanometres).scaleb(-6).normalize(), "f")
    )


def render(registration_bytes):
    """Render a blank local collection form bound to the exact registration bytes."""
    reg = dimensional_evidence.validate_registration(parse_input(registration_bytes))
    plan = reg["plan"]
    packet = {
        "registration_sha256": hashlib.sha256(registration_bytes).hexdigest(),
        **{k: reg[k] for k in ("unit_id", "piece_id", "lot_id", "run_id")},
        "template": dimensional.template(plan),
        "cad_ref": plan["cad"]["ref"],
        "instrument_id": plan["instrument_id"],
        "axes": [
            {
                "axis": a["axis"],
                "basis": a["basis"],
                "instruction": a.get("measurement_instruction"),
                "min_setups": a["min_setups"],
                "lower_mm": _millimetres(a["lower_nm"]),
                "upper_mm": _millimetres(a["upper_nm"]),
            }
            for a in plan["axes"]
        ],
    }
    templates = Path(__file__).with_name("templates")
    css = (templates / "dimension-form.css").read_text("utf-8")
    js = (templates / "dimension-form.js").read_text("utf-8")
    data = json.dumps(packet, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return Template((templates / "dimension-form.html").read_text("utf-8")).substitute(
        packet=data.replace("<", r"\u003c"),
        script=js,
        style=css,
        script_hash=_content_hash(js),
        style_hash=_content_hash(css),
    )
