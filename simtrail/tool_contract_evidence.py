"""Replay locally captured chat completion files without importing or running any tool."""

import hashlib
from collections import Counter
from copy import deepcopy

from .inspection import _aware_time, _digest
from .intake import parse_input
from .quality_evidence import _pinned_attachment
from .reader_batch_evidence import _digest as _sha
from .reader_batch_evidence import _file_ref, _read, _reference, _root

CONFIG = "simtrail.tool-contract-config/1"
CAPTURE = "simtrail.tool-contract-capture/1"
INDEX = "simtrail.tool-contract-evidence/1"
BINDINGS = {
    "catalogue",
    "configuration",
    "prompts",
    "configuration_revision",
    "release_artifact",
}
CONTEXT = (
    "suite_id",
    "run_id",
    "source",
    "model",
    "model_revision",
    "software_version",
    "catalogue_sha256",
)
RELEASE = (
    "source",
    "model",
    "model_revision",
    "software_version",
    "catalogue_sha256",
    "configuration_revision",
    "configuration_sha256",
    "release_artifact_sha256",
)


# Unrecognized provider extensions can redefine the selection or response shape.
# Known sampling settings remain part of the exact request comparison.
REQUEST_OPTIONS = {
    "model",
    "tools",
    "tool_choice",
    "parallel_tool_calls",
    "temperature",
    "top_p",
    "top_k",
    "min_p",
    "repetition_penalty",
    "frequency_penalty",
    "presence_penalty",
    "seed",
    "stop",
    "max_tokens",
    "max_completion_tokens",
    "n",
    "stream",
    "modalities",
    "response_format",
    "logit_bias",
    "logprobs",
    "top_logprobs",
    "reasoning_effort",
    "verbosity",
    "metadata",
    "store",
    "user",
    "service_tier",
    "safety_identifier",
    "prompt_cache_key",
    "prompt_cache_retention",
}


def _text(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 256
        and value.isprintable()
        and value == value.strip()
    )


def core_registration(reg):
    from . import tool_contract

    if (
        not isinstance(reg, dict)
        or not {"catalogue", "configuration", "prompts", "configuration_revision"}
        <= reg.keys()
    ):
        raise ValueError(
            "Freeze the catalogue, request configuration and original prompt files."
        )
    core = tool_contract.validate_registration(
        {key: value for key, value in reg.items() if key not in BINDINGS}
    )
    _reference(reg["catalogue"])
    _reference(reg["configuration"])
    if reg.get("release_artifact") is not None:
        _reference(reg["release_artifact"])
    if (
        not _text(reg["configuration_revision"])
        or reg["catalogue_sha256"] != reg["catalogue"]["sha256"]
    ):
        raise ValueError("Catalogue digest or configuration revision mismatch.")
    prompts = reg["prompts"]
    if not isinstance(prompts, dict) or {c["case_id"] for c in core["cases"]} != set(
        prompts
    ):
        raise ValueError("Select an original prompt file for every case.")
    for c in core["cases"]:
        if _reference(prompts[c["case_id"]])["sha256"] != c["prompt_sha256"]:
            raise ValueError("Prompt does not match its registered case digest.")
    return core


def validate_registration(reg):
    core_registration(reg)
    return deepcopy(reg)


def release_descriptor_digest(descriptor):
    if not isinstance(descriptor, dict) or not set(RELEASE) <= descriptor.keys():
        raise ValueError("Supply all software release identity fields.")
    for key in RELEASE:
        value = descriptor[key]
        if key.endswith("_sha256"):
            if not (key == "release_artifact_sha256" and value is None):
                _sha(value)
        elif not _text(value):
            raise ValueError("Invalid software release identity.")
    if descriptor["source"] not in ("software-release", "synthetic", "reference"):
        raise ValueError("Unsupported release evidence source.")
    return _digest({key: descriptor[key] for key in RELEASE})


def release_identity_sha256(reg):
    core_registration(reg)
    return release_descriptor_digest(
        {
            **reg,
            "configuration_sha256": reg["configuration"]["sha256"],
            "release_artifact_sha256": (reg.get("release_artifact") or {}).get(
                "sha256"
            ),
        }
    )


