"""Pin a local attachment or publish a content-addressed station receipt index."""

import hashlib

from .quality_evidence import _portable_ref, _read_attachment
from .reader_cli import _json, _write_new


def link_file(root, ref):
    if not _portable_ref(ref):
        raise ValueError(
            "Attachments must use portable paths relative to the evidence root."
        )
    digest, _, error = _read_attachment(root.resolve(strict=True), ref, False)
    if error:
        raise ValueError(f"Unable to hash {ref}: {error}")
    return {"ref": ref, "sha256": digest}


def save_index(root, index, *, prefix):
    # The original source registration and acquisition remain in their chosen locations.
    content = _json(index)
    digest = hashlib.sha256(content.encode()).hexdigest()
    ref = f"{prefix}-index-{digest}.json"
    out = root / ref
    try:
        _write_new(out, content)
    except FileExistsError:
        if link_file(root, ref)["sha256"] != digest:
            raise ValueError(
                "An existing receipt index failed its integrity check."
            ) from None
    return {"ref": ref, "sha256": digest}
