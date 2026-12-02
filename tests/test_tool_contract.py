import hashlib
import json
import socket

import pytest

from simtrail import tool_contract as t


def sha(s):
    return hashlib.sha256(s).hexdigest()


def encoded(value):
    return json.dumps(value, separators=(",", ":")).encode()


def fixture(n=1, *, threshold=(1, 1), source="software-release", schema=None):
    params = {
        "type": "object",
        "properties": {
            "sku": {"type": "string"},
            "count": {"type": "integer", "minimum": 1},
            "mode": {"enum": ["stock", "backorder"]},
        },
        "required": ["sku", "count"],
        "additionalProperties": False,
    }
    catalog = encoded(
        {
            "schema": t.CATALOGUE,
            "dialect": t.DIALECT,
            "tools": [
                {
                    "name": "stock.lookup",
                    "parameters": params if schema is None else schema,
                },
                {
                    "name": "health",
                    "parameters": {
                        "type": "object",
                        "properties": {"bar": {"type": "string"}},
                    },
                },
            ],
        }
    )
    ids = {
        "source": source,
        "suite_id": "suite",
        "model": "target",
        "model_revision": "llm@rev",
        "software_version": "release@rev",
        "run_id": "run",
        "catalogue_sha256": sha(catalog),
    }
    cases = [
        {
            "case_id": f"q{i}",
            "prompt_sha256": sha(f"original prompt {i}".encode()),
            "min_calls": 1,
            "max_calls": 2,
        }
        for i in range(n)
    ]
    reg = {
        "schema": t.REGISTRATION,
        **ids,
        "threshold": {"numerator": threshold[0], "denominator": threshold[1]},
        "cases": cases,
    }
    samples = [
        {
            **ids,
            "case_id": c["case_id"],
            "prompt_sha256": c["prompt_sha256"],
            "response_id": "response-" + c["case_id"],
            "complete": True,
            "calls": [
                {"name": "stock.lookup", "arguments_json": '{"sku":"blue","count":1}'}
            ],
        }
        for c in cases
    ]
    return reg, catalog, samples


def score(reg, cat, rows, **flags):
    return t.evaluate(
        reg, cat, rows, expected_registration_sha256=t.plan_digest(reg), **flags
    )


@pytest.mark.parametrize(
    ("arg", "code", "path", "keyword"),
    [
        ('{"count":1}', "schema_violation", "/sku", "required"),
        ('{"sku":"blue","count":true}', "schema_violation", "/count", "type"),
        ('{"sku":"blue","count":"1"}', "schema_violation", "/count", "type"),
        ('{"sku":"blue","count":0}', "schema_violation", "/count", "minimum"),
        (
            '{"sku":"blue","count":1,"mode":"other"}',
            "schema_violation",
            "/mode",
            "enum",
        ),
        (
            '{"sku":"blue","count":1,"extra":0}',
            "schema_violation",
            "",
            "additionalProperties",
        ),
        ('{"sku":"blue","count":1,"count":2}', "duplicate_json_key", None, None),
        ('{"sku":"blue","count":NaN}', "nonfinite_json_number", None, None),
        ('{"sku":"blue","count":-Infinity}', "nonfinite_json_number", None, None),
        ('{"sku":"blue"', "invalid_arguments_json", None, None),
        (None, "arguments_not_json_text", None, None),
    ],
)
def test_complete_wrong_arguments_are_invalid_with_path(arg, code, path, keyword):
    r, c, rows = fixture()
    rows[0]["calls"][0]["arguments_json"] = arg
    report = score(r, c, rows)
    assert report["status"] == "FAIL" and report["invalid_cases"] == 1
    issue = report["cases"][0]["issues"][0]
    assert {
        k: issue[k] for k in ("call_index", "tool", "code", "instance_path", "keyword")
    } == {
        "call_index": 0,
        "tool": "stock.lookup",
        "code": code,
        "instance_path": path,
        "keyword": keyword,
    }