def station_policy_digest(reg):
    validate_registration(reg)
    return _digest({k: v for k, v in reg.items() if k != "run_id"})


def _status(link=None, status="MISSING", reason="not_provided"):
    return {**(link or {}), "status": status, "reason": reason}


class _Inputs:
    def __init__(self, root):
        self.root = root
        self.bytes = 0

    def read(self, link):
        _reference(link)
        if self.bytes >= 128 * 1024 * 1024:
            raise ValueError("Input byte budget exhausted.")
        _, raw = _read(self.root, link["ref"], link["sha256"])
        self.bytes += len(raw)
        if self.bytes > 128 * 1024 * 1024:
            raise ValueError("Input budget exceeded.")
        return raw

    def doc(self, link):
        return parse_input(self.read(link))


def _config(config, reg, catalogue):
    expected = {
        "schema",
        "configuration_revision",
        "prompt_format",
        "response_model",
        "request_options",
    }
    if (
        not isinstance(config, dict)
        or set(config) != expected
        or config["schema"] != CONFIG
        or config["configuration_revision"] != reg["configuration_revision"]
        or config["prompt_format"] not in ("text", "messages")
        or not _text(config["response_model"])
        or not isinstance(config["request_options"], dict)
    ):
        raise ValueError("unsupported_configuration")
    options = config["request_options"]
    if (
        options.get("model") != reg["model"]
        or not options.keys() <= REQUEST_OPTIONS
        or not isinstance(options.get("tools"), list)
        or options.get("stream", False) is not False
        or type(options.get("n", 1)) is not int
        or options.get("n", 1) != 1
        or options.get("response_format", {"type": "text"}) != {"type": "text"}
        or options.get("modalities", ["text"]) != ["text"]
    ):
        raise ValueError("unsupported_request_mode")
    if (
        not isinstance(catalogue, dict)
        or catalogue.get("schema") != "simtrail.tool-catalogue/1"
        or not isinstance(catalogue.get("tools"), list)
    ):
        raise ValueError("invalid_catalogue")
    defined = {t["name"]: t["parameters"] for t in catalogue["tools"]}
    listed = {}
    for declaration in options["tools"]:
        if (
            not isinstance(declaration, dict)
            or set(declaration) != {"type", "function"}
            or declaration["type"] != "function"
        ):
            raise ValueError("unsupported_request_tool")
        f = declaration["function"]
        if (
            not isinstance(f, dict)
            or not {"name", "parameters"}
            <= f.keys()
            <= {"name", "parameters", "strict", "description"}
            or not _text(f["name"])
            or f["name"] in listed
            or f["name"] not in defined
            or _digest(f["parameters"]) != _digest(defined[f["name"]])
            or "strict" in f
            and type(f["strict"]) is not bool
            or "description" in f
            and not isinstance(f["description"], str)
        ):
            raise ValueError("request_catalogue_mismatch")
        listed[f["name"]] = f
    if set(listed) != set(defined):
        raise ValueError("request_catalogue_mismatch")
    if (
        "parallel_tool_calls" in options
        and type(options["parallel_tool_calls"]) is not bool
    ):
        raise ValueError("unsupported_tool_call_policy")
    choice = options.get("tool_choice", "auto")
    if isinstance(choice, dict):
        named = choice.get("function")
        if (
            set(choice) != {"type", "function"}
            or choice["type"] != "function"
            or not isinstance(named, dict)
            or set(named) != {"name"}
            or not _text(named["name"])
            or named["name"] not in defined
        ):
            raise ValueError("unsupported_tool_call_policy")
    elif choice not in ("auto", "none", "required"):
        raise ValueError("unsupported_tool_call_policy")
    return config


def _case_policy_covered(case, options):
    """The frozen case must enforce every provider restriction on a single completion."""
    if options.get("parallel_tool_calls") is False and case["max_calls"] > 1:
        return False
    choice = options.get("tool_choice", "auto")
    if choice == "none":
        return case["max_calls"] == 0
    if choice == "required":
        return case["min_calls"] >= 1
    if isinstance(choice, dict):
        tools = case.get(
            "allowed_tools", [t["function"]["name"] for t in options["tools"]]
        )
        return case["min_calls"] >= 1 and set(tools) == {choice["function"]["name"]}
    return True


