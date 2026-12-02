"""Replay three published math tool-call responses without importing or executing any tool."""

import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

QUESTION_REV = "9d8416a96d1d69975493f1b6d60ff07d12a1726a"
RESPONSE_REV = "cadd76a8dc62984e7bf15ecaf358f070bae745cc"
MODEL = "Qwen_Qwen3-4B-Instruct-2507-FC"
QUESTIONS = f"https://raw.githubusercontent.com/ShishirPatil/gorilla/{QUESTION_REV}/berkeley-function-call-leaderboard/bfcl_eval/data/BFCL_v4_simple_python.json"
RESPONSES = f"https://raw.githubusercontent.com/HuanzhiMao/BFCL-Result/{RESPONSE_REV}/2025-12-16/result/{MODEL}/non_live/BFCL_v4_simple_python_result.json"
SOURCES = {
    "questions": (
        QUESTIONS,
        1699,
        283274,
        "dc175bd3f4c8aaddb8ffd06dcb7bf92aaa78b86c5858c4dc98e34d82353769ae",
    ),
    "responses": (
        RESPONSES,
        661,
        110044,
        "6ae23f80859597f199a2b799216bf84b943c6c6485fea6bbdff632d0d5bfe1f5",
    ),
}
IDS = ["simple_python_0", "simple_python_1", "simple_python_2"]
NAMES = ["calculate_triangle_area", "math.factorial", "math.hypot"]
DIALECT = "https://json-schema.org/draft/2020-12/schema"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(obj):
    return (
        json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    ).encode()


def read_prefix(name, input_dir):
    url, length, total, pin = SOURCES[name]
    if input_dir is None:
        request = Request(
            url + f"?simtrail-prefix={length}",
            headers={"Range": f"bytes=0-{length - 1}", "Accept-Encoding": "identity"},
        )
        with urlopen(request, timeout=25) as stream:
            if (
                stream.status != 206
                or stream.headers.get("Content-Range")
                != f"bytes 0-{length - 1}/{total}"
            ):
                raise ValueError(
                    "Publisher did not serve the selected math-only byte range."
                )
            raw = stream.read(length + 1)
    else:
        with (input_dir / (name + ".jsonl")).open("rb") as stream:
            raw = stream.read(length + 1)
    if len(raw) != length or digest(raw) != pin or not raw.endswith(b"\n"):
        raise ValueError(f"Frozen {name} prefix failed its length or SHA-256 check.")
    lines = raw.splitlines(keepends=True)
    if [json.loads(line)["id"] for line in lines] != IDS:
        raise ValueError(
            f"Frozen {name} must contain the three declared cases in order."
        )
    return raw, lines


def tool_from_question(question, expected_name):
    if (
        len(question["function"]) != 1
        or question["function"][0]["name"] != expected_name
    ):
        raise ValueError("Unexpected question-level tool definition.")
    schema = deepcopy(question["function"][0]["parameters"])
    if (
        set(schema) != {"type", "properties", "required"}
        or schema["type"] != "dict"
        or not all(
            set(p) == {"type", "description"} and p["type"] in ("integer", "string")
            for p in schema["properties"].values()
        )
    ):
        raise ValueError("Unmapped BFCL schema in the selected range.")
    # The other schema fields are already standard JSON Schema, including the optional field descriptions.
    schema["type"] = "object"
    return {"name": expected_name, "parameters": schema}


def unwrap(result):
    """Extract the exact raw argument substring from this archive's fixed response envelope."""
    text = result.strip()
    if not text.startswith("<tool_call>") or not text.endswith("</tool_call>"):
        raise ValueError("Unknown response envelope")
    text = text.removeprefix("<tool_call>").removesuffix("</tool_call>").strip()
    if not text.startswith("{"):
        raise ValueError("Missing call object")
    fields = {}
    decoder = json.JSONDecoder()
    i = 1

    def skip(i):
        while i < len(text) and text[i] in " \n\r\t":
            i += 1
        return i

    while True:
        key, i = decoder.raw_decode(text, skip(i))
        i = skip(i)
        if key not in ("name", "arguments") or key in fields or text[i : i + 1] != ":":
            raise ValueError("Ambiguous or unsupported call field")
        start = skip(i + 1)
        value, end = decoder.raw_decode(text, start)
        fields[key] = text[start:end] if key == "arguments" else value
        i = skip(end)
        if text[i : i + 1] == "}":
            if i + 1 != len(text):
                raise ValueError("Unexpected trailing data")
            break
        if text[i : i + 1] != ",":
            raise ValueError("Expected another field")
        i += 1
    if set(fields) != {"name", "arguments"} or not isinstance(fields["name"], str):
        raise ValueError("Call fields are incomplete")
    return {"name": fields["name"], "arguments_json": fields["arguments"]}


