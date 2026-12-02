"""Compare saved first inspections to independent human decisions within a single pilot lot."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sqlite3
import sys

from .intake import read_input
from .intake_store import show, history


def summarize(db, reference):
    if (
        not isinstance(reference, dict)
        or reference.get("schema") != "simtrail.shadow-reference/1"
    ):
        raise ValueError("Expected a simtrail.shadow-reference/1 manifest.")
    lot = reference.get("lot")
    entries = reference.get("units")
    if (
        not isinstance(lot, str)
        or not lot.strip()
        or not isinstance(entries, list)
        or not entries
    ):
        raise ValueError("A lot identifier and a nonempty list of units are required.")
    seen, counts, seconds, audit_rows = set(), Counter(), [], []
    cohort = None
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("reference") not in (
            "good",
            "defective",
            "unresolved",
        ):
            raise ValueError(
                "Each unit needs a good, defective or unresolved reference decision."
            )
        if not all(
            isinstance(entry.get(k), str) and entry[k].strip()
            for k in ("record_id", "unit_id", "reference_id")
        ):
            raise ValueError(
                "Expected the serial, record ID and independent inspection reference ID."
            )
        record = show(db, entry["record_id"])
        if record["source"] not in ("hardware", "synthetic"):
            raise ValueError(
                "A factory reference requires hardware or explicitly synthetic inspection records."
            )
        serial = record["unit_id"]
        if record["kind"] != "initial" or serial != entry["unit_id"] or serial in seen:
            raise ValueError(
                "Use one matching initial inspection per physical unit. Retests belong in device history."
            )
        for prior in history(db, serial, record["source"]):
            if prior["record_id"] == record["record_id"]:
                break
            if (
                prior["kind"] == "initial"
                and show(db, prior["record_id"])["identity"] == record["identity"]
            ):
                raise ValueError(
                    "Use the earliest initial inspection for this unit and configuration."
                )
        seen.add(serial)
        identity = {k: v for k, v in record["identity"].items() if k != "unit_id"}
        if cohort is None:
            cohort = identity
        if cohort != identity:
            raise ValueError(
                "Split different sources, hardware, firmware, fixtures or recipes into separate cohorts."
            )
        status = record["report"]["status"]
        if status not in ("PASS", "FAIL", "INCONCLUSIVE"):
            raise ValueError("Unrecognized inspection disposition.")
        counts[entry["reference"], status] += 1
        audit_rows.append(
            {
                "unit_id": serial,
                "record_id": record["record_id"],
                "reference_id": entry["reference_id"],
                "reference": entry["reference"],
                "checkup": status,
            }
        )
        if "station_seconds" in entry:
            elapsed = entry["station_seconds"]
            if (
                type(elapsed) not in (int, float)
                or not math.isfinite(elapsed)
                or elapsed <= 0
            ):
                raise ValueError(
                    "station_seconds must be a positive measured duration."
                )
            seconds.append(elapsed)

    matrix = {
        key: {s: counts[key, s] for s in ("PASS", "FAIL", "INCONCLUSIVE")}
        for key in ("good", "defective", "unresolved")
    }

    def rate(n, total):
        return {"count": n, "denominator": total, "rate": n / total if total else None}

    review = sum(row["INCONCLUSIVE"] for row in matrix.values())
    seconds.sort()
    return {
        "schema": "simtrail.shadow-summary/1",
        "lot": lot,
        "cohort": cohort,
        "units": len(seen),
        "matrix": matrix,
        "first_pass": rate(sum(row["PASS"] for row in matrix.values()), len(seen)),
        "bad_units_marked_pass": rate(
            matrix["defective"]["PASS"], sum(matrix["defective"].values())
        ),
        "good_units_marked_fail": rate(
            matrix["good"]["FAIL"], sum(matrix["good"].values())
        ),
        "needs_review": rate(review, len(seen)),
        "unresolved_reference": sum(matrix["unresolved"].values()),
        "station_seconds_p50": (
            seconds[(len(seconds) - 1) // 2] + seconds[len(seconds) // 2]
        )
        / 2
        if seconds
        else None,
        "timed_units": len(seconds),
        "disposition": "shadow_only",
        "reviewed_rows": audit_rows,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("--db", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        result = summarize(args.db, read_input(args.reference))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        print(f"shadow: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