def test_names_per_case_count_policies_and_optional_properties():
    r, c, rows = fixture(4)
    rows[0]["calls"][0]["name"] = "other"
    r["cases"][1]["allowed_tools"] = ["stock.lookup"]
    rows[1]["calls"][0]["name"] = "health"
    r["cases"][2].update(allowed_tools=[], min_calls=0, max_calls=0)
    rows[2]["calls"] = []
    # health has no additionalProperties=false. Extra properties remain valid JSON Schema.
    rows[3]["calls"] = [{"name": "health", "arguments_json": '{"extra":"accepted"}'}]
    report = score(r, c, rows)
    assert [x["status"] for x in report["cases"]] == [
        "INVALID",
        "INVALID",
        "VALID",
        "VALID",
    ]
    assert [x["issues"][0]["code"] for x in report["cases"][:2]] == [
        "unregistered_tool",
        "tool_not_offered_for_case",
    ]
    rows[2]["calls"] = rows[1]["calls"]
    assert score(r, c, rows)["cases"][2]["status"] == "INVALID"


def test_each_question_is_counted_once_even_if_multiple_wrong_calls():
    reg, c, rows = fixture(2, threshold=(1, 2))
    rows[0]["calls"].append({"name": "unknown", "arguments_json": "{}"})
    rows[0]["calls"][0]["arguments_json"] = '{"sku":"x","count":false}'
    r = score(reg, c, rows)
    assert r["expected_cases"] == 2 and r["valid_cases"] == r["invalid_cases"] == 1
    assert (
        r["cases"][0]["calls_checked"] == 2
        and r["cases"][0]["issues"][1]["call_index"] == 1
    )
    assert r["status"] == r["release_status"] == "PASS"


def test_required_missing_calls_valid_no_call_and_wrong_semantics_are_distinct():
    r, c, rows = fixture(3)
    rows[0]["calls"] = []
    r["cases"][1].update(min_calls=0, max_calls=1)
    rows[1]["calls"] = []
    rows[2]["calls"][0]["arguments_json"] = '{"sku":"a-different-valid-sku","count":2}'
    assert [x["status"] for x in score(r, c, rows)["cases"]] == [
        "INVALID",
        "VALID",
        "VALID",
    ]


def test_exact_threshold_and_complete_coverage():
    r, c, rows = fixture(200, threshold=(99, 100))
    for s in rows[:2]:
        s["calls"] = []
    assert score(r, c, rows)["status"] == "PASS"
    hold = score(r, c, rows[1:])
    assert (
        hold["expected_cases"],
        hold["minimum_valid"],
        hold["maximum_valid"],
        hold["inconclusive_cases"],
    ) == (200, 198, 199, 1)
    assert hold["status"] == "INCONCLUSIVE" and hold["threshold_possible"]
    for s in rows[2:4]:
        s["calls"] = []
    fail = score(r, c, rows[1:])
    assert (
        fail["status"] == "FAIL"
        and not fail["threshold_possible"]
        and fail["maximum_valid"] == 197
    )


@pytest.mark.parametrize(
    "problem",
    [
        "duplicate",
        "reused",
        "wrong_prompt",
        "wrong_model",
        "wrong_software",
        "wrong_catalogue",
        "different_run",
        "wrong_pin",
        "incomplete",
        "bad_envelope",
    ],
)
def test_incomplete_ambiguous_or_foreign_records_remain_in_denominator(problem):
    r, c, rows = fixture(2)
    first = rows[0]
    if problem == "duplicate":
        rows.append(dict(first))
    elif problem == "reused":
        rows[1]["response_id"] = first["response_id"]
    elif problem == "wrong_pin":
        first["registration_sha256"] = "0" * 64
    elif problem == "incomplete":
        first["complete"] = False
    elif problem == "bad_envelope":
        del first["calls"]
    else:
        key = {
            "wrong_prompt": "prompt_sha256",
            "wrong_model": "model_revision",
            "wrong_software": "software_version",
            "wrong_catalogue": "catalogue_sha256",
            "different_run": "run_id",
        }[problem]
        first[key] = "unrelated"
    out = score(r, c, rows)
    assert (
        out["status"] == "INCONCLUSIVE" and out["cases"][0]["status"] == "INCONCLUSIVE"
    )
    assert out["expected_cases"] == 2 and out["invalid_cases"] == 0


