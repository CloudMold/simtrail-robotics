"""Freeze a case matrix and compare its measured navigation outcomes across revisions."""
import json
import math
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .records import canonical, fingerprint, run_mission

_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\Z")
_PLANNER_ID = re.compile(r"(?:[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}|external:[a-z0-9][a-z0-9.-]{0,62})\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
STATUSES = ("fixed", "regressed", "passed", "failed")


def _read_json(path):
    if not path.is_file():
        raise ValueError(f"Missing JSON file: {path}")
    if path.stat().st_size > 8_000_000:
        raise ValueError(f"JSON file exceeds 8 MB: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc


def _write_json(path, value):
    path.write_text(canonical(value) + "\n", encoding="utf-8")


@contextmanager
def _output_dir(destination):
    """Readers only see complete artifacts. Concurrent writers cannot replace a published bundle."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".simtrail-", dir=destination.parent))
    try:
        yield staging
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Output already exists: {destination}")
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def _cases(document, schema):
    if not isinstance(document, dict) or document.get("schema") != schema:
        raise ValueError(f"Expected schema {schema}")
    entries = document.get("cases")
    if not isinstance(entries, list) or not entries:
        raise ValueError("A suite requires at least one case.")
    result = {}
    names = set()
    allowed_fields = {"id", "prompt", "seed", "robot", "planner"}
    if schema == "simtrail.capture/1":
        allowed_fields.add("fingerprint")
    for case in entries:
        if not isinstance(case, dict) or set(case) != allowed_fields:
            raise ValueError(f"Expected case fields: {', '.join(sorted(allowed_fields))}.")
        name = case["id"]
        if not isinstance(name, str) or not _ID.fullmatch(name) or name.casefold() in names:
            raise ValueError(f"Duplicate or invalid case id: {name!r}")
        if (type(case["seed"]) is not int or not 0 <= case["seed"] <= 9999
                or not isinstance(case["prompt"], str) or not 1 <= len(case["prompt"].strip()) <= 240
                or not isinstance(case["robot"], str) or not _ID.fullmatch(case["robot"])
                or not isinstance(case["planner"], str) or not _PLANNER_ID.fullmatch(case["planner"])):
            raise ValueError(f"{name}: invalid prompt, seed, robot or planner.")
        if schema == "simtrail.capture/1" and not _DIGEST.fullmatch(str(case["fingerprint"])):
            raise ValueError(f"{name}: missing or invalid capture fingerprint.")
        names.add(name.casefold())
        result[name] = case
    return result


def _source(from_records):
    source = {"mode": "imported" if from_records else "simulated", "revision": None, "dirty": None}
    root = Path(__file__).resolve().parents[1]
    if from_records or not (root / ".git").exists():
        return source
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True,
                                           timeout=3, stderr=subprocess.DEVNULL).strip()
        status = subprocess.check_output(["git", "status", "--porcelain", "--", "simtrail", "pyproject.toml", "uv.lock"],
                                         cwd=root, text=True, timeout=3, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return source
    source.update(revision=revision, dirty=bool(status))
    return source


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _validate_trace(record):
    metrics = record["metrics"]
    frames = record["frames"]
    goals = record["goals"]
    if not isinstance(frames, list) or not frames:
        raise ValueError("missing measured frames.")
    previous_t, contacts = -1, 0
    joint_names = record.get("joint_names")
    if record["robot"] == "go2" and (not isinstance(joint_names, list) or len(joint_names) != 12):
        raise ValueError("missing Go2 joint names.")
    for frame in frames:
        if (not all(_number(frame[k]) for k in ("t", "x", "y", "yaw"))
                or frame["t"] <= previous_t or frame["target"] not in goals):
            raise ValueError("invalid measured frame.")
        if type(frame["collisions"]) is not int or frame["collisions"] < contacts:
            raise ValueError("contact count must be a non-decreasing integer.")
        if joint_names is not None:
            joints = frame["joints_rad"]
            if not isinstance(joints, list) or len(joints) != len(joint_names) or not all(map(_number, joints)):
                raise ValueError("incomplete measured joint data.")
        previous_t, contacts = frame["t"], frame["collisions"]
    if frames[0]["t"] != 0 or previous_t != metrics["sim_seconds"] or contacts != metrics["collisions"]:
        raise ValueError("incomplete trace or terminal metrics mismatch.")
    if metrics["reason"] == "collision" and not contacts:
        raise ValueError("collision termination without a contact event.")
    routes = record["route_events"]
    if not isinstance(routes, list):
        raise ValueError("missing route history.")
    previous_t = -1
    for route in routes:
        if (not _number(route["t"]) or not 0 <= route["t"] <= metrics["sim_seconds"]
                or route["t"] < previous_t or route["target"] not in goals):
            raise ValueError("invalid planning event.")
        points = route["waypoints"]
        if not isinstance(points, list) or not points or not all(
                isinstance(p, list) and len(p) == 2 and all(map(_number, p)) for p in points):
            raise ValueError("invalid planned waypoints.")
        previous_t = route["t"]


def _validated_record(record, case):
    name = case["id"]

    def require(ok, message):
        if not ok:
            raise ValueError(f"{name}: {message}")

    try:
        require(record["schema"] == "simtrail.run/1", "unsupported run record schema.")
        digest = fingerprint(record)
        require(digest == record["fingerprint"] == case.get("fingerprint", digest), "record SHA-256 mismatch.")
        for key in ("robot", "seed", "planner"):
            require(type(record[key]) is type(case[key]) and record[key] == case[key], f"{key} differs from the capture case.")
        require(record["mission"]["prompt"] == case["prompt"], "prompt differs from the capture case.")
        goals = record["goals"]
        require(isinstance(goals, list) and 1 <= len(goals) <= 6 and record["mission"]["goals"] == goals
                and all(isinstance(g, str) and g in record["world"]["landmarks"] for g in goals), "invalid compiled goals.")
        require(isinstance(record["version"], str) and record["version"]
                and all(isinstance(record["physics"][k], str) and record["physics"][k] for k in ("engine", "version")),
                "missing software or physics version.")
        world = record["world"]
        bounds = world["bounds"]
        require(isinstance(bounds, list) and len(bounds) == 4 and all(map(_number, bounds))
                and bounds[0] < bounds[2] and bounds[1] < bounds[3], "invalid world bounds.")
        points = [world["start"], *world["landmarks"].values()]
        require(all(isinstance(p, list) and len(p) == 2 and all(map(_number, p)) for p in points),
                "invalid world positions.")
        require(isinstance(world["obstacles"], list) and all(all(_number(o[k]) for k in ("x","y","w","h"))
                and o["w"] > 0 and o["h"] > 0 for o in world["obstacles"]), "invalid obstacle geometry.")
        artifacts = record.get("artifacts", {})
        require(isinstance(artifacts, dict) and all(_DIGEST.fullmatch(a["sha256"]) for a in artifacts.values()),
                "invalid asset digest.")
        if record["robot"] == "go2":
            require({"go2.xml", "policy.pt"} <= artifacts.keys(), "missing Go2 asset identity.")
        m = record["metrics"]
        reached = m["reached"]
        require(isinstance(reached, list) and reached == goals[:len(reached)], "reached goals are not an ordered prefix.")
        require(type(m["success"]) is bool and m["success"] == (m["reason"] == "completed") == (reached == goals)
                and isinstance(m["reason"], str) and m["reason"], "inconsistent outcome.")
        require(type(m["collisions"]) is int and m["collisions"] >= 0
                and all(_number(m[k]) and m[k] >= 0 for k in ("sim_seconds","distance_m")),
                "invalid measured metrics.")
        _validate_trace(record)
    except (KeyError, IndexError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError(f"{name}: malformed run record ({exc}).") from exc
    return record


def capture_suite(suite_path, out, planner=None, from_records=None, revision=None):
    spec = _read_json(Path(suite_path))
    cases = _cases(spec, "simtrail.suite/1")
    manifest = {"schema": "simtrail.capture/1", "source": _source(from_records), "cases": []}
    if revision is not None:
        if not isinstance(revision, str) or not revision.strip() or len(revision) > 200:
            raise ValueError("Revision label must be between 1 and 200 characters.")
        manifest["source"]["label"] = revision
    if planner is not None and not _PLANNER_ID.fullmatch(planner):
        raise ValueError("Invalid planner override.")
    with _output_dir(out) as staging:
        (staging / "records").mkdir()
        for name, original in cases.items():
            case = {**original, "planner": planner or original["planner"]}
            if from_records is None:
                record = run_mission(case["prompt"], case["seed"], case["robot"], case["planner"])
            else:
                record = _read_json(Path(from_records) / f"{name}.json")
            _validated_record(record, case)
            _write_json(staging / "records" / f"{name}.json", record)
            manifest["cases"].append({**case, "fingerprint": record["fingerprint"]})
        _write_json(staging / "capture.json", manifest)
    return manifest


def _outcome(base, candidate, max_time_increase_pct):
    old, new = base["metrics"], candidate["metrics"]
    reasons = []
    if old["success"] and not new["success"]:
        reasons.append(f'Previously completed; candidate stopped with {new["reason"]}.')
    if len(new["reached"]) < len(old["reached"]):
        reasons.append(f'Fewer goals reached: {len(old["reached"])} to {len(new["reached"])}.')
    if new["collisions"] > old["collisions"]:
        reasons.append(f'Contacts increased: {old["collisions"]} to {new["collisions"]}.')
    if new["reason"] == "fell" and old["reason"] != "fell":
        reasons.append("Candidate fell.")
    if (max_time_increase_pct is not None and old["success"] and new["success"]
            and new["sim_seconds"] > old["sim_seconds"] * (1 + max_time_increase_pct / 100) + 1e-9):
        reasons.append(f'Simulated completion time exceeds the {max_time_increase_pct:g}% allowance.')
    if reasons:
        return "regressed", reasons
    if not old["success"] and new["success"]:
        return "fixed", [f'Baseline stopped with {old["reason"]}; candidate completed.']
    if new["success"]:
        return "passed", []
    return "failed", [f'Both runs stopped early: {old["reason"]} / {new["reason"]}.']


def compare_suites(baseline_dir, candidate_dir, out, max_time_increase_pct=None):
    from .diagnostics import analyze_run
    from .report import write_report

    if max_time_increase_pct is not None and (not _number(max_time_increase_pct) or max_time_increase_pct < 0):
        raise ValueError("Maximum time increase must be a finite non-negative percentage.")
    dirs = {"baseline": Path(baseline_dir), "candidate": Path(candidate_dir)}
    manifests = {s: _read_json(d / "capture.json") for s, d in dirs.items()}
    cases = {s: _cases(m, "simtrail.capture/1") for s, m in manifests.items()}
    for side, directory in dirs.items():
        record_files = {path.name for path in (directory / "records").glob("*.json")}
        expected = {f"{name}.json" for name in cases[side]}
        if expected != record_files:
            raise ValueError(f"{side}: Missing JSON files or unexpected records: {', '.join(sorted(expected ^ record_files))}.")
    if cases["baseline"].keys() != cases["candidate"].keys():
        difference = sorted(cases["baseline"].keys() ^ cases["candidate"].keys())
        raise ValueError(f"Case sets differ: {', '.join(difference)}.")
    report = {"schema": "simtrail.regression/1", "gate": "pass", "counts": dict.fromkeys(STATUSES, 0),
              "sources": {s: m.get("source") for s, m in manifests.items()},
              "max_time_increase_pct": max_time_increase_pct, "cases": []}
    with _output_dir(out) as staging:
        for side in dirs:
            (staging / side).mkdir()
        for name, case in cases["baseline"].items():
            records = {s: _validated_record(_read_json(d / "records" / f"{name}.json"), cases[s][name])
                       for s, d in dirs.items()}
            base, candidate = records["baseline"], records["candidate"]
            for key in ("robot", "seed", "goals", "world", "physics"):
                if base[key] != candidate[key]:
                    raise ValueError(f"{name}: incompatible {key}.")
            if base["mission"]["prompt"] != candidate["mission"]["prompt"]:
                raise ValueError(f"{name}: incompatible prompt.")
            digests = [{k: a["sha256"] for k, a in rec.get("artifacts", {}).items()} for rec in records.values()]
            if digests[0] != digests[1]:
                raise ValueError(f"{name}: incompatible model or control policy assets.")
            status, reasons = _outcome(base, candidate, max_time_increase_pct)
            entry = {"id": name, "robot": case["robot"], "seed": case["seed"], "goals": base["goals"],
                     "status": status, "reasons": reasons}
            for side, record in records.items():
                relative = f"{side}/{name}.json"
                _write_json(staging / relative, record)
                try:
                    diagnosis = analyze_run(record)
                except (KeyError, IndexError, TypeError, AttributeError, OverflowError) as exc:
                    raise ValueError(f"{name}: malformed {side} diagnostic evidence ({exc}).") from exc
                entry[side] = {"planner": record["planner"], "version": record["version"], "metrics": record["metrics"],
                               "fingerprint": record["fingerprint"], "record": relative, "diagnosis": diagnosis}
                if "planner_source" in record:
                    entry[side]["planner_source"] = record["planner_source"]
            report["cases"].append(entry)
            report["counts"][status] += 1
        report["gate"] = "fail" if report["counts"]["regressed"] else "pass"
        _write_json(staging / "report.json", report)
        write_report(staging, report)
    return report