def _messages(raw, fmt):
    if fmt == "text":
        text = raw.decode("utf-8")
        if not text.strip():
            raise ValueError("Empty prompt.")
        return [{"role": "user", "content": text}]
    array = parse_input(raw)
    if (
        not isinstance(array, list)
        or not array
        or not all(
            isinstance(m, dict)
            and m.get("role") in ("system", "developer", "user", "assistant", "tool")
            for m in array
        )
    ):
        raise ValueError("Invalid frozen prompt messages.")
    for item in array:
        content = item.get("content")
        if isinstance(content, str):
            continue
        if (
            isinstance(content, list)
            and content
            and all(
                isinstance(part, dict)
                and set(part) == {"type", "text"}
                and part["type"] == "text"
                and isinstance(part["text"], str)
                for part in content
            )
        ):
            continue
        if (
            item["role"] == "assistant"
            and content is None
            and isinstance(item.get("tool_calls"), list)
            and item["tool_calls"]
        ):
            continue  # Previous calls are inert prompt context, never the scored answer.
        raise ValueError(
            "Use text messages or explicitly frozen textual tool-call history."
        )
    return array


def _request_matches(doc, config, prompt_digest, case):
    if (
        not isinstance(doc, dict)
        or "messages" not in doc
        or _digest(doc["messages"]) != prompt_digest
    ):
        return False
    actual = {k: v for k, v in doc.items() if k != "messages"}
    expected = dict(config["request_options"])
    if "allowed_tools" in case:
        allowed = set(case["allowed_tools"])
        expected["tools"] = [
            t for t in expected["tools"] if t["function"]["name"] in allowed
        ]
        if not expected["tools"] and "tools" not in actual:
            expected.pop("tools")
    return _digest(actual) == _digest(expected)


def _reply(doc, model):
    if isinstance(doc, dict) and isinstance(doc.get("error"), dict):
        return {
            "reason": "api_error",
            "api_error_type": doc["error"].get("type")
            if _text(doc["error"].get("type"))
            else None,
        }, []
    if (
        not isinstance(doc, dict)
        or doc.get("object") != "chat.completion"
        or not _text(doc.get("id"))
    ):
        return {"reason": "unrecognized_response"}, []
    meta = {
        "response_id": doc["id"],
        "observed_model": doc.get("model") if _text(doc.get("model")) else None,
    }

    def outcome(reason, calls=None):
        return {**meta, "reason": reason}, calls or []

    if doc.get("model") != model:
        return outcome("response_model_mismatch")
    options = doc.get("choices")
    if (
        not isinstance(options, list)
        or len(options) != 1
        or not isinstance(options[0], dict)
    ):
        return outcome("ambiguous_or_missing_choice")
    choice = options[0]
    if type(choice.get("index")) is not int or choice["index"] != 0:
        return outcome("invalid_choice_index")
    finish = choice.get("finish_reason")
    meta["finish_reason"] = finish if _text(finish) else None
    if finish not in ("stop", "tool_calls"):
        return outcome(
            {"length": "truncated_response", "content_filter": "filtered_response"}.get(
                finish, "unfinished_or_unsupported_response"
            )
            if isinstance(finish, str)
            else "unfinished_or_unsupported_response"
        )
    msg = choice.get("message")
    if (
        not isinstance(msg, dict)
        or msg.get("role") != "assistant"
        or msg.get("function_call") is not None
        or msg.get("audio") is not None
    ):
        return outcome("unsupported_response_message")
    if msg.get("refusal"):
        return outcome("provider_refusal")
    calls = msg.get("tool_calls")
    if calls is None:
        calls = []
    if (
        not isinstance(calls, list)
        or len(calls) > 256
        or finish == "tool_calls"
        and not calls
    ):
        return outcome("inconsistent_tool_call_envelope")
    if not calls and (
        not isinstance(msg.get("content"), str) or not msg["content"].strip()
    ):
        return outcome("empty_assistant_message")
    normalized = []
    for entry in calls:
        f = (
            entry.get("function")
            if isinstance(entry, dict) and entry.get("type") == "function"
            else None
        )
        normalized.append(
            {
                "name": f.get("name") if isinstance(f, dict) else None,
                "arguments_json": f.get("arguments") if isinstance(f, dict) else None,
            }
        )
    return outcome("completed_response", normalized)