def test_mature_combinators_defs_and_closed_union_with_exact_decimals():
    params = {
        "$schema": t.DIALECT,
        "$defs": {"quantity": {"type": "number", "multipleOf": 0.1}},
        "type": "object",
        "properties": {
            "v": {"$ref": "#/$defs/quantity"},
            "a/b~": {"oneOf": [{"type": "integer"}, {"type": "boolean"}]},
        },
        "required": ["v", "a/b~"],
        "unevaluatedProperties": False,
    }
    r, c, rows = fixture(schema=params)
    rows[0]["calls"][0]["arguments_json"] = '{"v":0.3,"a/b~":2.0}'
    assert score(r, c, rows)["status"] == "PASS"
    rows[0]["calls"][0]["arguments_json"] = '{"v":0.30000000000000000001}'
    issues = score(r, c, rows)["cases"][0]["issues"]
    assert {x["instance_path"] for x in issues} == {"/v", "/a~1b~0"}


@pytest.mark.parametrize(
    "schema",
    [
        {"$schema": "http://json-schema.org/draft-07/schema#", "type": "object"},
        {"anyOf": [{"type": "object"}, {"$ref": "https://stale.invalid/tool.json"}]},
        {"$ref": "file:///tmp/tool.json"},
        {"$ref": "#/$defs/missing"},
        {"type": "object", "properties": {"value": {"nullable": True}}},
        {"type": 123},
        {"$ref": "#"},
    ],
)
def test_unavailable_dialect_reference_or_schema_is_inconclusive_without_io(
    monkeypatch, schema
):
    def network(*a, **k):
        pytest.fail("Schema validation attempted network I/O")

    monkeypatch.setattr(socket, "create_connection", network)
    monkeypatch.setattr(socket, "getaddrinfo", network)
    r, c, rows = fixture(schema=schema)
    report = score(r, c, rows)
    assert report["inconclusive_cases"] == 1 and report["invalid_cases"] == 0
    assert report["status"] == "INCONCLUSIVE"


def test_invalid_catalogue_or_release_pin_cannot_validate_case():
    r, c, rows = fixture()
    assert score(r, c + b" ", rows)["inconclusive_cases"] == 1
    assert score(r, None, rows)["status"] == "INCONCLUSIVE"
    assert score(r, c, rows, source_integrity=False)["valid_cases"] == 0
    with pytest.raises(ValueError):
        t.evaluate(r, c, rows, expected_registration_sha256="b" * 64)
    assert t.policy_digest(r) == t.policy_digest(r | {"run_id": "second-run"})


def test_different_tool_offer_can_reuse_prompt_but_not_the_same_test():
    r, c, rows = fixture(2)
    r["cases"][1]["prompt_sha256"] = r["cases"][0]["prompt_sha256"]
    rows[1]["prompt_sha256"] = r["cases"][0]["prompt_sha256"]
    with pytest.raises(ValueError, match="Duplicate input"):
        t.validate_registration(r)
    r["cases"][1]["allowed_tools"] = ["health"]
    assert score(r, c, rows)["cases"][1]["status"] == "INVALID"
    r["cases"][1]["allowed_tools"] = ["health", "stock.lookup"]
    assert score(r, c, rows)["issues"] == ["duplicate_effective_case"]


def test_unoffered_capability_and_bad_catalogue_references_do_not_shrink_denominator():
    r, c, rows = fixture(2)
    r["cases"][0]["allowed_tools"] = ["nonexistent"]
    out = score(r, c, rows)
    assert (
        out["expected_cases"] == 2
        and out["cases"][0]["reason"] == "case_catalogue_mismatch"
    )
    r["cases"][0]["allowed_tools"] = ["health", "health"]
    with pytest.raises(ValueError):
        t.validate_registration(r)


@pytest.mark.parametrize("source", ["synthetic", "reference"])
def test_no_release_claim_for_rehearsals_or_external_reference(source):
    r, c, rows = fixture(source=source)
    report = score(r, c, rows)
    assert report["status"] == "PASS" and report["release_status"] == "INCONCLUSIVE"


def test_wrong_type_description_and_duplicate_unidentified_observation():
    reg, catalogue, samples = fixture()
    samples[0]["calls"][0]["arguments_json"] = '{"sku":"x","count":"1"}'
    issue = score(reg, catalogue, samples)["cases"][0]["issues"][0]
    assert (issue["expected_type"], issue["observed_type"]) == ("integer", "string")
    result = score(reg, catalogue, samples + [dict(samples[0], case_id="unregistered")])
    assert result["cases"][0]["status"] == "INCONCLUSIVE"
    assert result["cases"][0]["reason"] == "missing_or_reused_response_id"
