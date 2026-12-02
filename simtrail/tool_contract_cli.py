"""Freeze and replay local model tool-call evidence, without invoking models or tools."""

import argparse
import hashlib
from fractions import Fraction
from pathlib import Path

from .inspection import _aware_time
from .intake import parse_input, read_input
from .local_receipt import link_file, save_index
from .reader_batch_evidence import _read
from .reader_cli import _json, _write_new


def _rate(token):
    try:
        value = Fraction(token[:-1]) / 100 if token.endswith("%") else Fraction(token)
        if not 0 <= value <= 1:
            raise ValueError
        return {"numerator": value.numerator, "denominator": value.denominator}
    except (ZeroDivisionError, ValueError) as exc:
        raise argparse.ArgumentTypeError(
            "Supply a rate such as 99/100 or 99%."
        ) from exc


def configure(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    signature = actions.add_parser(
        "signature",
        help="Test one argument object against a tool schema and a named Python signature without importing the handler.",
    )
    signature.add_argument("--catalogue", type=Path, required=True)
    signature.add_argument("--source-file", type=Path, required=True)
    signature.add_argument("--arguments", type=Path, required=True)
    signature.add_argument("--tool", required=True)
    signature.add_argument("--handler", required=True)
    signature.add_argument(
        "--mode", choices=("bound-method", "function"), required=True
    )
    signature.add_argument("--expect-catalogue-sha256", required=True)
    signature.add_argument("--expect-source-sha256", required=True)
    signature.add_argument("--out", type=Path)
    cat = actions.add_parser(
        "catalogue",
        help="Extract input schemas from a local MCP tool list or chat function definitions.",
    )
    cat.add_argument("input", type=Path)
    cat.add_argument("--format", choices=("mcp", "chat"), required=True)
    config = actions.add_parser(
        "configuration",
        help="Freeze request options and the expected response model from local files.",
    )
    config.add_argument(
        "options",
        type=Path,
        help="JSON request options including model and full tools list, without messages.",
    )
    config.add_argument("--revision", required=True)
    config.add_argument("--response-model", required=True)
    config.add_argument(
        "--prompt-format", choices=("messages", "text"), default="messages"
    )
    reg = actions.add_parser(
        "register",
        help="Freeze a release, catalogue, prompt files, cases and criterion.",
    )
    for k in (
        "suite-id",
        "run-id",
        "model",
        "model-revision",
        "software-version",
        "configuration-revision",
        "catalogue",
        "configuration",
    ):
        reg.add_argument("--" + k, required=True)
    reg.add_argument("--cases", type=Path, required=True)
    reg.add_argument(
        "--source",
        choices=("software-release", "synthetic", "reference"),
        required=True,
    )
    reg.add_argument("--threshold", type=_rate, required=True)
    reg.add_argument(
        "--release-artifact", help="Relative path to independent release evidence."
    )
    rec = actions.add_parser(
        "record",
        help="Index existing request/response pairs without changing their original bytes.",
    )
    source = rec.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--returns",
        type=Path,
        help="List of case_id, request_ref and nullable response_ref.",
    )
    source.add_argument(
        "--exchange-dir",
        help="Local recorder directory, relative to the evidence root.",
    )
    rec.add_argument(
        "--recorded-at", required=True, help="Actual run timestamp with timezone."
    )
    pre = actions.add_parser(
        "preflight",
        help="Check frozen prompts, catalogue, settings and release evidence before collecting model outputs.",
    )
    pre.add_argument("--out", type=Path)
    ev = actions.add_parser(
        "evaluate",
        help="Review the fixed denominator and each case from its recorded exchange.",
    )
    ev.add_argument("--index-out", type=Path)
    stage = actions.add_parser(
        "station-plan",
        help="Make a release-only review stage for the selected contract.",
    )
    stage.add_argument("--stage", default="release-tool-contract")
    receive = actions.add_parser(
        "receive", help="Prepare a station capture for a pinned software-release run."
    )
    receive.add_argument("--station-plan", type=Path, required=True)
    for sub in (stage, receive):
        sub.add_argument("--check", default="tools.structure")
    for sub in (receive, ev):
        sub.add_argument(
            "--capture",
            required=sub is receive,
            help="Relative path to the capture manifest.",
        )
    replay = actions.add_parser(
        "replay", help="Recompute a saved index from its local originals."
    )
    replay.add_argument("index_ref")
    replay.add_argument("--expect-index-sha256", required=True)
    replay.add_argument("--expect-registration-sha256")
    for sub in (ev, replay):
        sub.add_argument("--format", choices=("json", "html"), default="json")
        sub.add_argument("--language", choices=("zh", "en"), default="zh")
        sub.add_argument("--out", type=Path)
    for sub in (reg, rec, ev, replay, receive, stage, pre):
        sub.add_argument("--evidence-root", type=Path, required=True)
    for sub in (rec, ev, stage, receive, pre):
        sub.add_argument("--registration", type=Path, required=True)
        sub.add_argument("--expect-registration-sha256", required=True)
    for sub in (cat, config, reg, rec, stage, receive):
        sub.add_argument("--out", type=Path, required=True)