def _release_bytes(root, link, forbidden):
    if link is None:
        return _status()
    try:
        if link["sha256"] in forbidden:
            raise ValueError("Different original required.")
        with _pinned_attachment(root, link["ref"]) as (stream, size):
            if (
                not 0 < size <= 512 * 1024 * 1024
                or hashlib.file_digest(stream, "sha256").hexdigest() != link["sha256"]
            ):
                raise ValueError("Release file mismatch.")
        return _status(link, "VERIFIED", "release_bytes_matched")
    except (ValueError, OSError, RuntimeError):
        return _status(link, "UNVERIFIED", "release_original_unavailable")


def _attempt(context, inputs, case, config, prompt_hash, reg, core_pin):
    cid = case["case_id"]
    req = context["request"]
    response = context["response"]
    row = {
        "case_id": cid,
        "request": _status(req, "UNVERIFIED", "request_unverified"),
        "response": _status(response)
        if response is None
        else _status(response, "UNVERIFIED", "response_unverified"),
    }
    calls = []
    meta = {"reason": "missing_response"}
    try:
        if response is not None:
            raw = inputs.read(response)
            row["response"] = _status(response, "VERIFIED", "response_bytes_matched")
            try:
                reply = parse_input(raw)
            except (ValueError, RecursionError):
                meta = {"reason": "malformed_provider_json"}
            else:
                meta, calls = _reply(reply, config["response_model"])
    except (ValueError, TypeError, OSError, RuntimeError, KeyError):
        meta = {"reason": "unreadable_response"}
    paired = False
    try:
        request = inputs.doc(req)
        if prompt_hash is not None and _request_matches(
            request, config, prompt_hash, case
        ):
            row["request"] = _status(req, "VERIFIED", "matched_registered_request")
            paired = True
        else:
            row["request"] = _status(req, "UNVERIFIED", "request_context_mismatch")
    except (ValueError, TypeError, OSError, RuntimeError, KeyError):
        pass
    row.update(meta)
    if not paired:
        row["reason"] = "request_context_mismatch"
    elif not _case_policy_covered(case, config["request_options"]):
        row["reason"] = "case_tool_policy_mismatch"
    sample = {k: reg[k] for k in CONTEXT}
    sample.update(
        case_id=cid,
        prompt_sha256=case["prompt_sha256"],
        registration_sha256=core_pin,
        response_id=meta.get("response_id", f"missing-{cid}"),
        complete=row["reason"] == "completed_response",
        calls=calls,
    )
    return row, sample


