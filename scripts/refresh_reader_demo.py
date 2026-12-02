"""Build or verify the public blind packet and its fictional example report."""

import argparse
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory

from simtrail.intake import read_input
from simtrail.quality_readers import evaluate
from simtrail.reader_report import render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[1]
    output = repository / "simtrail/web/readers"
    generator = run_path(str(repository / "examples/reader-study/generate.py"))
    with TemporaryDirectory() as directory:
        root = Path(directory)
        generator["build"](root)
        reports = [
            read_input(path) for path in sorted((root / "responses").glob("*.json"))
        ]
        result = evaluate(
            read_input(root / "plan.json"), reports, evidence_root=root / "evidence"
        )
        batch_root = root / "batch-example"
        run_path(str(repository / "examples/reader-batch/generate.py"))["build"](
            batch_root
        )
        pages = {
            "batch.html": (batch_root / "p95-overlap/report.html").read_bytes(),
            "index.html": (root / "blind/reader-a-round-1.html").read_bytes(),
            "example-report.html": render(result).encode(),
        }
        for name, data in pages.items():
            path = output / name
            if args.verify:
                if not path.is_file() or path.read_bytes() != data:
                    raise SystemExit(f"Reader demo differs: {name}")
            else:
                output.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)


if __name__ == "__main__":
    main()
