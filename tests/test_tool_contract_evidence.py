"""The tool declarations and provider replies in these fixtures are inert data."""

import hashlib
import json

import pytest

from simtrail import tool_contract_evidence as evidence


def put(root, ref, obj):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        obj
        if isinstance(obj, bytes)
        else (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
    )
    path.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def make_release(
    root,
    *,
    source="software-release",
    run_id="run-a",
    case_count=3,
    wrong=(),
    missing=(),
    software_version="1.0",
    model="deployment",
    model_revision="weights-1",
    configuration_revision="cfg-1",
    suite_id="suite",
    release_artifact=True,
    recorded_at="2026-01-01T00:00:00Z",
):
    tool = {
        "name": "lookup",
        "parameters": {
            "type": "object",
            "properties": {"part": {"type": "string"}},
            "required": ["part"],
            "additionalProperties": False,
        },
    }
    catalogue = put(
        root,
        "release/catalogue.json",
        {
            "schema": "simtrail.tool-catalogue/1",
            "dialect": "https://json-schema.org/draft/2020-12/schema",
            "tools": [tool],
        },
    )
    options = {
        "model": model,
        "tools": [{"type": "function", "function": tool}],
        "temperature": 0,
    }
    config = put(
        root,
        "release/config.json",
        {
            "schema": evidence.CONFIG,
            "configuration_revision": configuration_revision,
            "prompt_format": "text",
            "response_model": model_revision,
            "request_options": options,
        },
    )
    cases = []
    prompts = {}
    for i in range(case_count):
        cid = f"case-{i}"
        text = f"Look up the catalogue entry for fictional part {i}."
        prompts[cid] = put(root, f"prompts/{cid}.txt", text.encode())
        cases.append(
            {
                "case_id": cid,
                "prompt_sha256": prompts[cid]["sha256"],
                "min_calls": 1,
                "max_calls": 1,
            }
        )
    artifact = (
        put(
            root,
            "release/build.bin",
            f"fixture software build {software_version}".encode(),
        )
        if release_artifact
        else None
    )
    reg = {
        "schema": "simtrail.tool-contract-registration/1",
        "suite_id": suite_id,
        "run_id": run_id,
        "source": source,
        "model": model,
        "model_revision": model_revision,
        "software_version": software_version,
        "catalogue_sha256": catalogue["sha256"],
        "threshold": {"numerator": 1, "denominator": 1},
        "cases": cases,
        "configuration_revision": configuration_revision,
        "catalogue": catalogue,
        "configuration": config,
        "prompts": prompts,
        "release_artifact": artifact,
    }
    pin = put(root, f"reg-{run_id}.json", reg)["sha256"]
    attempts = []
    for i, case in enumerate(cases):
        cid = case["case_id"]
        if i in missing:
            continue
        msg = {"role": "user", "content": (root / prompts[cid]["ref"]).read_text()}
        req = put(root, f"{run_id}/requests/{cid}.json", {**options, "messages": [msg]})
        call = {
            "type": "function",
            "id": f"call-{i}",
            "function": {
                "name": "lookup",
                "arguments": json.dumps({"part": i if i in wrong else str(i)}),
            },
        }
        response = put(
            root,
            f"{run_id}/answers/{cid}.json",
            {
                "object": "chat.completion",
                "id": f"completion-{run_id}-{i}",
                "model": model_revision,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [call],
                        },
                    }
                ],
            },
        )
        attempts.append({"case_id": cid, "request": req, "response": response})
    cap = {
        "schema": evidence.CAPTURE,
        "registration_sha256": pin,
        **{k: reg[k] for k in (*evidence.CONTEXT, "configuration_revision")},
        "configuration_sha256": config["sha256"],
        "recorded_at": recorded_at,
        "attempts": attempts,
    }
    ref = f"{run_id}/captures.json"
    put(root, ref, cap)
    return reg, pin, ref


