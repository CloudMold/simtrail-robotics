import hashlib
import json
import struct

import pytest

from simtrail import intake_store, quality, quality_evidence, quality_mesh


def make(root, *, repeat=False):
    header = b"fixture".ljust(80, b"\0")
    pts = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]

    def face(a, b, c):
        return struct.pack("<12fH", 0, 0, 1, *a, *b, *c, 0)

    raw = header + struct.pack("<I", 2 if repeat else 1) + face(*pts)
    if repeat:
        raw += face(pts[0], pts[1], pts[0])
    path = root / "part.stl"
    path.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    rule = {
        "kind": "numeric",
        "id": "facets",
        "label": "Degenerate faces",
        "basis": "Candidate criterion",
        "source": "digital-design",
        "unit": "count",
        "stat": "all",
        "min_samples": 1,
        "upper": {"value": 0, "inclusive": True},
        "evidence_schema": "simtrail.quality-mesh/1",
        "evidence_pointer": "/zero_area_faces",
        "mesh_sha256": sha,
    }
    plan = {
        "schema": quality.PLAN_SCHEMA,
        "profile": "fixture",
        "hardware_revision": "A",
        "fixture_id": "CAD",
        "fixture_revision": "1",
        "stage": "candidate",
        "checks": [rule],
    }
    capture = quality.template(plan)
    capture.update(
        unit_id="design",
        run_id="audit",
        recorded_at="2026-02-01T00:00:00Z",
        firmware="not-applicable",
    )
    capture["observations"]["facets"].update(
        run_id="audit", values=[int(repeat)], evidence={"ref": path.name, "sha256": sha}
    )
    return plan, capture, path


def test_original_mesh_can_prove_pass_or_fail_and_replay(tmp_path, capsys):
    for repeats, status in ((False, "PASS"), (True, "FAIL")):
        plan, cap, path = make(tmp_path, repeat=repeats)
        row = quality.evaluate(plan, cap, evidence_root=tmp_path)["checks"][0]
        assert (
            row["status"] == status
            and row["value_provenance"] == "reaudited_original_stl"
        )
        assert row["evidence"]["audited_count"] == int(repeats)
        assert row["evidence"]["pointer"] == "/zero_area_faces"
    db = tmp_path / "local.sqlite"
    rec = intake_store.save(db, cap, plan=plan, evidence_root=tmp_path)
    args = [rec["record_id"], "--db", str(db), "--evidence-root", str(tmp_path)]
    assert quality_evidence.main(args) == 0
    capsys.readouterr()
    path.rename(path.with_suffix(".previous"))
    assert (
        quality.evaluate(plan, cap, evidence_root=tmp_path)["status"] == "INCONCLUSIVE"
    )
    assert quality_evidence.main(args) == 3
    assert (
        json.loads(capsys.readouterr().out)["attachments"]["facets"]["reason"]
        == "missing_attachment"
    )


def test_multiple_counts_share_a_single_safe_audit(tmp_path, monkeypatch):
    plan, cap, path = make(tmp_path, repeat=True)
    rule = {
        **plan["checks"][0],
        "id": "raw",
        "evidence_pointer": "/raw_edges/non_two_incident_edges",
        "upper": {"value": 99, "inclusive": True},
    }
    plan["checks"].append(rule)
    cap["plan_sha256"] = quality.plan_digest(plan)
    measured = quality_mesh.audit(path)["raw_edges"]["non_two_incident_edges"]
    cap["observations"]["raw"] = {**cap["observations"]["facets"], "values": [measured]}
    calls = []
    original = quality_mesh.audit_stream

    def audit(stream):
        calls.append(1)
        return original(stream)

    monkeypatch.setattr(quality_mesh, "audit_stream", audit)
    report = quality.evaluate(plan, cap, evidence_root=tmp_path)
    assert [c["status"] for c in report["checks"]] == ["FAIL", "PASS"] and calls == [1]


@pytest.mark.parametrize(
    "change",
    [
        "other_same_count",
        "self_pinned_substitute",
        "json_summary",
        "truncated",
        "false_integer",
        "wrong_count",
        "duplicate",
        "escape",
    ],
)
def test_wrong_or_missing_inputs_can_never_promote_a_mesh_claim(tmp_path, change):
    root = tmp_path / "bundle"
    root.mkdir()
    plan, cap, path = make(root)
    obs = cap["observations"]["facets"]
    if change in ("other_same_count", "self_pinned_substitute"):
        raw = bytearray(path.read_bytes())
        raw[0] ^= 3
        path.write_bytes(raw)
        if change == "self_pinned_substitute":
            obs["evidence"]["sha256"] = hashlib.sha256(raw).hexdigest()
    elif change in ("json_summary", "truncated"):
        # Even when explicitly hashed into a new plan, invalid bytes cannot act as an STL.
        path.write_bytes(
            json.dumps(quality_mesh.audit(path)).encode()
            if change == "json_summary"
            else path.read_bytes()[:-1]
        )
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        plan["checks"][0]["mesh_sha256"] = obs["evidence"]["sha256"] = sha
        cap["plan_sha256"] = quality.plan_digest(plan)
    elif change == "false_integer":
        obs["values"] = [False]
    elif change == "duplicate":
        obs["values"] = [0, 0]
    elif change == "wrong_count":
        obs["values"] = [7]
    else:
        outside = tmp_path / "external"
        path.rename(outside)
        path.symlink_to(outside)
    row = quality.evaluate(plan, cap, evidence_root=root)["checks"][0]
    assert row["status"] == "INCONCLUSIVE" and row["evidence"]["status"] == "UNVERIFIED"
    assert row["value_provenance"] != "reaudited_original_stl"


@pytest.mark.parametrize(
    "change",
    [
        {"source": "hardware"},
        {"kind": "boolean"},
        {"unit": "pieces"},
        {"min_samples": 2},
        {"mesh_sha256": "bad"},
        {"evidence_pointer": "/bounds/min/0"},
        {"evidence_pointer": "/raw_edges"},
        {"observation_ms": 2},
    ],
)
def test_only_frozen_digital_count_bindings_are_supported(tmp_path, change):
    plan, _, _ = make(tmp_path)
    plan["checks"][0].update(change)
    with pytest.raises(ValueError):
        quality.validate_plan(plan)


def test_generic_json_summary_binding_remains_explicitly_generic(tmp_path):
    plan, cap, path = make(tmp_path)
    doc = quality_mesh.audit(path)
    path.unlink()
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(doc))
    del plan["checks"][0]["mesh_sha256"], plan["checks"][0]["evidence_schema"]
    cap["plan_sha256"] = quality.plan_digest(plan)
    cap["observations"]["facets"]["evidence"] = {
        "ref": summary.name,
        "sha256": hashlib.sha256(summary.read_bytes()).hexdigest(),
    }
    row = quality.evaluate(plan, cap, evidence_root=tmp_path)["checks"][0]
    assert (
        row["status"] == "PASS" and row["value_provenance"] == "matched_attachment_json"
    )
