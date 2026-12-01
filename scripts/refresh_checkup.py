"""Build the public walkthrough using actual evaluator and local ledger outputs."""

import argparse
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from simtrail.intake import read_input
from simtrail.intake_store import save
from simtrail.inspection import recipe
from simtrail.server import WEB


def build(sample_dir):
    with TemporaryDirectory() as tmp:
        database = Path(tmp) / "example.sqlite3"
        records = {}
        for name in ("faulty", "repaired", "healthy", "incomplete"):
            parent = records["faulty"]["record_id"] if name == "repaired" else None
            action = "Synthetic reset of knee offset, IMU axes and right switch." if parent else None
            records[name] = save(
                database, read_input(sample_dir / f"{name}.json"), against=parent, action_note=action
            )
        cases = []
        for name in ("faulty", "healthy", "incomplete"):
            before = records[name]["report"]
            repaired = records["repaired"] if name == "faulty" else None
            comparison = None
            if repaired:
                comparison = dict(repaired["comparison"])
                # The demonstration projects a temporary ledger into portable
                # reports. Use capture digests for links across regenerations.
                comparison.pop("before_record_id", None)
                comparison["before_input_sha256"] = before["input_sha256"]
                comparison["after_input_sha256"] = repaired["report"]["input_sha256"]
            cases.append(
                {
                    "id": name,
                    "before": before,
                    "after": repaired["report"] if repaired else None,
                    "comparison": comparison,
                    "before_input_url": f"samples/{name}.json",
                    "after_input_url": "samples/repaired.json" if repaired else None,
                }
            )
    return {
        "schema": "simtrail.checkup-demo/1",
        "source": "synthetic",
        "recipe": recipe(),
        "recipe_sha256": cases[0]["before"]["recipe_sha256"],
        "cases": cases,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Check the shipped demonstration without changing it.",
    )
    args = parser.parse_args()
    folder = WEB / "checkup"
    result = build(folder / "samples")
    path = folder / "demo.json"
    if args.verify:
        if result != read_input(path):
            raise SystemExit(
                "The published card differs from the current inspection and retest."
            )
        print("Verified all public checkup cards and the paired retest.")
    else:
        path.write_text(
            json.dumps(
                result, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
            + "\n"
        )
