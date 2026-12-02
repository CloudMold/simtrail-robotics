import hashlib
import json

import pytest
from test_servo_evidence import make_receipt
from test_servo_station import prepare

from simtrail import cli, servo_evidence, servo_roster
from simtrail.intake_store import save


def test_explicit_pending_policy_can_record_but_never_clear_a_receiving_check(
    tmp_path, capsys
):
    fields = {
        "source": "synthetic",
        "profile": "stand",
        "unit-id": "assembly",
        "part-id": "joint",
        "side": "upper",
        "piece-id": "piece",
        "lot-id": "lot",
        "run-id": "run",
        "hardware-revision": "A",
        "fixture-id": "bench",
        "fixture-revision": "1",
    }
    args = ["servo", "register"]
    for k, v in fields.items():
        args.extend(["--" + k, v])
    path = tmp_path / "registration.json"
    assert cli.main([*args, "--model-pending", "--out", str(path)]) == 0
    assert json.loads(path.read_bytes())["expected_model_number"] is None
    with pytest.raises(SystemExit):
        cli.main(
            [
                *args,
                "--expected-model-number",
                "1200",
                "--model-pending",
                "--out",
                str(tmp_path / "wrong"),
            ]
        )
    a = tmp_path / "first"
    _, stage, cap, _ = prepare(a, "first", expected_model_number=None)
    db = tmp_path / "ledger.sqlite"
    first = save(db, cap, plan=stage, evidence_root=a)
    check = first["report"]["checks"][0]
    assert check["status"] == "INCONCLUSIVE"
    m = check["measured"]
    assert (
        m["expected_model_number"],
        m["observed_model_number"],
        m["observed_id"],
        m["observed_firmware_version"],
    ) == (None, 1200, 1, 54)
    assert m["reason"] == "model_requirement_pending"
    b = tmp_path / "signed"
    _, new_stage, second, _ = prepare(
        b,
        "signed",
        expected_model_number=1190,
        actual_model_number=1190,
        recorded_at="2026-01-02T00:00:00Z",
    )
    with pytest.raises(ValueError, match="Conflicting models"):
        save(db, second, plan=new_stage, evidence_root=b)


@pytest.mark.parametrize(
    ("opts", "reason"),
    [
        ({"timeout": True}, "no_response"),
        ({"actual_model_number": 1060}, "unsupported_readback_model"),
    ],
)
def test_incomplete_reads_are_not_crosschecked_inventory(tmp_path, opts, reason):
    reg, pin, trace = make_receipt(tmp_path, expected_model_number=None, **opts)
    _, r = servo_evidence.build_servo(
        "reg-run-a.json",
        trace,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id=reg["run_id"],
    )
    assert (
        r["observed_id"] is None
        and r["reason"] == reason
        and r["status"] == "INCONCLUSIVE"
    )


@pytest.mark.parametrize("right_id", [1, 2])
def test_pending_two_piece_roster_detects_address_collision_and_can_be_rechecked_against_approved_bom(
    tmp_path, capsys, right_id
):
    roots = ["left", "right"]
    bindings = []
    entries = []
    for side in roots:
        _, pin, trace = make_receipt(
            tmp_path,
            run_id=side,
            piece_id=side,
            side=side,
            expected_model_number=None,
            target_id=right_id if side == "right" else 1,
        )
        ref = f"reg-{side}.json"
        index, _ = servo_evidence.build_servo(
            ref,
            trace,
            expected_registration_sha256=pin,
            evidence_root=tmp_path,
            run_id=side,
        )
        f = tmp_path / f"{side}-index.json"
        f.write_text(json.dumps(index))
        bindings.extend(["--slot", side, str(tmp_path / ref)])
        entries.append(
            {
                "slot_id": side,
                "evidence": {
                    "ref": f.name,
                    "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                },
            }
        )

    def compare(name, override=None):
        new = tmp_path / name
        command = ["servo", "roster-plan", *bindings, "--out", str(new)]
        if override:
            cfg = tmp_path / "approved.json"
            cfg.write_text(json.dumps(override))
            command += ["--assignments", str(cfg)]
        assert cli.main(command) == 0
        pin = json.loads(capsys.readouterr().out)["roster_sha256"]
        (tmp_path / "observed.json").write_text(
            json.dumps(
                {
                    "schema": servo_roster.OBSERVATIONS,
                    "roster_sha256": pin,
                    "slots": entries,
                }
            )
        )
        return servo_roster.evaluate(
            new.name,
            "observed.json",
            expected_roster_sha256=pin,
            evidence_root=tmp_path,
        )

    original = (tmp_path / "reg-left.json").read_bytes()
    conflict = {"duplicate_primary_id"} if right_id == 1 else set()
    r = compare("pending-plan.json")
    assert {x["code"] for x in r["issues"]} == {"model_requirement_pending"} | conflict
    assert r["physical_status"] == "INCONCLUSIVE" and r["status"] == (
        "FAIL" if conflict else "INCONCLUSIVE"
    )
    r = compare(
        "approved-plan.json", {s: {"expected_model_number": 1200} for s in roots}
    )
    assert {x["code"] for x in r["issues"]} == conflict
    assert (
        r["status"] == ("FAIL" if conflict else "PASS")
        and r["physical_status"] == "INCONCLUSIVE"
    )
    assert (tmp_path / "reg-left.json").read_bytes() == original
    existing = json.loads((tmp_path / "reg-left.json").read_bytes())
    existing["expected_model_number"] = 1190
    (tmp_path / "reg-left.json").write_text(json.dumps(existing))
    assert (
        cli.main(
            [
                "servo",
                "roster-plan",
                *bindings,
                "--assignments",
                str(tmp_path / "approved.json"),
                "--out",
                str(tmp_path / "invalid"),
            ]
        )
        == 2
    )