def build(root, reg, pin, ref):
    return evidence.build_tool_contract(
        f"reg-{reg['run_id']}.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )


def replay(root, index, reg_sha=None):
    link = put(root, "records/index.json", index)
    return evidence.replay_tool_contract(
        link["ref"],
        expected_index_sha256=link["sha256"],
        expected_registration_sha256=reg_sha,
        evidence_root=root,
    )


def edit(root, ref, field, mutator):
    cap = json.loads((root / ref).read_bytes())
    link = cap["attempts"][0][field]
    obj = json.loads((root / link["ref"]).read_bytes())
    mutator(obj)
    cap["attempts"][0][field] = put(root, link["ref"], obj)
    put(root, ref, cap)


def test_verified_standalone_release_capture_and_raw_replay(tmp_path):
    reg, pin, ref = make_release(tmp_path)
    index, report = build(tmp_path, reg, pin, ref)
    assert (
        report["valid_cases"] == 3
        and report["release_status"] == report["status"] == "PASS"
    )
    assert report["evidence_integrity"] == "VERIFIED" and report["recorded_at"]
    assert report["release_identity_sha256"] == evidence.release_descriptor_digest(
        report
    )
    assert replay(tmp_path, index, pin) == report
    with pytest.raises(ValueError, match="independent digest"):
        replay(tmp_path, index, "f" * 64)
    (tmp_path / reg["release_artifact"]["ref"]).unlink()
    partial = replay(tmp_path, index)
    assert partial["release_status"] == "INCONCLUSIVE" and partial["valid_cases"] == 3


@pytest.mark.parametrize(
    "mode,reason,expected",
    [
        ("error", "api_error", "INCONCLUSIVE"),
        ("truncated", "truncated_response", "INCONCLUSIVE"),
        ("duplicates", "duplicate_case_attempt", "INCONCLUSIVE"),
        ("missing", "no_attempt_record", "INCONCLUSIVE"),
        ("null", "missing_response", "INCONCLUSIVE"),
        ("wrong_type", "completed_response", "INVALID"),
        ("wrong_json", "completed_response", "INVALID"),
        ("bad_model", "response_model_mismatch", "INCONCLUSIVE"),
        ("other_prompt", "request_context_mismatch", "INCONCLUSIVE"),
        ("wrong_options", "request_context_mismatch", "INCONCLUSIVE"),
        ("two_choices", "ambiguous_or_missing_choice", "INCONCLUSIVE"),
        ("empty", "empty_assistant_message", "INCONCLUSIVE"),
    ],
)
def test_different_reasons_are_preserved_without_call_execution(
    tmp_path, mode, reason, expected
):
    reg, pin, ref = make_release(
        tmp_path,
        missing=(0,) if mode == "missing" else (),
        wrong=(0,) if mode == "wrong_type" else (),
    )
    if mode in (
        "error",
        "truncated",
        "bad_model",
        "two_choices",
        "wrong_json",
        "empty",
    ):

        def change(resp):
            c = resp["choices"][0]
            if mode == "error":
                resp.clear()
                resp["error"] = {
                    "type": "rate_limit",
                    "message": "sensitive: never copy diagnostic text",
                }
            elif mode == "truncated":
                c["finish_reason"] = "length"
            elif mode == "bad_model":
                resp["model"] = "other build"
            elif mode == "two_choices":
                resp["choices"].append(dict(c))
            elif mode == "wrong_json":
                c["message"]["tool_calls"][0]["function"]["arguments"] = '{"part":'
            else:
                c.update(
                    finish_reason="stop", message={"role": "assistant", "content": None}
                )

        edit(tmp_path, ref, "response", change)
    elif mode in ("other_prompt", "wrong_options"):
        edit(
            tmp_path,
            ref,
            "request",
            lambda request: (
                request.update(messages=[{"role": "user", "content": "other case"}])
                if mode == "other_prompt"
                else request.update(temperature=0.9)
            ),
        )
    elif mode in ("duplicates", "null"):
        cap = json.loads((tmp_path / ref).read_bytes())
        if mode == "duplicates":
            cap["attempts"].append(dict(cap["attempts"][0]))
        else:
            cap["attempts"][0]["response"] = None
        put(tmp_path, ref, cap)
    _, report = build(tmp_path, reg, pin, ref)
    assert (
        report["cases"][0]["status"] == expected
        and report["cases"][0]["capture_reason"] == reason
    )
    assert report["expected_cases"] == 3
    assert "sensitive:" not in json.dumps(report)


def test_wrong_model_catalogue_or_configuration_cannot_reuse_old_release(tmp_path):
    reg, pin, ref = make_release(tmp_path)
    index, _ = build(tmp_path, reg, pin, ref)
    cap = json.loads((tmp_path / ref).read_bytes())
    cap["configuration_revision"] = "unknown"
    put(tmp_path, ref, cap)
    assert build(tmp_path, reg, pin, ref)[1]["valid_cases"] == 0
    assert replay(tmp_path, index)["release_status"] == "INCONCLUSIVE"
    cap["configuration_revision"] = reg["configuration_revision"]
    put(tmp_path, ref, cap)
    (tmp_path / reg["catalogue"]["ref"]).write_text("{}")
    assert build(tmp_path, reg, pin, ref)[1]["evidence_integrity"] == "UNVERIFIED"


@pytest.mark.parametrize("source", ["reference", "synthetic", "software-release"])
def test_no_publishable_release_attestation_from_partial_artifacts(tmp_path, source):
    reg, pin, ref = make_release(tmp_path, source=source, release_artifact=False)
    _, report = build(tmp_path, reg, pin, ref)
    assert report["status"] == "PASS" and report["release_status"] == "INCONCLUSIVE"
    idx, pending = build(tmp_path, reg, pin, None)
    assert pending["expected_cases"] == pending["inconclusive_cases"] == 3
    assert replay(tmp_path, idx) == pending


def test_case_tool_selection_is_frozen_and_empty_set_can_abstain(tmp_path):
    reg, _, ref = make_release(tmp_path)
    reg["cases"][0].update(allowed_tools=[], min_calls=0, max_calls=0)
    pin = put(tmp_path, "reg-run-a.json", reg)["sha256"]
    cap = json.loads((tmp_path / ref).read_bytes())
    cap["registration_sha256"] = pin
    put(tmp_path, ref, cap)
    _, stale = build(tmp_path, reg, pin, ref)
    assert stale["cases"][0]["capture_reason"] == "request_context_mismatch"
    edit(tmp_path, ref, "request", lambda req: req.pop("tools"))
    edit(
        tmp_path,
        ref,
        "response",
        lambda resp: resp["choices"][0].update(
            finish_reason="stop",
            message={"role": "assistant", "content": "No action needed."},
        ),
    )
    assert build(tmp_path, reg, pin, ref)[1]["valid_cases"] == 3


def test_invalid_tool_arguments_cannot_be_hidden_by_deleting_answers(tmp_path):
    reg, pin, ref = make_release(tmp_path, case_count=100, wrong=(0, 1), missing=(2,))
    _, report = build(tmp_path, reg, pin, ref)
    assert (
        report["expected_cases"],
        report["valid_cases"],
        report["invalid_cases"],
        report["inconclusive_cases"],
    ) == (100, 97, 2, 1)
    assert report["status"] == "FAIL"
    assert evidence.station_policy_digest(reg) == evidence.station_policy_digest(
        {**reg, "run_id": "new"}
    )
    assert evidence.release_identity_sha256(reg) == evidence.release_identity_sha256(
        {**reg, "run_id": "new", "suite_id": "other"}
    )
    assert evidence.release_identity_sha256(reg) != evidence.release_identity_sha256(
        {**reg, "model_revision": "weights-2"}
    )


def test_reused_completion_identifiers_and_deleted_prompt_do_not_count_twice(tmp_path):
    reg, pin, ref = make_release(tmp_path)
    cap = json.loads((tmp_path / ref).read_bytes())
    cap["attempts"][1]["response"] = cap["attempts"][0]["response"]
    put(tmp_path, ref, cap)
    index, report = build(tmp_path, reg, pin, ref)
    assert report["inconclusive_cases"] == 2 and report["valid_cases"] == 1
    (tmp_path / reg["prompts"]["case-2"]["ref"]).unlink()
    assert replay(tmp_path, index)["valid_cases"] == 0


def test_local_bundle_cannot_read_answer_or_prompt_outside_selected_root(tmp_path):
    root = tmp_path / "bundle"
    reg, pin, ref = make_release(root)
    index, _ = build(root, reg, pin, ref)
    prompt = root / reg["prompts"]["case-0"]["ref"]
    outside = tmp_path / "external"
    prompt.rename(outside)
    prompt.symlink_to(outside)
    report = replay(root, index)
    assert (
        report["evidence_integrity"] == "UNVERIFIED"
        and report["cases"][0]["status"] == "INCONCLUSIVE"
    )


def apply_case_policy(root, reg, ref, options, min_calls, max_calls):
    config = json.loads((root / reg["configuration"]["ref"]).read_bytes())
    config["request_options"].update(options)
    reg["configuration"] = put(root, "release/config.json", config)
    reg["cases"][0].update(min_calls=min_calls, max_calls=max_calls)
    pin = put(root, "reg-run-a.json", reg)["sha256"]
    cap = json.loads((root / ref).read_bytes())
    cap.update(
        registration_sha256=pin, configuration_sha256=reg["configuration"]["sha256"]
    )
    put(root, ref, cap)
    edit(root, ref, "request", lambda req: req.update(options))
    return pin


@pytest.mark.parametrize(
    "options,limits,status",
    [
        ({"tool_choice": "none"}, (0, 0), "INVALID"),
        ({"tool_choice": "none"}, (0, 1), "INCONCLUSIVE"),
        ({"tool_choice": "required"}, (1, 1), "VALID"),
        ({"tool_choice": "required"}, (0, 1), "INCONCLUSIVE"),
        (
            {"tool_choice": {"type": "function", "function": {"name": "lookup"}}},
            (1, 1),
            "VALID",
        ),
        (
            {"tool_choice": {"type": "function", "function": {"name": "lookup"}}},
            (0, 1),
            "INCONCLUSIVE",
        ),
        ({"parallel_tool_calls": False}, (1, 2), "INCONCLUSIVE"),
        ({"parallel_tool_calls": False}, (1, 1), "VALID"),
        ({"parallel_tool_calls": 0}, (1, 1), "INCONCLUSIVE"),
        ({"tool_choice": "vendor-forced"}, (1, 1), "INCONCLUSIVE"),
        ({"n": 2}, (1, 1), "INCONCLUSIVE"),
        ({"response_format": {"type": "json_schema"}}, (1, 1), "INCONCLUSIVE"),
    ],
)
def test_registered_case_must_enforce_request_call_policy(
    tmp_path, options, limits, status
):
    reg, _, ref = make_release(tmp_path, case_count=1)
    pin = apply_case_policy(tmp_path, reg, ref, options, *limits)
    _, report = build(tmp_path, reg, pin, ref)
    assert report["cases"][0]["status"] == status


def test_forced_tool_with_multiple_other_allowed_names_is_not_proven(tmp_path):
    reg, _, ref = make_release(tmp_path, case_count=1)
    cat = json.loads((tmp_path / reg["catalogue"]["ref"]).read_bytes())
    other = {"name": "other", "parameters": {"type": "object"}}
    cat["tools"].append(other)
    reg["catalogue"] = put(tmp_path, reg["catalogue"]["ref"], cat)
    reg["catalogue_sha256"] = reg["catalogue"]["sha256"]
    capture = json.loads((tmp_path / ref).read_bytes())
    capture["catalogue_sha256"] = reg["catalogue_sha256"]
    put(tmp_path, ref, capture)
    config = json.loads((tmp_path / reg["configuration"]["ref"]).read_bytes())
    options = {
        "tools": [
            *config["request_options"]["tools"],
            {"type": "function", "function": other},
        ],
        "tool_choice": {"type": "function", "function": {"name": "lookup"}},
    }
    pin = apply_case_policy(tmp_path, reg, ref, options, 1, 1)
    _, report = build(tmp_path, reg, pin, ref)
    assert report["cases"][0]["capture_reason"] == "case_tool_policy_mismatch"
    assert report["release_status"] == "INCONCLUSIVE"


def test_parallel_disabled_multiple_actual_calls_are_invalid_in_a_one_call_case(
    tmp_path,
):
    reg, _, ref = make_release(tmp_path, case_count=1)
    pin = apply_case_policy(tmp_path, reg, ref, {"parallel_tool_calls": False}, 0, 1)

    def multiple(doc):
        calls = doc["choices"][0]["message"]["tool_calls"]
        calls.append({**calls[0], "id": "second"})

    edit(tmp_path, ref, "response", multiple)
    assert build(tmp_path, reg, pin, ref)[1]["invalid_cases"] == 1


def test_transport_truncation_is_not_a_tool_argument_error(tmp_path):
    reg, pin, ref = make_release(tmp_path, case_count=1)
    cap = json.loads((tmp_path / ref).read_bytes())
    answer = cap["attempts"][0]["response"]
    cap["attempts"][0]["response"] = put(
        tmp_path, answer["ref"], b'{"object":"chat.completion","choices":['
    )
    put(tmp_path, ref, cap)
    _, report = build(tmp_path, reg, pin, ref)
    assert (
        report["evidence_integrity"] == "VERIFIED"
        and report["cases"][0]["capture_reason"] == "malformed_provider_json"
    )
    assert report["inconclusive_cases"] == 1 and report["invalid_cases"] == 0


def test_preflight_separates_collectable_files_and_actual_release_proof(tmp_path):
    reg, pin, _ = make_release(tmp_path, case_count=3, release_artifact=False)
    result = evidence.preflight(
        "reg-run-a.json", expected_registration_sha256=pin, evidence_root=tmp_path
    )
    assert result["ready_to_collect"] and result["status"] == "READY_TO_COLLECT"
    assert result["case_count"] == 3 and not result["release_evidence_ready"]
    assert not ({"valid_cases", "invalid_cases", "release_status"} & result.keys())
    (tmp_path / reg["prompts"]["case-1"]["ref"]).unlink()
    bad = evidence.preflight(
        "reg-run-a.json", expected_registration_sha256=pin, evidence_root=tmp_path
    )
    assert not bad["ready_to_collect"] and not bad["cases"][1]["ready"]
    assert bad["cases"][0]["ready"]


def test_preflight_detects_unscorable_case_policy_before_answers(tmp_path):
    reg, _, ref = make_release(tmp_path, case_count=1)
    pin = apply_case_policy(tmp_path, reg, ref, {"tool_choice": "none"}, 0, 1)
    result = evidence.preflight(
        "reg-run-a.json", expected_registration_sha256=pin, evidence_root=tmp_path
    )
    assert result["status"] == "NOT_READY" and result["release_evidence_ready"]
    assert result["cases"][0]["issues"] == ["case_tool_policy_mismatch"]


def test_preflight_detects_unavailable_external_schema_without_fetching(tmp_path):
    reg, _, _ = make_release(tmp_path, case_count=1)
    cat = json.loads((tmp_path / reg["catalogue"]["ref"]).read_bytes())
    cat["tools"][0]["parameters"] = {"$ref": "https://example.invalid/unresolved.json"}
    reg["catalogue"] = put(tmp_path, "release/catalogue.json", cat)
    reg["catalogue_sha256"] = reg["catalogue"]["sha256"]
    cfg = json.loads((tmp_path / reg["configuration"]["ref"]).read_bytes())
    cfg["request_options"]["tools"][0]["function"] = cat["tools"][0]
    reg["configuration"] = put(tmp_path, "release/config.json", cfg)
    pin = put(tmp_path, "reg-run-a.json", reg)["sha256"]
    result = evidence.preflight(
        "reg-run-a.json", expected_registration_sha256=pin, evidence_root=tmp_path
    )
    assert (
        not result["ready_to_collect"]
        and "unsupported_allowed_tool_schema" in result["cases"][0]["issues"]
    )


def test_identical_effective_messages_cannot_be_new_cases_by_formatting_json(tmp_path):
    reg, _, ref = make_release(tmp_path, case_count=2)
    cfg = json.loads((tmp_path / reg["configuration"]["ref"]).read_bytes())
    cfg["prompt_format"] = "messages"
    reg["configuration"] = put(tmp_path, "release/config.json", cfg)
    cap = json.loads((tmp_path / ref).read_bytes())
    cap["configuration_sha256"] = reg["configuration"]["sha256"]
    for i, c in enumerate(reg["cases"]):
        cid = c["case_id"]
        messages = [{"role": "user", "content": "Same actual instructions"}]
        raw = json.dumps(messages, indent=i + 1).encode()
        reg["prompts"][cid] = put(tmp_path, reg["prompts"][cid]["ref"], raw)
        c["prompt_sha256"] = reg["prompts"][cid]["sha256"]
        pair = cap["attempts"][i]
        req = {**cfg["request_options"], "messages": messages}
        pair["request"] = put(tmp_path, pair["request"]["ref"], req)
    pin = put(tmp_path, "reg-run-a.json", reg)["sha256"]
    cap["registration_sha256"] = pin
    put(tmp_path, ref, cap)
    chosen = evidence.preflight(
        "reg-run-a.json", expected_registration_sha256=pin, evidence_root=tmp_path
    )
    assert not chosen["ready_to_collect"] and all(
        not c["ready"] for c in chosen["cases"]
    )
    report = build(tmp_path, reg, pin, ref)[1]
    assert report["valid_cases"] == 0 and report["release_status"] == "INCONCLUSIVE"


def test_reference_to_a_remote_image_does_not_freeze_the_actual_model_input(tmp_path):
    reg, _, _ = make_release(tmp_path, case_count=1)
    cfg = json.loads((tmp_path / reg["configuration"]["ref"]).read_bytes())
    cfg["prompt_format"] = "messages"
    reg["configuration"] = put(tmp_path, "release/config.json", cfg)
    cid = "case-0"
    reg["prompts"][cid] = put(
        tmp_path,
        "prompts/image.json",
        [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": "https://example.invalid/changing.png"},
                    }
                ],
            }
        ],
    )
    reg["cases"][0]["prompt_sha256"] = reg["prompts"][cid]["sha256"]
    pin = put(tmp_path, "reg-run-a.json", reg)["sha256"]
    report = evidence.preflight(
        "reg-run-a.json", expected_registration_sha256=pin, evidence_root=tmp_path
    )
    assert not report["ready_to_collect"] and report["cases"][0]["ready"] is False