def run(root, name, tools, cases, source_rows, change=None):
    from simtrail import tool_contract

    folder = root / name
    folder.mkdir()
    cat = json_bytes(
        {"schema": "simtrail.tool-catalogue/1", "dialect": DIALECT, "tools": tools}
    )
    source = "reference" if change is None else "synthetic"
    bindings = {
        "source": source,
        "suite_id": "bfcl-three-math",
        "run_id": name,
        "model": "BFCL non-live Python simple archive",
        "model_revision": MODEL,
        "software_version": "BFCL v4 archived batch 2025-12-16",
        "catalogue_sha256": digest(cat),
    }
    reg = {
        "schema": "simtrail.tool-contract-registration/1",
        **bindings,
        "threshold": {"numerator": 1, "denominator": 1},
        "cases": cases,
    }
    samples = []
    for raw, c in zip(source_rows, cases, strict=True):
        calls = [unwrap(json.loads(raw)["result"])]
        if change and c["case_id"] == "simple_python_1":
            # Explicitly synthetic controls never enter the published model denominator.
            calls = [change]
        samples.append(
            {
                **bindings,
                "case_id": c["case_id"],
                "prompt_sha256": c["prompt_sha256"],
                "response_id": "source-row-" + digest(raw)
                if change is None
                else "control-row-" + digest(raw + name.encode() + json_bytes(calls)),
                "complete": True,
                "calls": calls,
            }
        )
    report = tool_contract.evaluate(
        reg, cat, samples, expected_registration_sha256=tool_contract.plan_digest(reg)
    )
    (folder / "catalogue.json").write_bytes(cat)
    for filename, doc in (
        ("registration.json", reg),
        ("samples.json", samples),
        ("report.json", report),
    ):
        (folder / filename).write_bytes(json_bytes(doc))
    return {
        k: report[k]
        for k in (
            "expected_cases",
            "valid_cases",
            "invalid_cases",
            "inconclusive_cases",
        )
    }


def build(root, input_dir):
    root.mkdir()
    q, qs = read_prefix("questions", input_dir)
    a, ans = read_prefix("responses", input_dir)
    for name, raw in (("questions", q), ("responses", a)):
        (root / (name + ".jsonl")).write_bytes(raw)
    tools = []
    cases = []
    for line, name in zip(qs, NAMES, strict=True):
        row = json.loads(line)
        tools.append(tool_from_question(row, name))
        cases.append(
            {
                "case_id": row["id"],
                "prompt_sha256": digest(line),
                "min_calls": 1,
                "max_calls": 1,
                "allowed_tools": [name],
            }
        )
    scenarios = {
        "published": None,
        "changed-value": {"name": "math.factorial", "arguments_json": '{"number": 6}'},
        "changed-type": {"name": "math.factorial", "arguments_json": '{"number": "5"}'},
        "other-cases-tool": {"name": "math.hypot", "arguments_json": '{"x":4,"y":5}'},
    }
    results = {k: run(root, k, tools, cases, ans, v) for k, v in scenarios.items()}
    for name, valid in (
        ("published", 3),
        ("changed-value", 3),
        ("changed-type", 2),
        ("other-cases-tool", 2),
    ):
        if results[name] != {
            "expected_cases": 3,
            "valid_cases": valid,
            "invalid_cases": 3 - valid,
            "inconclusive_cases": 0,
        }:
            raise ValueError(f"{name}: unexpected structural outcome {results[name]}")
    summary = {
        "model_as_labelled": MODEL,
        "cases": IDS,
        "source_prefixes": {
            name: {
                "url": s[0],
                "bytes": s[1],
                "published_file_bytes": s[2],
                "sha256": s[3],
            }
            for name, s in SOURCES.items()
        },
        "results": results,
    }
    (root / "summary.json").write_bytes(json_bytes(summary))
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="New output directory.")
    p.add_argument(
        "--input",
        type=Path,
        help="Offline directory containing the verified questions.jsonl and responses.jsonl prefixes.",
    )
    args = p.parse_args()
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        p.error("Choose a new output directory.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp) / "replay"
        results = build(folder, args.input)
        folder.rename(out)
    for case, row in results.items():
        print(
            f"{case}: {row['valid_cases']}/{row['expected_cases']} structurally valid"
        )


if __name__ == "__main__":
    main()