def _materials(reg, link, inputs):
    ev = {
        "registration": _status(link, "VERIFIED", "independently_pinned"),
        "catalogue": _status(reg["catalogue"], "UNVERIFIED", "catalogue_unavailable"),
        "configuration": _status(
            reg["configuration"], "UNVERIFIED", "configuration_unavailable"
        ),
        "prompts": {},
    }
    issues = set()
    hard_error = False
    catalogue = config = None
    try:
        catalogue = inputs.read(reg["catalogue"])
        catalogue_doc = parse_input(catalogue)
        ev["catalogue"] = _status(
            reg["catalogue"], "VERIFIED", "catalogue_bytes_matched"
        )
        config = _config(inputs.doc(reg["configuration"]), reg, catalogue_doc)
        ev["configuration"] = _status(
            reg["configuration"], "VERIFIED", "frozen_request_options_matched"
        )
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        hard_error = True
        reason = str(exc)
        if reason in (
            "unsupported_configuration",
            "unsupported_request_mode",
            "unsupported_request_tool",
            "unsupported_tool_call_policy",
            "request_catalogue_mismatch",
        ):
            ev["configuration"]["reason"] = reason
        issues.add("catalogue_or_configuration_unverified")
    prompts = {}
    for cid, prompt in reg["prompts"].items():
        try:
            raw = inputs.read(prompt)
            prompts[cid] = (
                _digest(_messages(raw, config["prompt_format"])) if config else None
            )
            ev["prompts"][cid] = _status(prompt, "VERIFIED", "prompt_bytes_matched")
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            ev["prompts"][cid] = _status(
                prompt, "UNVERIFIED", "prompt_source_unavailable"
            )
            issues.add("unverified_prompt_file")
    # Formatting differences in a messages-array file cannot manufacture another
    # distinct trial with the same instructions and tool/call-count policy.
    signatures = {}
    duplicate_ids = set()
    if config:
        all_names = [
            tool["function"]["name"] for tool in config["request_options"]["tools"]
        ]
        for case in reg["cases"]:
            cid = case["case_id"]
            if prompts.get(cid) is None:
                continue
            signature = (
                prompts[cid],
                tuple(sorted(case.get("allowed_tools", all_names))),
                case["min_calls"],
                case["max_calls"],
            )
            if signature in signatures:
                duplicate_ids.update((signatures[signature], cid))
            else:
                signatures[signature] = cid
    if duplicate_ids:
        issues.add("duplicate_effective_request")
    return ev, catalogue, config, prompts, issues, hard_error, duplicate_ids


