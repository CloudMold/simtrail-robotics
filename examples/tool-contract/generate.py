"""Replay a fictional six-question tool-call suite from files, without executing calls."""

import argparse
import hashlib
import json
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from simtrail import tool_contract_evidence
from simtrail.tool_contract_report import render

IDENTITY = {
    "source": "synthetic",
    "suite_id": "fictional-card-desk",
    "run_id": "paper-run-01",
    "model": "synthetic-card-reader",
    "model_revision": "fixture-r1",
    "software_version": "example-1",
}
TOOLS = [
    {
        "name": "lookup_card",
        "parameters": {
            "type": "object",
            "properties": {
                "sku": {"type": "string", "enum": ["fern", "slate", "amber"]}
            },
            "required": ["sku"],
            "additionalProperties": False,
        },
    },
    {
        "name": "total_length",
        "parameters": {
            "type": "object",
            "properties": {
                "quantity": {"type": "integer", "minimum": 1, "maximum": 10},
                "unit_mm": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["quantity", "unit_mm"],
            "additionalProperties": False,
        },
    },
]
# Calls below are inert (tool name, argument string) records; they have no implementations.
CASES = [
    (
        "two-lookups",
        "Look up the fern and amber cards separately.",
        2,
        2,
        ["lookup_card"],
        [("lookup_card", '{"sku":"fern"}'), ("lookup_card", '{"sku":"amber"}')],
    ),
    (
        "wrong-type",
        "Calculate two lengths separately: four 5 mm blocks and two 3 mm blocks.",
        2,
        2,
        ["total_length"],
        [
            ("total_length", '{"quantity":"4","unit_mm":5}'),
            ("total_length", '{"quantity":2,"unit_mm":3}'),
        ],
    ),
    (
        "missing-field",
        "Look up the amber card.",
        1,
        1,
        ["lookup_card"],
        [("lookup_card", "{}")],
    ),
    (
        "unknown-tool",
        "Look up the slate card.",
        1,
        1,
        ["lookup_card"],
        [("look_up_card", '{"sku":"slate"}')],
    ),
    (
        "no-response",
        "Find the total length of two blocks measuring 7 mm each.",
        1,
        1,
        ["total_length"],
        None,
    ),
    (
        "semantic-miss",
        "Look up the fern card.",
        1,
        1,
        ["lookup_card"],
        [("lookup_card", '{"sku":"slate"}')],
    ),
]


def save(root, ref, data):
    p = root / ref
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return {"ref": ref, "sha256": hashlib.sha256(data).hexdigest()}


def document(root, ref, obj):
    return save(
        root,
        ref,
        (
            json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode(),
    )


def build(root):
    catalogue = document(
        root,
        "catalogue.json",
        {
            "schema": "simtrail.tool-catalogue/1",
            "dialect": "https://json-schema.org/draft/2020-12/schema",
            "tools": TOOLS,
        },
    )
    options = {
        "model": IDENTITY["model"],
        "tools": [{"type": "function", "function": tool} for tool in TOOLS],
    }
    config_revision = "paper-options-1"
    config = document(
        root,
        "configuration.json",
        {
            "schema": "simtrail.tool-contract-config/1",
            "configuration_revision": config_revision,
            "prompt_format": "text",
            "response_model": IDENTITY["model"],
            "request_options": options,
        },
    )
    cases = []
    prompts = {}
    attempts = []
    for cid, prompt, minimum, maximum, allow, _ in CASES:
        pinned = save(root, f"prompts/{cid}.txt", prompt.encode("utf-8"))
        prompts[cid] = pinned
        cases.append(
            {
                "case_id": cid,
                "prompt_sha256": pinned["sha256"],
                "min_calls": minimum,
                "max_calls": maximum,
                "allowed_tools": allow,
            }
        )
    reg = {
        "schema": "simtrail.tool-contract-registration/1",
        **IDENTITY,
        "configuration_revision": config_revision,
        "catalogue_sha256": catalogue["sha256"],
        "catalogue": catalogue,
        "configuration": config,
        "prompts": prompts,
        "release_artifact": None,
        "threshold": {"numerator": 1, "denominator": 2},
        "cases": cases,
    }
    registration = document(root, "registration.json", reg)
    for cid, prompt, _, _, allowed, calls in CASES:
        offered = [
            tool for tool in options["tools"] if tool["function"]["name"] in allowed
        ]
        request = document(
            root,
            f"records/{cid}/request.json",
            {
                **options,
                "tools": offered,
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        response = None
        if calls is not None:
            message = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": f"call-{cid}-{i}",
                        "type": "function",
                        "function": {"name": name, "arguments": args},
                    }
                    for i, (name, args) in enumerate(calls, 1)
                ],
            }
            response = document(
                root,
                f"records/{cid}/response.json",
                {
                    "object": "chat.completion",
                    "id": "chatcmpl-example-" + cid,
                    "model": IDENTITY["model"],
                    "choices": [
                        {"index": 0, "finish_reason": "tool_calls", "message": message}
                    ],
                },
            )
        attempts.append({"case_id": cid, "request": request, "response": response})
    capture = document(
        root,
        "capture.json",
        {
            "schema": "simtrail.tool-contract-capture/1",
            "registration_sha256": registration["sha256"],
            **IDENTITY,
            "configuration_revision": config_revision,
            "catalogue_sha256": catalogue["sha256"],
            "configuration_sha256": config["sha256"],
            "recorded_at": "2026-02-11T09:00:00Z",
            "attempts": attempts,
        },
    )
    index, report = tool_contract_evidence.build_tool_contract(
        registration["ref"],
        capture["ref"],
        expected_registration_sha256=registration["sha256"],
        evidence_root=root,
        run_id=IDENTITY["run_id"],
    )
    frozen = document(root, "index.json", index)
    replay = tool_contract_evidence.replay_tool_contract(
        frozen["ref"],
        expected_index_sha256=frozen["sha256"],
        expected_registration_sha256=registration["sha256"],
        evidence_root=root,
    )
    if replay != report:
        raise ValueError(
            "Indexed originals failed to reproduce the structural assessment."
        )
    document(root, "report.json", report)
    for language in ("zh", "en"):
        (root / f"report.{language}.html").write_text(
            render(report, language=language), encoding="utf-8"
        )
    summary = {
        k: report[k]
        for k in (
            "source",
            "expected_cases",
            "valid_cases",
            "invalid_cases",
            "inconclusive_cases",
            "minimum_valid",
            "maximum_valid",
            "threshold",
            "status",
            "release_status",
        )
    }
    document(root, "summary.json", summary)
    (root / "example.html").write_text(comparison(root, report), encoding="utf-8")
    return summary


def comparison(root, report):
    states = {
        "VALID": "结构合格 / Valid",
        "INVALID": "结构不合格 / Invalid",
        "INCONCLUSIVE": "待证 / Inconclusive",
    }
    names = {
        "two-lookups": "一次回答两次查询",
        "wrong-type": "把数量写成字符串",
        "missing-field": "遗漏货号",
        "unknown-tool": "未登记工具",
        "no-response": "缺少响应原件",
        "semantic-miss": "结构合格，查错对象",
    }
    rows = []
    for c in report["cases"]:
        cid = c["case_id"]
        defects = []
        for issue in c["issues"]:
            field = issue.get("instance_path") or ""
            if (
                issue.get("keyword") == "type"
                and issue.get("expected_type")
                and issue.get("observed_type")
            ):
                defects.append(
                    f"{field} · 要求 {issue['expected_type']}，实录 {issue['observed_type']}"
                )
            elif issue.get("keyword") == "required":
                defects.append(f"{field} · 缺少必填字段 / Required field missing")
            elif issue["code"] == "unregistered_tool":
                defects.append(f"{issue['tool']} · 不在目录 / Not registered")
            else:
                defects.append(f"{field} · {issue['code']}")
        if not defects:
            defects = [
                "已存请求，缺响应 / Missing response"
                if c.get("capture_reason") == "missing_response"
                else "调用均满足登记格式 / Calls conform"
            ]
        count = "未观测" if c.get("call_count") is None else str(c["call_count"])

        rows.append(
            f"<tr><th>{escape(names[cid])}<br><code>{escape(cid)}</code></th><td>{escape(count)}</td><td>{states[c['status']]}</td><td>{escape(' · '.join(defects))}</td></tr>"
        )
    prompt = (root / "prompts/semantic-miss.txt").read_text()
    response = json.loads((root / "records/semantic-miss/response.json").read_bytes())
    actual = response["choices"][0]["message"]["tool_calls"][0]["function"]
    return Template(
        Path(__file__).with_name("example-template.html").read_text("utf-8")
    ).substitute(
        total=report["expected_cases"],
        call_count=sum(
            row["call_count"]
            for row in report["cases"]
            if isinstance(row["call_count"], int)
        ),
        valid=report["valid_cases"],
        invalid=report["invalid_cases"],
        pending=report["inconclusive_cases"],
        rows="".join(rows),
        prompt=escape(prompt),
        answer=escape(actual["name"] + "(" + actual["arguments"] + ")"),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty output directory.")
    dest = parser.parse_args().directory.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=dest.parent) as temp:
        root = Path(temp) / "example"
        root.mkdir()
        result = build(root)
        root.replace(dest)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
