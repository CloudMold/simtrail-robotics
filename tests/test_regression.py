import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from simtrail.cli import main
from simtrail.records import fingerprint
from simtrail.regression import capture_suite, compare_suites

EXAMPLES = Path(__file__).resolve().parents[1] / "simtrail" / "web"


def write_json(path, value):
    path.write_text(json.dumps(value))


def bundle(root, name, examples, edit=None):
    source = root / f"{name}-input"
    source.mkdir()
    cases = []
    for case_id, example in examples.items():
        record = json.loads((EXAMPLES / example).read_text())
        if edit:
            edit(record)
            record["fingerprint"] = fingerprint(record)
        cases.append({"id": case_id, "prompt": record["mission"]["prompt"], "robot": record["robot"],
                      "planner": record["planner"], "seed": record["seed"]})
        write_json(source / f"{case_id}.json", record)
    spec = source / "suite.json"
    write_json(spec, {"schema": "simtrail.suite/1", "cases": cases})
    path = root / name
    capture_suite(spec, path, from_records=source, revision=name)
    return path


def test_mixed_gate_keeps_gains_and_losses_and_its_offline_evidence(tmp_path):
    first = bundle(tmp_path, "before", {"fix": "example-direct.json", "loss": "example-run.json",
                                        "pass": "example-run.json", "broken": "example-direct.json"})
    second = bundle(tmp_path, "after", {"fix": "example-run.json", "loss": "example-direct.json",
                                        "pass": "example-run.json", "broken": "example-direct.json"})
    out = tmp_path / "report"
    assert main(["suite", "compare", str(first), str(second), "--out", str(out)]) == 1
    report = json.loads((out / "report.json").read_text())
    assert report["gate"] == "fail"
    assert report["counts"] == dict(fixed=1, regressed=1, passed=1, failed=1)
    assert (out / "index.html").is_file()
    assert report["sources"]["baseline"]["label"] == "before"
    rows = {r["id"]: r for r in report["cases"]}
    assert rows["fix"]["status"] == "fixed"
    assert rows["loss"]["status"] == "regressed"
    assert rows["broken"]["baseline"]["diagnosis"]["kind"] == "contact"
    for row in rows.values():
        for side in ("baseline", "candidate"):
            evidence = json.loads((out / row[side]["record"]).read_text())
            assert fingerprint(evidence) == row[side]["fingerprint"]
    protected = (out / "report.json").read_bytes()
    assert main(["suite", "compare", str(first), str(second), "--out", str(out)]) == 2
    assert (out / "report.json").read_bytes() == protected


def test_optional_completed_time_threshold_cross_planner_and_version(tmp_path):
    base = bundle(tmp_path, "baseline", {"test": "example-run.json"})

    def external(record):
        record.update(version="different-branch", planner="external:my.dwa",
                      planner_source={"kind": "python-callback", "id": "my.dwa", "revision": "updated"})

    candidate = bundle(tmp_path, "candidate", {"test": "example-qlearn.json"}, external)
    default = compare_suites(base, candidate, tmp_path / "default")
    assert default["gate"] == "pass"
    assert default["cases"][0]["candidate"]["planner_source"]["revision"] == "updated"
    assert compare_suites(base, candidate, tmp_path / "slow", 5)["counts"]["regressed"] == 1
    assert compare_suites(base, candidate, tmp_path / "allow", 30)["counts"]["passed"] == 1


@pytest.mark.parametrize("field", ["world", "physics", "artifacts", "mission_prompt"])
def test_structurally_different_inputs_are_invalid_even_with_fresh_digests(tmp_path, field):
    def mutate(record):
        if field == "world":
            record["world"]["obstacles"][0]["x"] += .01
        elif field == "artifacts":
            record["artifacts"]["policy.pt"]["sha256"] = "a" * 64
        elif field == "physics":
            record["physics"]["version"] = "other"
        else:
            record["mission"]["prompt"] = "different formulation"

    base = bundle(tmp_path, "base", {"dog": "example-go2.json"})
    candidate = bundle(tmp_path, "candidate", {"dog": "example-go2.json"}, mutate)
    out = tmp_path / "out"
    assert main(["suite", "compare", str(base), str(candidate), "--out", str(out)]) == 2
    assert not out.exists()


def test_fails_incomplete_or_tampered_comparison(tmp_path):
    base = bundle(tmp_path, "base", {"a": "example-run.json"})
    candidate = bundle(tmp_path, "candidate", {"a": "example-run.json", "b": "example-direct.json"})
    with pytest.raises(ValueError, match="Case sets differ"):
        compare_suites(base, candidate, tmp_path / "out")
    path = base / "records" / "a.json"
    record = json.loads(path.read_text())
    record["metrics"]["collisions"] = 3
    write_json(path, record)
    with pytest.raises(ValueError, match="SHA-256"):
        compare_suites(base, base, tmp_path / "out")
    path.unlink()
    with pytest.raises(ValueError, match="Missing JSON"):
        compare_suites(base, base, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_capture_is_complete_or_absent_and_never_runs_unknown_planner(tmp_path):
    spec, out = tmp_path / "suite.json", tmp_path / "data"
    case = {"id": "ok", "seed": 7, "robot": "rover", "planner": "direct", "prompt": "visit blue"}
    write_json(spec, {"schema": "simtrail.suite/1", "cases": [case, {**case, "id": "bad", "prompt": "dance"}]})
    assert main(["suite", "capture", str(spec), "--out", str(out)]) == 2
    assert not out.exists()
    for invalid in ([{**case, "id": "../escape"}], [], [case, case]):
        write_json(spec, {"schema": "simtrail.suite/1", "cases": invalid})
        assert main(["suite", "capture", str(spec), "--out", str(out)]) == 2
        assert not out.exists()
    write_json(spec, {"schema": "simtrail.suite/1", "cases": [case]})
    assert main(["suite", "capture", str(spec), "--out", str(out), "--planner", "external:unknown"]) == 2
    assert not out.exists()
    args = ["suite", "capture", str(spec), "--out", str(out)]
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(main, [args, args]))
    assert sorted(results) == [0, 2]
    assert (out / "records/ok.json").is_file()
    assert not list(tmp_path.glob(".simtrail-*"))


def test_inconsistent_measured_contacts_cannot_hide_a_regression(tmp_path):
    def hide_contact(record):
        record["frames"][1]["collisions"] = 1

    with pytest.raises(ValueError, match="non-decreasing"):
        bundle(tmp_path, "invalid", {"run": "example-run.json"}, hide_contact)
    assert not (tmp_path / "invalid").exists()


def test_new_fall_also_blocks_an_already_failed_mission(tmp_path):
    def fall(record):
        record["metrics"]["reason"] = "fell"
    old = bundle(tmp_path, "before", {"dog": "example-go2-qlearn.json"})
    new = bundle(tmp_path, "after", {"dog": "example-go2-qlearn.json"}, fall)
    comparison = compare_suites(old, new, tmp_path / "report")
    assert comparison["counts"]["regressed"] == 1
    assert "Candidate fell." in comparison["cases"][0]["reasons"]