def _assess(root, reg, link, capture_link):
    from . import tool_contract

    core = core_registration(reg)
    core_pin = tool_contract.plan_digest(core)
    pin = link["sha256"]
    inputs = _Inputs(root)
    ev, catalogue, config, prompts, issues, hard_error, duplicate_ids = _materials(
        reg, link, inputs
    )
    ev.update(capture=_status(), attempts=[])
    recorded = None
    declared_cases = set()
    case_defs = {c["case_id"]: c for c in core["cases"]}
    seen_responses = set()
    response_ids = set()
    samples = []
    forbidden = {
        pin,
        reg["catalogue_sha256"],
        reg["configuration"]["sha256"],
        *(p["sha256"] for p in reg["prompts"].values()),
    }
    if capture_link is not None:
        forbidden.add(capture_link["sha256"])
        ev["capture"] = _status(capture_link, "UNVERIFIED", "capture_context_mismatch")
        try:
            cap = inputs.doc(capture_link)
            fields = {
                "schema",
                "registration_sha256",
                *CONTEXT,
                "configuration_revision",
                "configuration_sha256",
                "recorded_at",
                "attempts",
            }
            if (
                not isinstance(cap, dict)
                or set(cap) != fields
                or cap["schema"] != CAPTURE
                or cap["registration_sha256"] != pin
                or any(cap[k] != reg[k] for k in (*CONTEXT, "configuration_revision"))
                or cap["configuration_sha256"] != reg["configuration"]["sha256"]
                or not _aware_time(cap["recorded_at"])
                or not isinstance(cap["attempts"], list)
                or len(cap["attempts"]) > 2 * tool_contract.MAX_CASES
            ):
                raise ValueError("capture_context_mismatch")
            recorded = cap["recorded_at"]
            ev["capture"] = _status(
                capture_link, "VERIFIED", "run_bound_to_registration"
            )
            counts = Counter()
            for attempt in cap["attempts"]:
                if (
                    not isinstance(attempt, dict)
                    or set(attempt) != {"case_id", "request", "response"}
                    or not _text(attempt["case_id"])
                ):
                    raise ValueError("malformed_attempt_index")
                cid = attempt["case_id"]
                counts[cid] += 1
                declared_cases.add(cid)
                _reference(attempt["request"])
                forbidden.add(attempt["request"]["sha256"])
                if attempt["response"] is not None:
                    _reference(attempt["response"])
                    forbidden.add(attempt["response"]["sha256"])
                if cid not in case_defs:
                    issues.add("unregistered_case_attempt")
            for cid, n in counts.items():
                if n > 1:
                    issues.add("duplicate_case_attempt")
            if config:
                for attempt in cap["attempts"]:
                    cid = attempt["case_id"]
                    if cid in case_defs:
                        row, sample = _attempt(
                            attempt,
                            inputs,
                            case_defs[cid],
                            config,
                            prompts.get(cid),
                            reg,
                            core_pin,
                        )
                        if cid in duplicate_ids:
                            row["reason"] = "duplicate_effective_request"
                            sample["complete"] = False
                        ev["attempts"].append(row)
                        samples.append(sample)
                        if row["reason"] == "completed_response":
                            seen_responses.add(row["response"]["sha256"])
                            response_ids.add(row["response_id"])
                        if (
                            row["request"]["status"] == "UNVERIFIED"
                            or row["response"]["status"] == "UNVERIFIED"
                        ):
                            issues.add("unverified_request_or_response")
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            ev["capture"] = _status(
                capture_link, "UNVERIFIED", "capture_context_mismatch"
            )
            hard_error = True
            issues.add("capture_context_mismatch")
            samples = []
    release = _release_bytes(root, reg.get("release_artifact"), forbidden)
    ev["release_artifact"] = release
    if release["status"] == "UNVERIFIED":
        issues.add("release_original_unverified")
    report = tool_contract.evaluate(
        core,
        catalogue,
        samples,
        expected_registration_sha256=core_pin,
        source_integrity=not hard_error,
        input_issues=sorted(issues),
    )
    case_reasons = {}
    for attempt in ev["attempts"]:
        case_reasons.setdefault(attempt["case_id"], []).append(attempt["reason"])
    for case in report["cases"]:
        reasons = case_reasons.get(case["case_id"], [])
        case["capture_reason"] = (
            reasons[0]
            if len(reasons) == 1
            else "duplicate_case_attempt"
            if reasons
            else "capture_context_mismatch"
            if capture_link is not None and ev["capture"]["status"] != "VERIFIED"
            else "unsupported_or_missing_request_configuration"
            if case["case_id"] in declared_cases
            else "no_attempt_record"
        )
    integrity = (
        "UNVERIFIED"
        if hard_error
        or any(ev["prompts"][k]["status"] == "UNVERIFIED" for k in ev["prompts"])
        or "unverified_request_or_response" in issues
        or release["status"] == "UNVERIFIED"
        else "VERIFIED"
    )
    release_status = (
        report["status"]
        if reg["source"] == "software-release"
        and release["status"] == "VERIFIED"
        and integrity == "VERIFIED"
        else "INCONCLUSIVE"
    )
    return {
        **report,
        "release_reason": "not_software_release"
        if reg["source"] != "software-release"
        else "release_original_missing"
        if release["status"] == "MISSING"
        else "unverified_release_evidence"
        if integrity != "VERIFIED" or release["status"] != "VERIFIED"
        else "scored_captured_release",
        "registration_sha256": pin,
        "core_registration_sha256": core_pin,
        "station_policy_sha256": station_policy_digest(reg),
        "release_identity_sha256": release_identity_sha256(reg),
        "configuration_revision": reg["configuration_revision"],
        "configuration_sha256": reg["configuration"]["sha256"],
        "release_artifact_sha256": (reg.get("release_artifact") or {}).get("sha256"),
        "recorded_at": recorded,
        "acquisition_sha256": capture_link["sha256"] if capture_link else None,
        "response_sha256s": sorted(seen_responses),
        "provider_response_ids": sorted(response_ids),
        "scope": "single_assistant_completion_structure",
        "release_status": release_status,
        "evidence_integrity": integrity,
        "evidence": ev,
    }


