import hashlib
import json
from pathlib import Path
from runpy import run_path

import pytest

from simtrail.cli import main
from simtrail.tool_exchange import begin_request, finish_response, open_log


def test_frozen_question_log_to_review_and_replay(tmp_path, capsys):
    sample = Path(__file__).resolve().parents[1] / "examples/tool-contract/generate.py"
    run_path(str(sample))["build"](tmp_path)
    load = lambda p: json.loads(p.read_bytes())
    original = load(tmp_path / "registration.json")
    config = load(tmp_path / "configuration.json")
    options = tmp_path / "options.json"
    options.write_text(json.dumps(config["request_options"]))
    tool_list = tmp_path / "tools.json"
    tool_list.write_text(json.dumps(config["request_options"]["tools"]))
    translated = tmp_path / "from-definitions.json"
    assert (
        main(
            [
                "tool-contract",
                "catalogue",
                str(tool_list),
                "--format",
                "chat",
                "--out",
                str(translated),
            ]
        )
        == 0
    )
    assert load(translated) == load(tmp_path / "catalogue.json")
    cfg = tmp_path / "frozen-options.json"
    assert (
        main(
            [
                "tool-contract",
                "configuration",
                str(options),
                "--revision",
                original["configuration_revision"],
                "--response-model",
                config["response_model"],
                "--prompt-format",
                config["prompt_format"],
                "--out",
                str(cfg),
            ]
        )
        == 0
    )
    assert load(cfg) == config
    qs = []
    for c in original["cases"]:
        qs.append(
            {k: v for k, v in c.items() if k != "prompt_sha256"}
            | {"prompt_ref": original["prompts"][c["case_id"]]["ref"]}
        )
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(qs))
    root = ["--evidence-root", str(tmp_path)]
    reg = tmp_path / "round-2.json"
    args = [
        "tool-contract",
        "register",
        *root,
        "--source",
        "synthetic",
        "--suite-id",
        original["suite_id"],
        "--run-id",
        "round-2",
        "--model",
        original["model"],
        "--model-revision",
        original["model_revision"],
        "--software-version",
        original["software_version"],
        "--configuration-revision",
        original["configuration_revision"],
        "--catalogue",
        translated.name,
        "--configuration",
        cfg.name,
        "--cases",
        str(cases),
        "--threshold",
        "50%",
        "--out",
        str(reg),
    ]
    assert main(args) == 0
    pin = json.loads(capsys.readouterr().out)["registration_sha256"]
    sel = ["--registration", str(reg), "--expect-registration-sha256", pin]
    assert main(["tool-contract", "preflight", *sel, *root]) == 0
    assert json.loads(capsys.readouterr().out)["ready_to_collect"]
    log = open_log(tmp_path / "log", reg, expected_registration_sha256=pin)
    attempts = load(tmp_path / "capture.json")["attempts"]
    for row in attempts:
        cid = row["case_id"]
        raw = (tmp_path / row["request"]["ref"]).read_bytes()
        req = begin_request(log, cid, raw, expected_registration_sha256=pin)
        if row["response"]:
            answer = (tmp_path / row["response"]["ref"]).read_bytes()
            finish_response(
                log,
                cid,
                answer,
                expected_registration_sha256=pin,
                expected_request_sha256=req,
            )
            with pytest.raises(FileExistsError):
                finish_response(
                    log,
                    cid,
                    answer,
                    expected_registration_sha256=pin,
                    expected_request_sha256=req,
                )
    before = (log / "00001/request.json").read_bytes()
    with pytest.raises(FileExistsError):
        begin_request(
            log, attempts[0]["case_id"], before, expected_registration_sha256=pin
        )
    assert (log / "00001/request.json").read_bytes() == before
    cap = tmp_path / "returns.json"
    assert (
        main(
            [
                "tool-contract",
                "record",
                *root,
                *sel,
                "--exchange-dir",
                "log",
                "--recorded-at",
                "2026-01-02T10:00:00Z",
                "--out",
                str(cap),
            ]
        )
        == 0
    )
    index = tmp_path / "saved-index.json"
    assert (
        main(
            [
                "tool-contract",
                "evaluate",
                *root,
                *sel,
                "--capture",
                cap.name,
                "--index-out",
                str(index),
            ]
        )
        == 0
    )
    r = json.loads(capsys.readouterr().out)
    assert (
        r["expected_cases"],
        r["valid_cases"],
        r["invalid_cases"],
        r["inconclusive_cases"],
    ) == (6, 2, 3, 1)
    assert (
        main(
            [
                "tool-contract",
                "replay",
                index.name,
                *root,
                "--expect-index-sha256",
                hashlib.sha256(index.read_bytes()).hexdigest(),
                "--expect-registration-sha256",
                pin,
                "--format",
                "html",
                "--out",
                str(tmp_path / "checked.html"),
            ]
        )
        == 0
    )
    assert r["release_status"] == "INCONCLUSIVE"
    (log / "extra").mkdir()
    assert (
        main(
            [
                "tool-contract",
                "record",
                *root,
                *sel,
                "--exchange-dir",
                "log",
                "--recorded-at",
                "2026-01-02T10:00:00Z",
                "--out",
                str(tmp_path / "bad"),
            ]
        )
        == 2
    )


def test_reject_incomplete_discovery_and_keep_local_names(tmp_path):
    p = tmp_path / "mcp.json"
    out = tmp_path / "catalogue"
    tools = [
        {
            "name": "math.find_item",
            "inputSchema": {"type": "object", "additionalProperties": False},
        }
    ]
    cmd = ["tool-contract", "catalogue", str(p), "--format", "mcp", "--out", str(out)]
    p.write_text(json.dumps({"result": {"tools": tools, "nextCursor": "more"}}))
    assert main(cmd) == 2 and not out.exists()
    p.write_text(json.dumps({"result": {"tools": tools}}))
    assert (
        main(cmd) == 0
        and json.loads(out.read_bytes())["tools"][0]["name"] == "math.find_item"
    )