def _catalogue(doc, fmt):
    if fmt == "mcp" and isinstance(doc, dict):
        doc = doc.get("result", doc)
        if not isinstance(doc, dict) or doc.get("nextCursor"):
            raise ValueError("Supply a complete local tools/list export.")
        doc = doc.get("tools")
    if not isinstance(doc, list) or not doc:
        raise ValueError("Supply a nonempty list of tool definitions.")
    tools = []
    for item in doc:
        if not isinstance(item, dict) or not item:
            raise ValueError("Invalid tool definition.")
        if fmt == "chat":
            if item.get("type") != "function" or not isinstance(
                item.get("function"), dict
            ):
                raise ValueError(
                    "Only function tool definitions can be imported in this format."
                )
            item = item["function"]
            key = "parameters"
        else:
            key = "inputSchema"
        if (
            not isinstance(item.get("name"), str)
            or not item["name"].strip()
            or not isinstance(item.get(key), dict)
        ):
            raise ValueError("Each tool needs a name and an explicit input schema.")
        tools.append({"name": item["name"], "parameters": item[key]})
    if len({t["name"] for t in tools}) != len(tools):
        raise ValueError("Duplicate tool name.")
    return {
        "schema": "simtrail.tool-catalogue/1",
        "dialect": "https://json-schema.org/draft/2020-12/schema",
        "tools": tools,
    }


def _register(args, root):
    from . import tool_contract_evidence as evidence

    cases = read_input(args.cases)
    if not isinstance(cases, list) or not cases:
        raise ValueError("Supply a nonempty case list.")
    frozen = []
    prompts = {}
    for row in cases:
        if not isinstance(row, dict) or not {
            "case_id",
            "prompt_ref",
            "min_calls",
            "max_calls",
        } <= row.keys() <= {
            "case_id",
            "prompt_ref",
            "min_calls",
            "max_calls",
            "allowed_tools",
        }:
            raise ValueError("Each case needs case_id, prompt_ref and call bounds.")
        cid = row["case_id"]
        if not isinstance(cid, str) or cid in prompts:
            raise ValueError("Invalid or duplicate case ID.")
        prompts[cid] = link_file(root, row["prompt_ref"])
        frozen.append(
            {k: v for k, v in row.items() if k != "prompt_ref"}
            | {"prompt_sha256": prompts[cid]["sha256"]}
        )
    cat = link_file(root, args.catalogue)
    reg = {
        "schema": "simtrail.tool-contract-registration/1",
        "suite_id": args.suite_id,
        "run_id": args.run_id,
        "source": args.source,
        "model": args.model,
        "model_revision": args.model_revision,
        "software_version": args.software_version,
        "configuration_revision": args.configuration_revision,
        "threshold": args.threshold,
        "catalogue": cat,
        "catalogue_sha256": cat["sha256"],
        "configuration": link_file(root, args.configuration),
        "prompts": prompts,
        "cases": frozen,
        "release_artifact": link_file(root, args.release_artifact)
        if args.release_artifact
        else None,
    }
    policy = evidence.station_policy_digest(reg)
    ident = evidence.release_identity_sha256(reg)
    encoded = _json(reg)
    _write_new(args.out, encoded)
    print(
        _json(
            {
                "registration_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
                "station_policy_sha256": policy,
                "release_identity_sha256": ident,
                "expected_cases": len(frozen),
            }
        )
    )


def _record(args, root, reg, pin):
    if not _aware_time(args.recorded_at):
        raise ValueError("Supply a timezone-aware acquisition time.")
    cases = {c["case_id"] for c in reg["cases"]}
    if args.exchange_dir:
        from .tool_exchange import returned

        rows = returned(
            args.exchange_dir, evidence_root=root, registration=reg, pin=pin
        )
    else:
        rows = read_input(args.returns)
    if not isinstance(rows, list) or len(rows) > len(cases):
        raise ValueError("Returned exchanges must be a JSON array.")
    attempts = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {
            "case_id",
            "request_ref",
            "response_ref",
        }:
            raise ValueError("Invalid returned exchange.")
        cid = row["case_id"]
        if not isinstance(cid, str) or cid not in cases or cid in seen:
            raise ValueError("Unknown or repeated case ID in returned exchanges.")
        seen.add(cid)
        attempts.append(
            {
                "case_id": cid,
                "request": link_file(root, row["request_ref"]),
                "response": link_file(root, row["response_ref"])
                if row["response_ref"] is not None
                else None,
            }
        )
    capture = {
        "schema": "simtrail.tool-contract-capture/1",
        "registration_sha256": pin,
        **{
            k: reg[k]
            for k in (
                "suite_id",
                "run_id",
                "source",
                "model",
                "model_revision",
                "software_version",
                "configuration_revision",
                "catalogue_sha256",
            )
        },
        "configuration_sha256": reg["configuration"]["sha256"],
        "recorded_at": args.recorded_at,
        "attempts": attempts,
    }
    _write_new(args.out, _json(capture))


def _report(args, report):
    from .tool_contract_report import render

    _write_new(
        args.out,
        render(report, language=args.language)
        if args.format == "html"
        else _json(report),
    )


