"""Build an offline, editable transcript bound to one prepared weighing worksheet."""

import json
from pathlib import Path
from string import Template
from uuid import UUID

from .quality_evidence import _portable_ref
from .quality_reader_sheet import _content_hash
from .quality_readers import _sha
from .weighing_evidence import validate_registration
from .weighing_report import Page

FORM = "simtrail.weighing-worksheet/1"


def render(registration, prepared_form, *, language="zh"):
    """Return entry.html for an existing prepared acquisition, without generating new IDs."""
    reg = validate_registration(registration)
    page = Page(language)
    f = prepared_form
    if (
        not isinstance(f, dict)
        or f.get("schema") != FORM
        or not _sha(f.get("registration_sha256"))
        or not _portable_ref(f.get("raw_ref"))
    ):
        raise ValueError(
            "Expected the prepared weighing worksheet and its frozen registration pin."
        )
    acquisition = f.get("acquisition_id")
    try:
        uid = UUID(acquisition)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Invalid prepared acquisition ID.") from exc
    if str(uid) != acquisition or uid.version != 4:
        raise ValueError("Invalid prepared acquisition ID.")
    setups = f.get("setups")
    if (
        not isinstance(setups, list)
        or len(setups) != reg["min_setups"]
        or not all(
            isinstance(item, dict)
            and isinstance(item.get("setup_id"), str)
            and item["setup_id"].strip()
            for item in setups
        )
        or len({s["setup_id"].casefold() for s in setups}) != len(setups)
    ):
        raise ValueError(
            "The prepared worksheet must identify each registered placement."
        )
    ids = [s["setup_id"] for s in setups]
    packet = {
        "form": {
            "schema": FORM,
            "registration_sha256": f["registration_sha256"],
            "acquisition_id": acquisition,
            "raw_ref": f["raw_ref"],
        },
        "setup_ids": ids,
        **{
            key: reg[key]
            for key in (
                "unit_id",
                "run_id",
                "fixture_id",
                "fixture_revision",
                "frame_id",
                "source",
            )
        },
        "supports": [
            {"id": s["id"], "expected_instrument": reg["instruments"].get(s["id"])}
            for s in reg["supports"]
        ],
        "language": language,
    }
    templates = Path(__file__).with_name("templates")
    css = (templates / "weighing-entry.css").read_text(encoding="utf-8")
    js = "\n".join(
        (templates / name).read_text(encoding="utf-8")
        for name in ("weighing-entry-data.js", "weighing-entry.js")
    )
    layout = Template((templates / "weighing-entry.html").read_text(encoding="utf-8"))
    data = json.dumps(packet, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return layout.substitute(
        lang=page.tr("zh-CN", "en"),
        title=page.tr("静止称重取数", "Static weighing entry"),
        scale_plot=page.plot(reg["supports"]),
        data=data.replace("<", r"\u003c"),
        script=js,
        style=css,
        script_hash=_content_hash(js),
        style_hash=_content_hash(css),
    )