def preflight(registration_ref, *, expected_registration_sha256, evidence_root):
    """Check source materials and request constraints before collecting any responses."""
    from . import tool_contract

    root = _root(evidence_root)
    link, raw = _read(root, registration_ref, _sha(expected_registration_sha256))
    reg = parse_input(raw)
    core = core_registration(reg)
    ev, catalogue, config, prompts, issues, hard_error, duplicate_ids = _materials(
        reg, link, _Inputs(root)
    )
    try:
        validators = tool_contract.compile_catalogue_for_cases(core, catalogue)
    except tool_contract.Unsupported as exc:
        validators = {}
        hard_error = True
        issues.add(str(exc))
    rows = []
    for case in core["cases"]:
        cid = case["case_id"]
        problems = set()
        if not prompts.get(cid):
            problems.add("prompt_or_configuration_unavailable")
        if cid in duplicate_ids:
            problems.add("duplicate_effective_request")
        allowed = set(case.get("allowed_tools", validators))
        if allowed - validators.keys() or case["min_calls"] and not allowed:
            problems.add("case_catalogue_mismatch")
        unsupported = {
            name: validators[name]
            for name in sorted(allowed & validators.keys())
            if isinstance(validators[name], str)
        }
        if unsupported:
            problems.add("unsupported_allowed_tool_schema")
        if config and not _case_policy_covered(case, config["request_options"]):
            problems.add("case_tool_policy_mismatch")
        rows.append(
            {
                "case_id": cid,
                "ready": not hard_error and not problems,
                "issues": sorted(problems),
                "unsupported_tools": unsupported,
            }
        )
    ready = all(row["ready"] for row in rows) and not issues
    forbidden = {
        link["sha256"],
        reg["catalogue_sha256"],
        reg["configuration"]["sha256"],
        *(p["sha256"] for p in reg["prompts"].values()),
    }
    release = _release_bytes(root, reg.get("release_artifact"), forbidden)
    return {
        "schema": "simtrail.tool-contract-preflight/1",
        "status": "READY_TO_COLLECT" if ready else "NOT_READY",
        "ready_to_collect": ready,
        "release_evidence_ready": reg["source"] == "software-release"
        and release["status"] == "VERIFIED",
        "source": reg["source"],
        "case_count": len(rows),
        "cases": rows,
        "issues": sorted(issues),
        "release_artifact": release,
        "registration_sha256": link["sha256"],
        "release_identity_sha256": release_identity_sha256(reg),
        "evidence": ev,
    }


def build_tool_contract(
    registration_ref,
    capture_ref,
    *,
    expected_registration_sha256,
    evidence_root,
    run_id,
):
    root = _root(evidence_root)
    link, raw = _read(root, registration_ref, _sha(expected_registration_sha256))
    reg = parse_input(raw)
    core = core_registration(reg)
    if core["run_id"] != run_id:
        raise ValueError("Run differs from selected registration.")
    capture = None
    if capture_ref is not None:
        capture, _ = _read(root, capture_ref)
        if capture["ref"].casefold() == link["ref"].casefold():
            raise ValueError("Separate the run capture from the registration.")
    index = {
        "schema": INDEX,
        "run_id": run_id,
        "registration": link,
        "capture": capture,
    }
    return index, _assess(root, reg, link, capture)


def replay_tool_contract(
    index_ref,
    *,
    expected_index_sha256,
    evidence_root,
    expected_registration_sha256=None,
):
    root = _root(evidence_root)
    _, raw = _read(root, index_ref, _sha(expected_index_sha256))
    index = parse_input(raw)
    if (
        not isinstance(index, dict)
        or set(index) != {"schema", "run_id", "registration", "capture"}
        or index["schema"] != INDEX
    ):
        raise ValueError("Unsupported tool-contract evidence index.")
    link = _reference(index["registration"])
    if (
        expected_registration_sha256 is not None
        and _sha(expected_registration_sha256) != link["sha256"]
    ):
        raise ValueError("Registration disagrees with the independent digest.")
    capture = index["capture"]
    if capture is not None:
        _reference(capture)
    refs = [_file_ref(index_ref), link["ref"]] + ([capture["ref"]] if capture else [])
    if len({r.casefold() for r in refs}) != len(refs):
        raise ValueError("Use distinct registration, capture and index files.")
    reg = parse_input(_read(root, link["ref"], link["sha256"])[1])
    if core_registration(reg)["run_id"] != index["run_id"]:
        raise ValueError("Index run ID differs from the registered run.")
    return _assess(root, reg, link, capture)