def execute(args):
    from . import tool_contract_evidence as evidence

    if args.out and (args.out.exists() or args.out.is_symlink()):
        raise ValueError("Choose a new output file.")
    if args.action == "signature":
        from .tool_signature import check

        def read(path, limit):
            with path.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError(
                    "Selected witness input exceeds the inspection size limit."
                )
            return raw

        r = check(
            read(args.catalogue, 2_000_000),
            read(args.source_file, 2_000_000),
            read(args.arguments, 256 * 1024),
            expected_catalogue_sha256=args.expect_catalogue_sha256,
            expected_source_sha256=args.expect_source_sha256,
            tool_name=args.tool,
            qualname=args.handler,
            mode=args.mode,
        )
        _write_new(args.out, _json(r))
        return {"NO_MISMATCH_FOR_WITNESS": 0, "MISMATCH": 1, "INCONCLUSIVE": 3}[
            r["status"]
        ]
    if args.action == "catalogue":
        _write_new(args.out, _json(_catalogue(read_input(args.input), args.format)))
        return 0
    if args.action == "configuration":
        opts = read_input(args.options)
        if (
            not isinstance(opts, dict)
            or not isinstance(opts.get("model"), str)
            or "messages" in opts
            or not isinstance(opts.get("tools"), list)
        ):
            raise ValueError(
                "Supply model, full tools and request options without messages."
            )
        _write_new(
            args.out,
            _json(
                {
                    "schema": "simtrail.tool-contract-config/1",
                    "configuration_revision": args.revision,
                    "prompt_format": args.prompt_format,
                    "response_model": args.response_model,
                    "request_options": opts,
                }
            ),
        )
        return 0
    root = args.evidence_root.resolve(strict=True)
    if args.action == "register":
        _register(args, root)
        return 0
    if args.action == "replay":
        _report(
            args,
            evidence.replay_tool_contract(
                args.index_ref,
                expected_index_sha256=args.expect_index_sha256,
                expected_registration_sha256=args.expect_registration_sha256,
                evidence_root=root,
            ),
        )
        return 0
    reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
    reg_link, raw = _read(root, reg_ref, args.expect_registration_sha256)
    reg = parse_input(raw)
    policy = evidence.station_policy_digest(reg)
    identity = evidence.release_identity_sha256(reg)
    if args.action == "preflight":
        reviewed = evidence.preflight(
            reg_ref, expected_registration_sha256=reg_link["sha256"], evidence_root=root
        )
        _write_new(args.out, _json(reviewed))
        return 0 if reviewed["ready_to_collect"] else 3
    if args.action == "record":
        _record(args, root, reg, reg_link["sha256"])
        return 0
    from . import quality

    q_identity = {
        "profile": reg["model"],
        "hardware_revision": "not-applicable:software-release",
        "fixture_id": "tool-contract",
        "fixture_revision": "tool-contract/1.0",
    }
    if args.action == "station-plan":
        if reg["source"] != "software-release":
            raise ValueError(
                "A release station requires a software-release registration."
            )
        rule = {
            "id": args.check,
            "source": reg["source"],
            "kind": "tool_contract",
            "label": "Release tool-call structure",
            "basis": "Frozen release, full case denominator, input contracts and threshold.",
            "tool_contract_policy_sha256": policy,
        }
        _write_new(
            args.out,
            _json(
                quality.validate_plan(
                    {
                        "schema": quality.PLAN_SCHEMA,
                        **q_identity,
                        "stage": args.stage,
                        "checks": [rule],
                    }
                )
            ),
        )
        return 0
    index, report = evidence.build_tool_contract(
        reg_ref,
        args.capture,
        expected_registration_sha256=reg_link["sha256"],
        evidence_root=root,
        run_id=reg["run_id"],
    )
    if args.action == "evaluate":
        if args.index_out:
            args.index_out.resolve().relative_to(root)
            if args.out and args.index_out.resolve() == args.out.resolve():
                raise ValueError("Choose separate index and report outputs.")
            _write_new(args.index_out, _json(index))
        _report(args, report)
        return 0
    stage = read_input(args.station_plan)
    cap = quality.template(stage)
    rule = next((r for r in stage["checks"] if r["id"] == args.check), {})
    if (
        reg["source"] != "software-release"
        or rule.get("kind") != "tool_contract"
        or rule.get("source") != reg["source"]
        or rule.get("tool_contract_policy_sha256") != policy
        or any(stage[k] != v for k, v in q_identity.items())
    ):
        raise ValueError("The station check does not match this release registration.")
    if not _aware_time(report.get("recorded_at")):
        raise ValueError("Archive a timestamped set of returned exchanges.")
    link = save_index(root, index, prefix="tool-contract")
    cap.update(
        unit_id=identity,
        run_id=reg["run_id"],
        firmware=reg["software_version"],
        recorded_at=report["recorded_at"],
    )
    cap["observations"][args.check] = {
        "source": reg["source"],
        "run_id": reg["run_id"],
        "evidence": link,
    }
    _write_new(args.out, _json(cap))
    print(_json({"index": link, "status": report["release_status"]}))
    return 0
