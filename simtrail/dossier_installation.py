"""Prepare installation observations without copying expected part IDs into observed fields."""

from . import as_built
from .intake import parse_input
from .local_receipt import link_file
from .reader_batch_evidence import _read, _root


def worksheet(config_ref, *, evidence_root, expected_config_sha256, source):
    root = _root(evidence_root)
    link, raw = _read(root, config_ref, expected_config_sha256)
    config = as_built.validate_config(parse_input(raw))
    return {
        "schema": "simtrail.installation-worksheet/1",
        **{k: config[k] for k in as_built.ASSEMBLY},
        "configuration_document": link,
        **(
            {"installed_software": None}
            if "software_release_identity_sha256" in config
            else {}
        ),
        "source": source,
        **dict.fromkeys(
            (
                "unit_id",
                "firmware",
                "run_id",
                "recorded_at",
                "operator_id",
                "assembly_label",
            )
        ),
        "inspection_complete": False,
        "placements": [
            {
                "slot_id": s["slot_id"],
                **dict.fromkeys(
                    ("part_id", "side", "piece_id", "lot_id", "installed_photo")
                ),
            }
            for s in config["slots"]
        ],
    }


def _photo(root, obj):
    if obj is None:
        return None
    if isinstance(obj, str):
        return link_file(root, obj)
    if isinstance(obj, dict) and set(obj) == {"ref", "region"}:
        region = obj["region"]
        if (
            not isinstance(region, list)
            or len(region) != 4
            or not all(type(x) is int for x in region)
            or min(region[:2]) < 0
            or min(region[2:]) <= 0
        ):
            raise ValueError(
                "Supply a pixel region [x, y, width, height] with positive size."
            )
        return {**link_file(root, obj["ref"]), "region": region}
    raise ValueError("Use a relative photo path, a path plus pixel region, or null.")


def installation(draft, *, evidence_root, expected_config_sha256):
    root = _root(evidence_root)
    if (
        not isinstance(draft, dict)
        or draft.get("schema") != "simtrail.installation-worksheet/1"
    ):
        raise ValueError("Use a generated installation worksheet.")
    link = draft.get("configuration_document")
    if (
        not isinstance(link, dict)
        or set(link) != {"ref", "sha256"}
        or link["sha256"] != expected_config_sha256
    ):
        raise ValueError(
            "Worksheet does not bind the independently selected configuration."
        )
    _, raw = _read(root, link["ref"], expected_config_sha256)
    config = as_built.validate_config(parse_input(raw))
    if any(config[k] != draft.get(k) for k in as_built.ASSEMBLY):
        raise ValueError("Worksheet model, hardware revision or configuration changed.")
    doc = {**draft, "schema": as_built.INSTALLATION}
    as_built._validate_record(doc)
    if isinstance(doc.get("installed_software"), str):
        doc["installed_software"] = link_file(root, doc["installed_software"])
    doc["assembly_label"] = _photo(root, doc["assembly_label"])
    doc["placements"] = [
        {**row, "installed_photo": _photo(root, row["installed_photo"])}
        for row in doc["placements"]
    ]
    return doc
