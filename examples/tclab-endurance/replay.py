"""Replay a pinned, publisher-reported thermal experiment through the endurance evaluator."""

import argparse
import csv
import hashlib
import io
import json
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from simtrail import endurance

REVISION = "f36e65a70dd7122d1829883899e40e56bf6c4279"
UPSTREAM = f"https://github.com/APMonitor/arduino/blob/{REVISION}"
REL = "2_Regression/2nd_order_MIMO/GEKKO/data.txt"
RAW = f"https://raw.githubusercontent.com/APMonitor/arduino/{REVISION}/{REL}"
SHA256 = "60d009e96a592c3379cf2808cc06180ff517fd28b133eea9edf7038ce2d76b01"
SOURCE_SIZE = 25_186
TIME = "Time (sec)"
COLUMNS = [TIME, "Heater 1", "Heater 2", "Temperature 1", "Temperature 2"]
GAP_NS = 4_000_000_000
SCENARIOS = ("published", "removed-middle", "truncated")
CHANNELS = ("t1", "t2")


def converted(value, multiplier):
    return int(
        (Decimal(value) * multiplier).to_integral_value(rounding=ROUND_HALF_EVEN)
    )


def input_rows(raw):
    if len(raw) != SOURCE_SIZE or hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Source bytes differ from the pinned TCLab CSV.")
    reader = csv.reader(io.StringIO(raw.decode("ascii")), skipinitialspace=True)
    if next(reader) != COLUMNS:
        raise ValueError("Unexpected source columns.")
    rows = []
    for seq, row in enumerate(reader):
        if len(row) != len(COLUMNS):
            raise ValueError("Invalid source row.")
        t_ns = converted(row[0], 1_000_000_000)
        if rows and t_ns <= rows[-1]["t_ns"]:
            raise ValueError("Published elapsed time did not increase.")
        rows.append(
            {
                "seq": seq,
                "t_ns": t_ns,
                "boot_id": None,
                "dropped_total": None,
                "conditions": dict.fromkeys(
                    ("workload_id", "power_id", "environment_id")
                ),
                "channels": {
                    key: {
                        "valid": True,
                        "value": converted(row[col], 1000),
                        "epoch": None,
                    }
                    for key, col in zip(CHANNELS, (3, 4), strict=True)
                },
            }
        )
    return rows


def registration(scenario, span):
    return {
        "schema": "simtrail.endurance-registration/1",
        "source": "hardware" if scenario == "published" else "synthetic",
        "profile": "tclab-published-file-replay",
        "model": "TCLab (publisher description)",
        "unit_id": None,
        "run_id": "local-archive-" + scenario,
        "hardware_revision": None,
        "firmware": None,
        "fixture_id": None,
        "fixture_revision": None,
        "configuration": "offline replay of two published temperature columns",
        "clock_id": "publisher-host-elapsed-seconds",
        "workload_id": "upstream-step-test",
        "power_id": "unreported-in-source",
        "environment_id": "unreported-in-source",
        "duration_ns": span,
        "max_gap_ns": GAP_NS,
        "channels": [
            {
                "id": key,
                "kind": "gauge",
                "quantity": "temperature",
                "unit": "mdegC",
                "method": "published_temperature_column",
                "definition": f"Temperature {i} from the published CSV.",
                "use": "reference",
                "lower": None,
                "upper": None,
            }
            for i, key in enumerate(CHANNELS, 1)
        ],
    }


