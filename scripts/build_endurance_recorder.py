"""Package the same recording code as the desktop command for a Python 3.11+ system."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

# Imports required on the capture and interrupted-recovery paths, all standard library.
MODULES = (
    "__init__",
    "recorder_cli",
    "endurance_capture",
    "endurance_evidence",
    "endurance",
    "inspection",
    "intake",
    "intake_store",
    "quality",
    "quality_evidence",
    "quality_readers",
    "reader_batch_evidence",
    "reader_cli",
)


def build(out):
    repo = Path(__file__).resolve().parents[1]
    files = {
        "__main__.py": b"from simtrail.recorder_cli import main\nraise SystemExit(main())\n",
        "LICENSE": (repo / "LICENSE").read_bytes(),
    }
    for name in MODULES:
        path = f"simtrail/{name}.py"
        files[path] = (repo / path).read_bytes()
    with ZipFile(out, "x", compression=ZIP_DEFLATED) as archive:
        for name, data in files.items():
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    build(parser.parse_args().out)
