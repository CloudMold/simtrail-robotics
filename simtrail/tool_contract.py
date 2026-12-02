"""Score recorded tool calls against a frozen local catalogue. Never invoke a tool."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

from .inspection import _digest
from .quality_readers import _integer, _keys, _sha, _text

REGISTRATION = "simtrail.tool-contract-registration/1"
CATALOGUE = "simtrail.tool-catalogue/1"
REPORT = "simtrail.tool-contract-report/1"
DIALECT = "https://json-schema.org/draft/2020-12/schema"
RULE_VERSION = "tool-contract/1.0"
IDENTITY = (
    "source",
    "suite_id",
    "run_id",
    "model",
    "model_revision",
    "software_version",
    "catalogue_sha256",
)
MAX_ARGUMENT_BYTES = 256 * 1024
MAX_CASES = 10_000
MAX_CALLS = 256
ISSUE_LIMIT = 64
ANNOTATIONS = {
    "$schema",
    "$id",
    "$defs",
    "$anchor",
    "$dynamicAnchor",
    "$comment",
    "title",
    "description",
    "default",
    "examples",
    "deprecated",
    "readOnly",
    "writeOnly",
    "contentEncoding",
    "contentMediaType",
    "contentSchema",
    "then",
    "else",
    "minContains",
    "maxContains",
}


class Unsupported(ValueError):
    """An offline capability or resource limit prevents reliable scoring."""


def _tool_name(name):
    return (
        isinstance(name, str)
        and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", name) is not None
    )


def _number(text):
    if len(text) > 1024:
        raise Unsupported("numeric_resource_limit")
    try:
        decimal = Decimal(text)
    except ArithmeticError as exc:
        raise Unsupported("numeric_resource_limit") from exc
    if abs(decimal.adjusted()) > 4096 or abs(decimal.as_tuple().exponent) > 4096:
        raise Unsupported("numeric_resource_limit")
    exact = Fraction(decimal)
    return exact.numerator if exact.denominator == 1 else exact


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _invalid_number(_):
    raise ValueError("nonfinite_json_number")


def _json(text):
    return json.loads(
        text,
        object_pairs_hook=_pairs,
        parse_constant=_invalid_number,
        parse_int=_number,
        parse_float=_number,
    )


def validate_registration(reg):
    if (
        not _keys(reg, {"schema", *IDENTITY, "threshold", "cases"})
        or reg["schema"] != REGISTRATION
    ):
        raise ValueError("Invalid tool-contract registration.")
    if (
        reg["source"] not in ("software-release", "synthetic", "reference")
        or not _sha(reg["catalogue_sha256"])
        or not all(_text(reg[k], 256) for k in IDENTITY if k != "catalogue_sha256")
    ):
        raise ValueError(
            "Declare the frozen release, model revision, suite and catalogue identity."
        )
    threshold = reg["threshold"]
    if (
        not _keys(threshold, {"numerator", "denominator"})
        or not _integer(threshold["denominator"], 1, 10**9)
        or not _integer(threshold["numerator"], 0, threshold["denominator"])
    ):
        raise ValueError("Use an integer proportion between zero and one.")
    cases = reg["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise ValueError("A suite requires 1–10000 predefined cases.")
    ids = set()
    questions = set()
    for case in cases:
        fields = {"case_id", "prompt_sha256", "min_calls", "max_calls"}
        if (
            not (_keys(case, fields) or _keys(case, fields | {"allowed_tools"}))
            or not _text(case["case_id"], 256)
            or case["case_id"].casefold() in ids
            or not _sha(case["prompt_sha256"])
            or not _integer(case["min_calls"], 0, MAX_CALLS)
            or not _integer(case["max_calls"], case["min_calls"], MAX_CALLS)
        ):
            raise ValueError(
                "Freeze distinct case IDs, prompt fingerprints and an inclusive call-count range."
            )
        ids.add(case["case_id"].casefold())
        if "allowed_tools" in case:
            names = case["allowed_tools"]
            if (
                not isinstance(names, list)
                or len(names) > 1024
                or not all(_tool_name(n) for n in names)
                or len(set(names)) != len(names)
            ):
                raise ValueError(
                    "A case tool list requires distinct registered tool names."
                )
        signature = (
            case["prompt_sha256"],
            tuple(sorted(case["allowed_tools"])) if "allowed_tools" in case else None,
            case["min_calls"],
            case["max_calls"],
        )
        if signature in questions:
            raise ValueError(
                "Duplicate input bytes and identical offered tools and call-count policy in the frozen suite."
            )
        questions.add(signature)
    return deepcopy(reg)


def plan_digest(registration):
    return _digest(validate_registration(registration))


def policy_digest(registration):
    policy = validate_registration(registration)
    del policy["run_id"]
    return _digest(policy)


def _compile(schema):
    # The default Draft 2020-12 format vocabulary annotates. No input URL, path,
    # custom vocabulary or external schema resource is ever resolved.
    offline = Registry()
    if not isinstance(schema, (dict, bool)):
        raise Unsupported("invalid_tool_schema")
    resolver = offline.resolver_with_root(DRAFT202012.create_resource(schema))
    pending = [schema]
    visited = set()
    while pending:
        node = pending.pop()
        if type(node) is bool or id(node) in visited:
            continue
        if not isinstance(node, dict):
            raise Unsupported("invalid_tool_schema")
        visited.add(id(node))
        if len(visited) > 10_000:
            raise Unsupported("schema_resource_limit")
        if node.get("$schema", DIALECT) != DIALECT:
            raise Unsupported("unsupported_dialect")
        if node.keys() - (Draft202012Validator.VALIDATORS.keys() | ANNOTATIONS):
            raise Unsupported("unsupported_schema_keyword")
        if node is not schema and "$id" in node:
            raise Unsupported("nested_schema_resource")
        for key in ("$ref", "$dynamicRef"):
            if key in node:
                ref = node[key]
                if not isinstance(ref, str) or not ref.startswith("#"):
                    raise Unsupported("external_schema_reference")
                try:
                    target = resolver.lookup(ref).contents
                except Unresolvable as exc:
                    raise Unsupported("unresolved_schema_reference") from exc
                pending.append(target)
        pending.extend(DRAFT202012.subresources_of(node))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=offline)


def _catalogue(raw, pin):
    if (
        not isinstance(raw, bytes)
        or len(raw) > 4_000_000
        or hashlib.sha256(raw).hexdigest() != pin
    ):
        raise Unsupported("catalogue_unavailable_or_changed")
    try:
        catalogue = _json(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise Unsupported("invalid_catalogue_json") from exc
    if (
        not _keys(catalogue, {"schema", "dialect", "tools"})
        or catalogue["schema"] != CATALOGUE
        or catalogue["dialect"] != DIALECT
    ):
        raise Unsupported("unsupported_catalogue_or_dialect")
    tools = catalogue["tools"]
    if not isinstance(tools, list) or len(tools) > 1024:
        raise Unsupported("invalid_catalogue_tools")
    validators = {}
    for spec in tools:
        if (
            not _keys(spec, {"name", "parameters"})
            or not _tool_name(spec["name"])
            or spec["name"] in validators
        ):
            raise Unsupported("invalid_or_duplicate_catalogue_tool")
        try:
            validators[spec["name"]] = _compile(spec["parameters"])
        except Unsupported as exc:
            validators[spec["name"]] = str(exc)
        except (
            SchemaError,
            Unresolvable,
            ValueError,
            TypeError,
            AttributeError,
            RecursionError,
            OverflowError,
            re.error,
        ):
            validators[spec["name"]] = "invalid_tool_schema"
    return validators


def _pointer(parts):
    path = "".join("/" + str(k).replace("~", "~0").replace("/", "~1") for k in parts)
    return path.encode("utf-8", "backslashreplace").decode("utf-8")


def _json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    return "integer" if isinstance(value, int) else "number"


def _issue(code, index=None, tool=None, path=None, keyword=None):
    return {
        "code": code,
        "call_index": index,
        "tool": tool,
        "instance_path": path,
        "keyword": keyword,
    }


def _call(call, index, validators, allowed):
    if not _keys(call, {"name", "arguments_json"}):
        return "INVALID", [_issue("malformed_call", index)]
    name = call["name"]
    if not _tool_name(name):
        return "INVALID", [_issue("invalid_tool_name", index)]
    if name not in validators:
        return "INVALID", [_issue("unregistered_tool", index, name)]
    if name not in allowed:
        return "INVALID", [_issue("tool_not_offered_for_case", index, name)]
    text = call["arguments_json"]
    if not isinstance(text, str):
        return "INVALID", [_issue("arguments_not_json_text", index, name)]
    try:
        if (
            len(text) > MAX_ARGUMENT_BYTES
            or len(text.encode("utf-8")) > MAX_ARGUMENT_BYTES
        ):
            raise Unsupported("argument_resource_limit")
        instance = _json(text)
    except (Unsupported, RecursionError):
        return "INCONCLUSIVE", [_issue("argument_resource_limit", index, name)]
    except (UnicodeError, ValueError) as exc:
        code = (
            str(exc)
            if str(exc) in ("duplicate_json_key", "nonfinite_json_number")
            else "invalid_arguments_json"
        )
        return "INVALID", [_issue(code, index, name)]
    validator = validators[name]
    if isinstance(validator, str):
        return "INCONCLUSIVE", [_issue(validator, index, name)]
    issues = []
    seen = set()
    try:
        for violation in validator.iter_errors(instance):
            path = list(violation.absolute_path)
            paths = [path]
            if violation.validator == "required" and isinstance(
                violation.instance, dict
            ):
                paths = [
                    [*path, k]
                    for k in violation.validator_value
                    if k not in violation.instance
                ]
            for path in paths:
                key = (_pointer(path), violation.validator)
                if key in seen:
                    continue
                seen.add(key)
                issue = _issue("schema_violation", index, name, *key)
                if violation.validator == "type":
                    issue.update(
                        expected_type=violation.validator_value,
                        observed_type=_json_type(violation.instance),
                    )
                issues.append(issue)
                if len(issues) > ISSUE_LIMIT:
                    return "INVALID", issues
    except (
        Unresolvable,
        RecursionError,
        ArithmeticError,
        re.error,
        ValueError,
        TypeError,
    ):
        if issues:
            return "INVALID", issues
        return "INCONCLUSIVE", [_issue("schema_evaluation_unsupported", index, name)]
    return ("INVALID" if issues else "VALID"), issues


def _case(case, matches, reg, pin, validators, catalogue_error, duplicate_responses):
    row = {
        **case,
        "status": "INCONCLUSIVE",
        "reason": None,
        "response_id": None,
        "call_count": None,
        "issues": [],
        "issues_truncated": False,
        "calls_checked": 0,
    }
    if catalogue_error:
        row["reason"] = catalogue_error
        return row
    allowed = set(case.get("allowed_tools", validators))
    if allowed - validators.keys() or case["min_calls"] > 0 and not allowed:
        row["reason"] = "case_catalogue_mismatch"
        return row
    if len(matches) != 1:
        row["reason"] = "duplicate_case_response" if matches else "missing_response"
        return row
    sample = matches[0]
    common = {"case_id", "prompt_sha256", *IDENTITY, "response_id", "complete", "calls"}
    if not (_keys(sample, common) or _keys(sample, common | {"registration_sha256"})):
        row["reason"] = "invalid_response_envelope"
        return row
    if (
        sample["prompt_sha256"] != case["prompt_sha256"]
        or any(sample[k] != reg[k] for k in IDENTITY)
        or sample.get("registration_sha256", pin) != pin
    ):
        row["reason"] = "response_identity_mismatch"
        return row
    rid = sample["response_id"]
    if not _text(rid, 256) or rid in duplicate_responses:
        row["reason"] = "missing_or_reused_response_id"
        return row
    row["response_id"] = rid
    calls = sample["calls"]
    if sample["complete"] is not True or not isinstance(calls, list):
        row["reason"] = "incomplete_response"
        return row
    row["call_count"] = len(calls)
    states = set()
    details = []
    if not case["min_calls"] <= len(calls) <= case["max_calls"]:
        states.add("INVALID")
        details.append(_issue("call_count_out_of_range"))
    for i, call in enumerate(calls[:MAX_CALLS]):
        row["calls_checked"] += 1
        state, issues = _call(call, i, validators, allowed)
        states.add(state)
        room = ISSUE_LIMIT - len(details)
        details.extend(issues[:room])
        if len(issues) > room:
            row["issues_truncated"] = True
    if len(calls) > MAX_CALLS:
        row["issues_truncated"] = True
    status = (
        "INVALID"
        if "INVALID" in states
        else "INCONCLUSIVE"
        if "INCONCLUSIVE" in states
        else "VALID"
    )
    row.update(
        status=status,
        reason={
            "INVALID": "invalid_tool_response",
            "VALID": "structurally_valid",
            "INCONCLUSIVE": "schema_or_input_unsupported",
        }[status],
        issues=details,
    )
    return row


def compile_catalogue_for_cases(reg, catalogue_bytes):
    """Prepare offline validators and check that the registered trials are distinct."""
    validators = _catalogue(catalogue_bytes, reg["catalogue_sha256"])
    effective = set()
    for c in reg["cases"]:
        signature = (
            c["prompt_sha256"],
            tuple(sorted(c.get("allowed_tools", validators))),
            c["min_calls"],
            c["max_calls"],
        )
        if signature in effective:
            raise Unsupported("duplicate_effective_case")
        effective.add(signature)
    return validators


def evaluate(
    registration,
    catalogue_bytes,
    samples,
    *,
    expected_registration_sha256,
    source_integrity=True,
    input_issues=(),
):
    reg = validate_registration(registration)
    pin = _digest(reg)
    if not _sha(expected_registration_sha256) or expected_registration_sha256 != pin:
        raise ValueError(
            "Registration differs from the independently frozen suite digest."
        )
    if not isinstance(samples, list) or len(samples) > 2 * MAX_CASES:
        raise ValueError("Supply a bounded list of response records.")
    if (
        type(source_integrity) is not bool
        or not isinstance(input_issues, (list, tuple, set, frozenset))
        or not all(_text(x, 256) for x in input_issues)
    ):
        raise ValueError("Invalid acquisition integrity evidence.")
    validators = {}
    catalogue_error = None
    try:
        validators = compile_catalogue_for_cases(reg, catalogue_bytes)
    except Unsupported as exc:
        catalogue_error = str(exc)
    if not source_integrity:
        catalogue_error = "unverified_raw_source"
    groups = defaultdict(list)
    responses = Counter()
    issues = set(input_issues)
    ids = {c["case_id"] for c in reg["cases"]}
    for sample in samples:
        if isinstance(sample, dict) and _text(sample.get("response_id"), 256):
            responses[sample["response_id"]] += 1
        if (
            not isinstance(sample, dict)
            or not _text(sample.get("case_id"), 256)
            or sample["case_id"] not in ids
        ):
            issues.add("unregistered_or_unidentifiable_response")
            continue
        groups[sample["case_id"]].append(sample)
    reused = {k for k, n in responses.items() if n > 1}
    rows = [
        _case(
            case, groups[case["case_id"]], reg, pin, validators, catalogue_error, reused
        )
        for case in reg["cases"]
    ]
    counts = Counter(r["status"] for r in rows)
    valid, invalid, unknown = counts["VALID"], counts["INVALID"], counts["INCONCLUSIVE"]
    total = len(rows)
    threshold = reg["threshold"]
    maximum = valid + unknown
    possible = maximum * threshold["denominator"] >= total * threshold["numerator"]
    status = (
        "FAIL"
        if not possible
        else "INCONCLUSIVE"
        if unknown or issues or catalogue_error
        else "PASS"
    )
    if catalogue_error:
        issues.add(catalogue_error)
    return {
        "schema": REPORT,
        "rule_version": RULE_VERSION,
        "registration_sha256": pin,
        "policy_sha256": policy_digest(reg),
        **{k: reg[k] for k in IDENTITY},
        "threshold": threshold,
        "expected_cases": total,
        "valid_cases": valid,
        "invalid_cases": invalid,
        "inconclusive_cases": unknown,
        "minimum_valid": valid,
        "maximum_valid": maximum,
        "threshold_possible": possible,
        "status": status,
        "release_status": status
        if reg["source"] == "software-release"
        else "INCONCLUSIVE",
        "disposition": "structural_criterion_only",
        "issues": sorted(issues),
        "cases": rows,
    }
