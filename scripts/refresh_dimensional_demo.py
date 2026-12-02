"""Regenerate the public drawing guide and receiving report from the fictional fixture."""

import argparse
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory

from simtrail.dimension_report import render
from simtrail.intake import read_input


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        run_path(str(repo / "examples/dimensional/generate.py"))["build"](root)
        pages = {
            "index.html": (root / "cad/left-guide.html").read_bytes(),
            "receiving-report.html": render(
                read_input(root / "before/report.json")
            ).encode(),
        }
        target = repo / "simtrail/web/dimensions"
        for name, data in pages.items():
            path = target / name
            if args.verify:
                if not path.is_file() or path.read_bytes() != data:
                    raise SystemExit(f"Dimensional example differs: {name}")
            else:
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)


if __name__ == "__main__":
    main()