def run_case(root, scenario, full):
    samples = {
        "published": full,
        "removed-middle": full[:160] + full[167:],
        "truncated": full[:101],
    }[scenario]
    reg = registration(scenario, full[-1]["t_ns"] - full[0]["t_ns"])
    pin = endurance.plan_digest(reg)
    attrs = (
        "source",
        "profile",
        "model",
        "unit_id",
        "run_id",
        "hardware_revision",
        "firmware",
        "fixture_id",
        "fixture_revision",
        "configuration",
        "clock_id",
    )
    window = {
        "schema": "simtrail.endurance-window/1",
        "registration_sha256": pin,
        **{k: reg[k] for k in attrs},
        "boot_id": None,
        "start_ns": full[0]["t_ns"],
        "first_seq": full[0]["seq"],
        "end_ns": None,
        "last_seq": None,
        "complete": False,
    }
    report = endurance.evaluate(reg, window, samples, expected_registration_sha256=pin)
    folder = root / scenario
    folder.mkdir()
    for name, data in (
        ("registration", reg),
        ("window", window),
        ("samples", samples),
        ("report", report),
    ):
        (folder / (name + ".json")).write_text(
            json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8"
        )

    # Independent arithmetic on the selected source rows is compared against the public evaluator below.
    observed = {}
    for channel in CHANNELS:
        peak = max(samples, key=lambda s: s["channels"][channel]["value"])
        low = min(s["channels"][channel]["value"] for s in samples)
        observed[channel] = {
            "minimum_mdegC": low,
            "maximum_mdegC": peak["channels"][channel]["value"],
            "first_maximum_at_ns": peak["t_ns"],
            "first_maximum_source_row_zero_based": peak["seq"],
        }
    intervals = [(a["t_ns"], b["t_ns"]) for a, b in pairwise(samples)]
    longest = max(b - a for a, b in intervals)
    published_stats = {r["id"]: r for r in report["channels"]}
    for key, stats in observed.items():
        core = published_stats[key]
        if (core.get("observed_min"), core.get("observed_max")) != (
            stats["minimum_mdegC"],
            stats["maximum_mdegC"],
        ):
            raise ValueError(
                f"{scenario}: retained extrema disagree with independent source-row calculation"
            )
    observed_gap = longest > GAP_NS
    source_index_gap = any(b["seq"] != a["seq"] + 1 for a, b in pairwise(samples))
    for core in published_stats.values():
        if ("sampling_gap_exceeded" in core["issues"]) != observed_gap or (
            "sequence_gap" in core["issues"]
        ) != source_index_gap:
            raise ValueError(
                f"{scenario}: detector disagrees with adjacent source timestamps/indices"
            )
    if (
        report["sample_count"] != len(samples)
        or report["raw_first_sample_ns"] != samples[0]["t_ns"]
        or report["raw_last_sample_ns"] != samples[-1]["t_ns"]
        or ("end_sample_missing" in report["issues"])
        != (samples[-1]["t_ns"] < full[-1]["t_ns"])
        or report["status"] != "INCONCLUSIVE"
        or report["physical_status"] != "INCONCLUSIVE"
        or report["coverage"]["covered_ns"] != 0
    ):
        raise ValueError(
            f"{scenario}: archive boundaries or evidence scope were lost in replay"
        )
    return {
        "rows": len(samples),
        "observed_span_ns": samples[-1]["t_ns"] - samples[0]["t_ns"],
        "unobserved_tail_to_archive_last_row_ns": full[-1]["t_ns"]
        - samples[-1]["t_ns"],
        "longest_adjacent_timestamp_gap_ns": longest,
        "adjacent_intervals_over_4s_ns": [
            [a, b] for a, b in intervals if b - a > GAP_NS
        ],
        "temperature": observed,
        "core_status": report["status"],
        "core_physical_status": report["physical_status"],
        "core_issues": report["issues"],
        "core_channel_issues": {
            key: core["issues"] for key, core in published_stats.items()
        },
        "verified_coverage": report["coverage"],
    }


def build(destination, raw):
    rows = input_rows(raw)
    destination.mkdir()
    (destination / "source.txt").write_bytes(raw)
    results = {name: run_case(destination, name, rows) for name in SCENARIOS}
    summary = {
        "upstream_revision": REVISION,
        "source_url": RAW,
        "source_sha256": SHA256,
        "source_bytes": len(raw),
        "source_license": UPSTREAM + "/LICENSE",
        "scenarios": results,
    }
    (destination / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf8"
    )
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="New output directory.")
    p.add_argument(
        "--input",
        type=Path,
        help="Previously downloaded, unmodified upstream CSV; disables network.",
    )
    args = p.parse_args()
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        p.error("Choose a new output directory.")
    if args.input:
        with args.input.open("rb") as stream:
            raw = stream.read(SOURCE_SIZE + 1)
    else:
        with urlopen(RAW, timeout=30) as stream:
            raw = stream.read(SOURCE_SIZE + 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        staged = Path(temp) / "replay"
        summary = build(staged, raw)
        staged.rename(out)
    for name, r in summary["scenarios"].items():
        print(
            name,
            r["rows"],
            "samples; largest neighboring gap",
            r["longest_adjacent_timestamp_gap_ns"] / 1e9,
            "s; observed T1 peak",
            r["temperature"]["t1"]["maximum_mdegC"] / 1000,
            "°C;",
            r["core_status"],
        )


if __name__ == "__main__":
    main()
