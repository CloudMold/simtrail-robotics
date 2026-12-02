"""Bind a saved local browser worksheet to exactly one weighing acquisition."""

from .quality_evidence import _portable_ref

SCHEMA = "simtrail.weighing-entry/1"
FORM_FIELDS = {
    "schema",
    "registration_sha256",
    "acquisition_id",
    "operator_id",
    "recorded_at",
    "recording_method",
    "format",
    "raw_ref",
    "setups",
}
ATTACHMENTS = ("placement", "conditions", "footprint")


def verify_issued_worksheet(issued, returned, *, expected_setups):
    """Compare the preserved blank worksheet to an already validated returned form."""
    ids = [s["setup_id"] for s in returned["setups"]]
    blank = {
        **{
            k: returned[k]
            for k in ("schema", "registration_sha256", "acquisition_id", "raw_ref")
        },
        "format": "csv",
        "operator_id": None,
        "recorded_at": None,
        "recording_method": None,
        "setups": [
            {"setup_id": sid, **{k + "_ref": None for k in ATTACHMENTS}} for sid in ids
        ],
    }
    if len(ids) != expected_setups or issued != blank:
        raise ValueError(
            "The retained blank worksheet does not match this returned acquisition and ordered setups."
        )


def entry_rows(entry, reg, *, pin, capture=None):
    from .weighing_evidence import CSV_FIELDS, PHASES

    if (
        not isinstance(entry, dict)
        or set(entry) != {"schema", "worksheet", "readings"}
        or entry["schema"] != SCHEMA
    ):
        raise ValueError("Expected a saved weighing-entry file.")
    form = entry["worksheet"]
    if (
        not isinstance(form, dict)
        or set(form) != FORM_FIELDS
        or form["schema"] != "simtrail.weighing-worksheet/1"
        or form["registration_sha256"] != pin
        or form["recording_method"] != "operator_transcription"
        or form["format"] != "json"
        or not _portable_ref(form["raw_ref"])
        or not isinstance(form["setups"], list)
        or not 1 <= len(form["setups"]) <= 32
    ):
        raise ValueError(
            "The returned entry does not match the frozen registration and worksheet."
        )
    setups = {}
    for item in form["setups"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"setup_id", *(k + "_ref" for k in ATTACHMENTS)}
            or not isinstance(item["setup_id"], str)
            or not item["setup_id"].strip()
            or item["setup_id"] in setups
        ):
            raise ValueError("Unknown or repeated placement in the returned worksheet.")
        if any(
            item[k + "_ref"] is not None and not _portable_ref(item[k + "_ref"])
            for k in ATTACHMENTS
        ):
            raise ValueError("Use relative attachment paths in the returned worksheet.")
        setups[item["setup_id"]] = item
    if capture is not None:
        if any(
            form[k] != capture[k]
            for k in (
                "acquisition_id",
                "operator_id",
                "recorded_at",
                "recording_method",
                "registration_sha256",
            )
        ) or [s["setup_id"] for s in capture["setups"]] != list(setups):
            raise ValueError(
                "The acquisition metadata differs from the operator's returned file."
            )
        for s in capture["setups"]:
            if any(
                setups[s["setup_id"]][k + "_ref"] != (s[k]["ref"] if s[k] else None)
                for k in ATTACHMENTS
            ):
                raise ValueError(
                    "The attachment location differs from the operator's returned file."
                )
    remaining = {
        (s, phase, c["id"]) for s in setups for phase in PHASES for c in reg["supports"]
    }
    rows = entry["readings"]
    if not isinstance(rows, list) or len(rows) != len(remaining):
        raise ValueError("Leave unmeasured cells blank; retain all planned rows.")
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(CSV_FIELDS):
            raise ValueError("Malformed reading in the operator entry.")
        if (
            row["acquisition_id"] != form["acquisition_id"]
            or row["unit_id"] != reg["unit_id"]
            or row["run_id"] != reg["run_id"]
        ):
            raise ValueError("Reading belongs to a different acquisition, unit or run.")
        key = (row["setup_id"], row["phase"], row["support_id"])
        if not all(isinstance(v, str) for v in key) or key not in remaining:
            raise ValueError("Unknown or duplicated placement, phase or support.")
        remaining.remove(key)
    return rows
