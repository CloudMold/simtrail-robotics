"""Measure latency from predeclared trials on one station clock. Offline only."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys

IDENTITY = {
    "unit_id",
    "run_id",
    "hardware_revision",
    "firmware",
    "source",
    "fixture_id",
    "fixture_revision",
}
NS_PER_TICK = {"ns": 1, "us": 1_000, "ms": 1_000_000}
CHANNELS = {
    "stimulus": "stimulus_channel",
    "independent_observation": "response_channel",
    "window_end": "end_channel",
}


def _text(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 256
        and value == value.strip()
        and value.isprintable()
    )


def _tick(value):
    return type(value) is int and 0 <= value < 2**63


def _read(path):
    from .intake import parse_input

    with Path(path).open("rb") as stream:
        raw = stream.read(2_000_001)
    return parse_input(raw), hashlib.sha256(raw).hexdigest()


def _validate_manifest(m):
    required = {
        "schema",
        "identity",
        "clock_id",
        "time_unit",
        "observation_ms",
        "trial_ids",
        *CHANNELS.values(),
    }
    if (
        not isinstance(m, dict)
        or set(m) != required
        or m["schema"] != "simtrail.timing-manifest/1"
    ):
        raise ValueError("Invalid timing manifest or unrecognized fields.")
    identity = m["identity"]
    if (
        not isinstance(identity, dict)
        or set(identity) != IDENTITY
        or not all(map(_text, identity.values()))
        or identity["source"] not in ("hardware", "synthetic")
    ):
        raise ValueError("Missing device, run, firmware, source or fixture identity.")
    channels = [m[key] for key in CHANNELS.values()]
    if not all(map(_text, channels)) or len(set(channels)) != len(channels):
        raise ValueError(
            "Declare distinct stimulus, independent response and recorder-end channels."
        )
    if (
        not _text(m["clock_id"])
        or not _text(m["time_unit"])
        or m["time_unit"] not in NS_PER_TICK
    ):
        raise ValueError("Declare one station clock and integer ns, us or ms.")
    if not _tick(m["observation_ms"]) or not m["observation_ms"]:
        raise ValueError("observation_ms must be a positive integer.")
    ids = m["trial_ids"]
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 10_000
        or not all(map(_text, ids))
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("Predeclare a nonempty list of distinct trial IDs.")


def _measure(events, manifest, trial_id):
    def incomplete(reason):
        return {"trial_id": trial_id, "status": "INCONCLUSIVE", "reason": reason}

    received = {}
    for event in events:
        kind = event["kind"]
        if kind in received:
            return incomplete("duplicate_" + kind)
        received[kind] = event
    if "stimulus" not in received:
        return incomplete("missing_stimulus")
    if "window_end" not in received:
        return incomplete("missing_window_end")
    end = received["window_end"]
    if (
        end.get("complete") is not True
        or type(end.get("dropped_events")) is not int
        or end["dropped_events"] != 0
    ):
        return incomplete("incomplete_acquisition")
    if events[0]["kind"] != "stimulus" or events[-1]["kind"] != "window_end":
        return incomplete("phase_order")
    factor = NS_PER_TICK[manifest["time_unit"]]
    start = received["stimulus"]["tick"]
    elapsed_ns = (end["tick"] - start) * factor
    deadline_ns = manifest["observation_ms"] * NS_PER_TICK["ms"]
    if "independent_observation" not in received:
        if elapsed_ns < deadline_ns:
            return incomplete("window_ended_before_deadline")
        return {
            "trial_id": trial_id,
            "status": "NO_RESPONSE",
            "responded_by_deadline": False,
            "observed_ms": elapsed_ns / NS_PER_TICK["ms"],
        }
    latency_ns = (received["independent_observation"]["tick"] - start) * factor
    return {
        "trial_id": trial_id,
        "status": "MEASURED",
        "latency_ms": latency_ns / NS_PER_TICK["ms"],
        "responded_by_deadline": latency_ns <= deadline_ns,
    }


def replay(manifest, manifest_hash, trace, trace_hash):
    """Derive the summary from parsed documents and digests supplied by a bundle reader."""
    _validate_manifest(manifest)
    header = {"schema", "identity", "clock_id", "time_unit", "events"}
    if (
        not isinstance(trace, dict)
        or set(trace) != header
        or trace["schema"] != "simtrail.timing-trace/1"
    ):
        raise ValueError("Invalid timing trace.")
    if any(trace[k] != manifest[k] for k in ("identity", "clock_id", "time_unit")):
        raise ValueError(
            "Trace does not match the declared device, run, source, clock or unit."
        )
    if not isinstance(trace["events"], list):
        raise ValueError("Expected a JSON event array.")

    ids = set(manifest["trial_ids"])
    groups = defaultdict(list)
    previous = -1
    for i, event in enumerate(trace["events"]):
        if not isinstance(event, dict):
            raise ValueError(f"Invalid event at index {i}.")
        kind, trial_id, tick = (
            event.get("kind"),
            event.get("trial_id"),
            event.get("tick"),
        )
        if (
            not _text(trial_id)
            or trial_id not in ids
            or not _text(kind)
            or kind not in CHANNELS
        ):
            raise ValueError(f"Unknown trial or event kind at index {i}.")
        allowed = {"trial_id", "run_id", "clock_id", "tick", "kind", "channel"}
        if kind == "window_end":
            allowed.update(("complete", "dropped_events"))
        if set(event) - allowed:
            raise ValueError(f"Unrecognized event fields at index {i}.")
        if (
            event.get("run_id") != manifest["identity"]["run_id"]
            or event.get("clock_id") != manifest["clock_id"]
            or event.get("channel") != manifest[CHANNELS[kind]]
        ):
            raise ValueError(f"Run, clock or declared channel mismatch at index {i}.")
        if not _tick(tick) or tick < previous:
            raise ValueError(f"Invalid or nonmonotonic tick at index {i}.")
        previous = tick
        groups[trial_id].append(event)
    rows = [_measure(groups[trial], manifest, trial) for trial in manifest["trial_ids"]]
    result = {
        "schema": "simtrail.timing-summary/1",
        "identity": manifest["identity"],
        "clock_id": trace["clock_id"],
        "time_unit": trace["time_unit"],
        "unit": "ms",
        "observation_ms": manifest["observation_ms"],
        "manifest_sha256": manifest_hash,
        "trace_sha256": trace_hash,
        "trials": rows,
        "status": "INCONCLUSIVE",
    }
    if all(r["status"] != "INCONCLUSIVE" for r in rows):
        result["responded_by_deadline"] = [r["responded_by_deadline"] for r in rows]
        result["status"] = (
            "MEASURED" if all(result["responded_by_deadline"]) else "DEADLINE_MISSED"
        )
    if all(r["status"] == "MEASURED" for r in rows):
        result["values"] = [r["latency_ms"] for r in rows]
    return result


def summarize(manifest_path, trace_path, *, summary_dir=None):
    """Hash raw inputs once and attach their portable, in-directory locations."""
    manifest_path = Path(manifest_path).resolve(strict=True)
    trace_path = Path(trace_path).resolve(strict=True)
    parent = (
        Path(summary_dir).resolve(strict=True)
        if summary_dir is not None
        else manifest_path.parent
    )
    if (
        manifest_path == trace_path
        or not manifest_path.is_relative_to(parent)
        or not trace_path.is_relative_to(parent)
    ):
        raise ValueError(
            "The manifest and trace must be distinct files beneath the summary directory."
        )
    refs = [p.relative_to(parent).as_posix() for p in (manifest_path, trace_path)]
    if any(not _text(ref) or ":" in ref or "\\" in ref for ref in refs):
        raise ValueError("Use portable manifest and trace filenames.")
    manifest, manifest_hash = _read(manifest_path)
    trace, trace_hash = _read(trace_path)
    return {
        **replay(manifest, manifest_hash, trace, trace_hash),
        "manifest_ref": refs[0],
        "trace_ref": refs[1],
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("trace", type=Path)
    p.add_argument(
        "--out",
        required=True,
        type=Path,
        help="New path for the measurement attachment.",
    )
    args = p.parse_args(argv)
    try:
        result = summarize(args.manifest, args.trace, summary_dir=args.out.parent)
        encoded = (
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )
        with args.out.open("x", encoding="utf-8") as output:
            output.write(encoded)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"timing: {exc}", file=sys.stderr)
        return 2
    print(f"{result['status']} · {len(result['trials'])} expected trial(s)")
    return {"MEASURED": 0, "DEADLINE_MISSED": 1, "INCONCLUSIVE": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
