"""Read explicitly selected telemetry. Never start a workload or operate the unit."""

import hashlib
import json
import os
import re
import stat
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .intake import parse_input
from .reader_cli import _json, _write_new

CONDITIONS = ("workload_id", "power_id", "environment_id")
CONTEXT = (
    "source",
    "model",
    "profile",
    "unit_id",
    "run_id",
    "hardware_revision",
    "firmware",
    "fixture_id",
    "fixture_revision",
    "configuration",
    "clock_id",
)


def _file(path, limit):
    fd = os.open(
        path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(
                "Telemetry input must be a regular file or readable sysfs attribute."
            )
        raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("Telemetry input exceeds its size limit.")
        return raw


def _integer(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def _map(raw, reg):
    m = parse_input(raw)
    fields = {"schema", "live_ref", "max_feed_age_ns", "channels"}
    if reg["source"] == "synthetic":
        fields.add("synthetic_boot_id")
    if (
        not isinstance(m, dict)
        or set(m) != fields
        or m["schema"] != "simtrail.endurance-inputs/1"
        or not isinstance(m["live_ref"], str)
        or not m["live_ref"].strip()
        or not _integer(m["max_feed_age_ns"])
        or not 0 < m["max_feed_age_ns"] <= reg["max_gap_ns"]
        or not isinstance(m["channels"], dict)
        or set(m["channels"]) != {c["id"] for c in reg["channels"]}
    ):
        raise ValueError(
            "Choose an explicit input and a freshness limit for each registered session."
        )
    if reg["source"] == "synthetic" and not (
        isinstance(m["synthetic_boot_id"], str) and m["synthetic_boot_id"].strip()
    ):
        raise ValueError("Name the synthetic clock session.")
    for channel in reg["channels"]:
        item = m["channels"][channel["id"]]
        if item == {"reader": "live_feed"}:
            continue
        if (
            not isinstance(item, dict)
            or set(item) != {"reader", "path"}
            or not isinstance(item["path"], str)
        ):
            raise ValueError(
                "Use a live_feed mapping or an explicitly supported sysfs attribute."
            )
        if item["reader"] == "linux_thermal_zone":
            ok = (
                channel["kind"] == "gauge"
                and channel["quantity"] == "temperature"
                and channel["unit"] == "mdegC"
                and re.fullmatch(
                    r"/sys/class/thermal/thermal_zone[0-9]+/temp", item["path"]
                )
            )
        elif item["reader"] == "linux_carrier_down":
            ok = (
                channel["kind"] == "counter"
                and channel["quantity"] == "carrier_down_transitions"
                and channel["unit"] == "count"
                and re.fullmatch(
                    r"/sys/class/net/[a-zA-Z0-9_.-]+/carrier_down_count", item["path"]
                )
                and Path(item["path"]).parent.name not in (".", "..")
            )
        else:
            ok = False
        if not ok:
            raise ValueError(
                "The selected sysfs attribute does not match this quantity, unit and channel kind."
            )
    return m


def _sample(reg, inputs, live, clock, boot, previous_feed_time, seq, missed, session):
    begin = clock()
    boot_id = boot()
    current = None
    digest = None
    feed_time = None
    try:
        raw = _file(live, 131072)
        doc = parse_input(raw)
        if (
            isinstance(doc, dict)
            and doc.get("schema") == "simtrail.endurance-live/1"
            and doc.get("unit_id") == reg["unit_id"]
            and doc.get("run_id") == reg["run_id"]
            and doc.get("boot_id") == boot_id
            and doc.get("clock_id") == reg["clock_id"]
            and _integer(doc.get("t_ns"))
        ):
            feed_time = doc["t_ns"]
            digest = hashlib.sha256(raw).hexdigest()
            current = doc
    except (ValueError, OSError, RecursionError):
        pass
    values = {}
    for channel in reg["channels"]:
        name = channel["id"]
        spec = inputs["channels"][name]
        item = (current or {}).get("channels", {})
        reported = item.get(name) if isinstance(item, dict) else None
        value = None
        epoch = None
        if spec["reader"] == "live_feed":
            if isinstance(reported, dict) and reported.get("valid") is True:
                value = reported.get("value")
                epoch = reported.get("epoch")
        else:
            try:
                counter = spec["reader"] == "linux_carrier_down"
                if counter:
                    device = Path(spec["path"]).parent / "ifindex"
                    original_index = _file(device, 32).strip()
                number = _file(spec["path"], 96).strip()
                if re.fullmatch(rb"-?[0-9]{1,19}", number):
                    value = int(number)
                if counter:
                    # A reboot or a re-created network interface starts another counter generation.
                    latest_index = _file(device, 32).strip()
                    if latest_index != original_index:
                        raise ValueError("Interface changed during this observation.")
                    ifindex = latest_index.decode("ascii")
                    if not re.fullmatch(r"[1-9][0-9]*", ifindex):
                        raise ValueError("Invalid interface index.")
                    epoch = f"{boot_id}/{ifindex}"
            except (ValueError, OSError):
                value = None
        valid = type(value) is int and -(2**63 - 1) <= value <= 2**63 - 1
        if channel["kind"] == "counter":
            valid = (
                valid
                and value >= 0
                and isinstance(epoch, str)
                and 0 < len(epoch) <= 256
                and epoch.isprintable()
            )
        else:
            epoch = None
        values[name] = {
            "valid": bool(valid),
            "value": value if valid else None,
            "epoch": epoch if valid else None,
        }
    end = clock()
    fresh = (
        current is not None
        and 0 <= end - feed_time <= inputs["max_feed_age_ns"]
        and (previous_feed_time is None or feed_time > previous_feed_time)
        and end - begin <= inputs["max_feed_age_ns"]
    )
    for name, value in values.items():
        if (
            inputs["channels"][name]["reader"] == "live_feed" and not fresh
        ) or end - begin > inputs["max_feed_age_ns"]:
            value.update(valid=False, value=None, epoch=None)
    data = current.get("conditions", {}) if fresh else {}
    conditions = {
        k: (
            data.get(k)
            if isinstance(data, dict)
            and isinstance(data.get(k), str)
            and data[k].strip()
            else None
        )
        for k in CONDITIONS
    }
    dropped = current.get("dropped_total") if fresh else None
    row = {
        "acquisition_id": session,
        "run_id": reg["run_id"],
        "seq": seq,
        "t_ns": end,
        "boot_id": boot_id,
        "dropped_total": dropped + missed
        if _integer(dropped) and dropped + missed < 2**63
        else None,
        "conditions": conditions,
        "channels": values,
        "origin": {
            "feed_t_ns": feed_time,
            "feed_sha256": digest,
            "read_begin_ns": begin,
            "read_end_ns": end,
        },
    }
    # Do not allow an older producer update to become fresh after one bad row.
    newest = feed_time if fresh else previous_feed_time
    return row, newest


def _finish(folder, root, complete, row, count, digest, reason):
    from .reader_batch_evidence import _read

    start = folder / "start.json"
    data = folder / "samples.jsonl"
    start_link, raw = _read(root, start.relative_to(root).as_posix())
    start_document = parse_input(raw)
    if (
        not isinstance(start_document, dict)
        or start_document.get("schema") != "simtrail.endurance-start/1"
    ):
        raise ValueError("Expected the original recording start receipt.")
    doc = {
        "schema": "simtrail.endurance-acquisition/1",
        "start": start_link,
        "raw": {"ref": data.relative_to(root).as_posix(), "sha256": digest},
        "format": "jsonl",
        "stop_reason": reason,
        "complete": complete,
        "end_ns": row["t_ns"] if row else None,
        "last_seq": row["seq"] if row else None,
        "row_count": count,
        "ended_at": datetime.now(UTC).isoformat() if row else None,
    }
    _write_new(folder / "acquisition.json", _json(doc))
    return doc


@contextmanager
def _collector_lock(folder, *, create):
    # Retain the inode after completion so recovery always locks the same file.
    marker = folder / ".collector.lock"
    with marker.open("x+b" if create else "r+b") as lock:
        if create:
            lock.write(b"1")
            lock.flush()
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError("This recording is still in use.") from exc
        else:
            import fcntl

            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("This recording is still in use.") from exc
        yield


def seal_interrupted(folder, *, evidence_root):
    """Seal only the bytes that survived. Call after the recording process has stopped."""
    folder = Path(folder).resolve(strict=True)
    root = Path(evidence_root).resolve(strict=True)
    folder.relative_to(root)
    with _collector_lock(folder, create=False):
        if (folder / "acquisition.json").exists():
            raise ValueError("A close record already exists.")
        from .quality_evidence import _pinned_attachment

        ref = (folder / "samples.jsonl").relative_to(root).as_posix()
        with _pinned_attachment(root, ref) as (stream, _):
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return _finish(folder, root, False, None, None, digest, "interrupted_recovery")


def _prepare(
    registration_path,
    inputs_path,
    evidence_root,
    period_ns,
    expected_registration_sha256,
    clock,
):
    from .endurance import plan_digest
    from .endurance_evidence import MAX_ROWS, MAX_VALUES, core_registration

    raw = _file(registration_path, 2_000_000)
    pin = hashlib.sha256(raw).hexdigest()
    if pin != expected_registration_sha256:
        raise ValueError("Registration bytes differ from the independent digest.")
    registered = parse_input(raw)
    reg = core_registration(registered)
    plan_digest(reg)
    if not _integer(period_ns) or not 0 < period_ns <= reg["max_gap_ns"]:
        raise ValueError(
            "Select a positive poll period within the registered maximum gap."
        )
    expected_rows = (reg["duration_ns"] + period_ns - 1) // period_ns + 1
    if expected_rows > MAX_ROWS or expected_rows * len(reg["channels"]) > MAX_VALUES:
        raise ValueError("Selected cadence exceeds the supported row budget.")
    root = Path(evidence_root).resolve(strict=True)
    selected_map = Path(inputs_path).resolve(strict=True)
    map_raw = _file(selected_map, 2_000_000)
    map_sha = hashlib.sha256(map_raw).hexdigest()
    frozen_map = registered.get("collector_config")
    if frozen_map is not None and (
        map_sha != frozen_map["sha256"]
        or selected_map != (root / frozen_map["ref"]).resolve(strict=True)
    ):
        raise ValueError(
            "Selected collector input map differs from the registered path or SHA-256."
        )
    inputs = _map(map_raw, reg)
    live = selected_map.parent / inputs["live_ref"]
    if reg["source"] == "hardware":
        if sys.platform != "linux" or not hasattr(time, "CLOCK_BOOTTIME"):
            raise ValueError(
                "Linux hardware collection requires CLOCK_BOOTTIME and the boot ID of the selected host."
            )

        def boot():
            value = (
                _file("/proc/sys/kernel/random/boot_id", 128).decode("ascii").strip()
            )
            if not value:
                raise ValueError("Missing Linux boot ID.")
            return value

        clock = lambda: time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    else:

        def boot():
            return inputs["synthetic_boot_id"]

        clock = clock or time.monotonic_ns
    return reg, inputs, live, clock, boot, root, pin, map_sha, frozen_map is not None


def preflight(
    registration_path,
    inputs_path,
    *,
    evidence_root,
    period_ns,
    expected_registration_sha256,
    clock=None,
):
    reg, inputs, live, clock, boot, _, pin, map_sha, pinned = _prepare(
        registration_path,
        inputs_path,
        evidence_root,
        period_ns,
        expected_registration_sha256,
        clock,
    )
    row, _ = _sample(reg, inputs, live, clock, boot, None, 0, 0, str(uuid4()))
    missing = [
        c["id"]
        for c in reg["channels"]
        if c["use"] == "required" and not row["channels"][c["id"]]["valid"]
    ]
    mismatched = [k for k in CONDITIONS if row["conditions"][k] != reg[k]]
    ready = (
        not missing and not mismatched and row["dropped_total"] is not None and pinned
    )
    return {
        "schema": "simtrail.endurance-input-check/1",
        "scope": "single_read_only",
        "status": "INPUTS_READABLE" if ready else "INPUTS_INCOMPLETE",
        "registration_sha256": pin,
        "collector_config_sha256": map_sha,
        "collector_config_pinned": pinned,
        "unit_id": reg["unit_id"],
        "source": reg["source"],
        "boot_id": row["boot_id"],
        "clock_id": reg["clock_id"],
        "t_ns": row["t_ns"],
        "requested_period_ns": period_ns,
        "observed_conditions": row["conditions"],
        "missing_or_mismatched_conditions": mismatched,
        "missing_required_channels": missing,
        "dropped_total": row["dropped_total"],
        "channels": row["channels"],
        "endurance_status": "INCONCLUSIVE",
    }


def collect(
    registration_path,
    inputs_path,
    destination,
    *,
    evidence_root,
    period_ns,
    expected_registration_sha256,
    clock=None,
    sleep=time.sleep,
):
    reg, inputs, live, clock, boot, root, pin, map_sha, _ = _prepare(
        registration_path,
        inputs_path,
        evidence_root,
        period_ns,
        expected_registration_sha256,
        clock,
    )
    if Path(destination).exists() or Path(destination).is_symlink():
        raise FileExistsError("Choose a new directory for this recording.")
    folder = Path(destination).resolve()
    folder.relative_to(root)
    folder.mkdir(mode=0o700)
    with _collector_lock(folder, create=True):
        return _record(
            reg, inputs, live, clock, boot, sleep, folder, root, pin, period_ns, map_sha
        )


def _record(
    reg, inputs, live, clock, boot, sleep, folder, root, pin, period_ns, map_sha
):
    from .endurance_evidence import MAX_LINE_BYTES, MAX_RAW_BYTES

    session = str(uuid4())
    stamp = datetime.now(UTC).isoformat()
    row, last_feed = _sample(reg, inputs, live, clock, boot, None, 0, 0, session)
    start_ns = row["t_ns"]
    start = {
        "schema": "simtrail.endurance-start/1",
        "registration_sha256": pin,
        "collector_config_sha256": map_sha,
        "recorded_at": stamp,
        "acquisition_id": session,
        **{k: reg[k] for k in CONTEXT},
        "boot_id": row["boot_id"],
        "start_ns": start_ns,
        "first_seq": 0,
    }
    _write_new(folder / "start.json", _json(start))
    digest = hashlib.sha256()
    count = 0
    total_bytes = 0
    missed = 0
    seq = 0
    last = None
    end = start_ns + reg["duration_ns"]
    next_poll = start_ns + period_ns
    complete = False
    stop_reason = "raw_budget_exhausted"
    with (folder / "samples.jsonl").open("xb") as stream:
        try:
            while True:
                data = (
                    json.dumps(
                        row, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                    )
                    + "\n"
                ).encode()
                if (
                    len(data) > MAX_LINE_BYTES
                    or total_bytes + len(data) > MAX_RAW_BYTES
                ):
                    break
                stream.write(data)
                total_bytes += len(data)
                stream.flush()
                digest.update(data)
                count += 1
                last = row
                if row["boot_id"] != start["boot_id"]:
                    stop_reason = "boot_changed"
                    break
                if (
                    count == 1
                    and ((reg["duration_ns"] + period_ns - 1) // period_ns + 1)
                    * len(data)
                    > MAX_RAW_BYTES
                ):
                    break
                if row["t_ns"] >= end:
                    complete = True
                    stop_reason = "planned_window_elapsed"
                    break
                deadline = min(next_poll, end)
                while (remaining := deadline - clock()) > 0:
                    sleep(remaining / 1e9)
                began = clock()
                skipped = max(0, (min(began, end) - next_poll) // period_ns)
                missed += skipped
                seq += 1 + skipped
                next_poll += (1 + skipped) * period_ns
                row, last_feed = _sample(
                    reg, inputs, live, clock, boot, last_feed, seq, missed, session
                )
        except KeyboardInterrupt:
            stop_reason = "operator_interrupt"
        finally:
            stream.flush()
            os.fsync(stream.fileno())
    return _finish(folder, root, complete, last, count, digest.hexdigest(), stop_reason)
