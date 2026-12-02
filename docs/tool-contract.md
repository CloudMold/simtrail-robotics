# Did the model call a tool that actually exists?

This offline check scores the structure of saved assistant tool calls against the catalogue and settings for the run. One question counts once. A question with two calls passes only if both satisfy its contract. A valid tool call can still refer to the wrong object, and a real robot can fail to carry out a correct request. Evaluate task success and physical behavior separately.

[Try a fictional six-question run](../examples/tool-contract/README.md) or [replay three published BFCL model answers](../examples/bfcl-tool-contract/README.md). The latter includes a controlled change from integer 5 to integer 6: the value is wrong for the original question, but both are valid integers. All replay commands operate on local files.

## Freeze the inputs before collecting answers

Work in one local evidence folder. Keep the actual release artifact, request configuration, prompt files and original response bodies. Save a complete MCP tools/list export or the function tools array used by a chat runner. If discovery is paginated, gather the complete list first. The catalogue command preserves the input parameter schemas and tool names. The separate request configuration preserves details such as descriptions and selected request options.

```sh
simtrail tool-contract catalogue exported-tools.json --format mcp --out catalogue.json
simtrail tool-contract configuration request-options.json --revision settings-r1 \
  --response-model returned-model-id --prompt-format messages --out config.json
```

The catalogue uses JSON Schema Draft 2020-12. Supply schemas whose validation semantics match that dialect. Objects enforce the declared `required` fields. Extra properties are allowed by default unless the schema restricts them. Unsupported schema features or unresolved external references do not establish validity. [JSON Schema object rules](https://json-schema.org/understanding-json-schema/reference/object)

The request options file is the full options object, including the exact request `model` and the full `tools` list, **without** `messages`. Save the ordered messages array for each question, including applicable system instructions. Alternatively use `--prompt-format text` for a single user message containing the exact UTF-8 prompt. Record the provider's expected returned model string separately when it differs from the request alias. Keep credentials and transport headers outside the evidence directory.

Declare a list of cases in `cases.json`. File references are relative to the evidence root. An omitted `allowed_tools` uses the registered catalogue. When the runner exposes a different subset on each question, freeze it for each case so another case's tool cannot be borrowed.

```json
[
  {"case_id":"inventory-1","prompt_ref":"prompts/inventory-1.json","min_calls":1,"max_calls":1,"allowed_tools":["find_card"]},
  {"case_id":"explain-1","prompt_ref":"prompts/explain-1.json","min_calls":0,"max_calls":0,"allowed_tools":[]}
]
```

```sh
simtrail tool-contract register --source software-release --suite-id incoming-qa \
  --run-id run-01 --model product-a --model-revision checkpoint-07 --software-version release-01 \
  --configuration-revision settings-r1 --catalogue catalogue.json --configuration config.json \
  --cases cases.json --threshold 99/100 --release-artifact software/build-manifest.json \
  --evidence-root . --out registration.json
```

Here `--model` identifies the target product, while `--model-revision` identifies the inference model revision. Retain the printed registration digest with the approved release record. The cases above illustrate file format; choose the actual required case count before running an acceptance suite. A software-release assessment needs an independent release artifact. Reference answers and synthetic exercises can be reviewed but cannot qualify a deployed release.

Before running the suite, use `simtrail tool-contract preflight --registration registration.json --expect-registration-sha256 "$REG_SHA" --evidence-root .`. It checks the local definition set and prompts; a ready-to-collect result is separate from the availability of the release artifact. This command generates no answers or score.

## Index existing exchanges

For each case preserve the exact request JSON body and its associated provider reply. Full saved single-choice, non-streaming Chat Completions with function calls are supported. A missing response, interrupted completion, provider error or evidence mismatch stays distinguishable from a complete answer containing an invalid call. A transcript spanning multiple model completions requires its own evaluation scope.

Record an export using paths in a small manifest:

```json
[
  {"case_id":"inventory-1","request_ref":"raw/inventory-request.json","response_ref":"raw/inventory-response.json"},
  {"case_id":"explain-1","request_ref":"raw/explain-request.json","response_ref":null}
]
```

```sh
simtrail tool-contract record --registration registration.json --expect-registration-sha256 "$REG_SHA" \
  --returns returned-files.json --recorded-at "$ACTUAL_RUN_TIMESTAMP" --evidence-root . --out captured.json
simtrail tool-contract evaluate --registration registration.json --expect-registration-sha256 "$REG_SHA" \
  --capture captured.json --evidence-root . --index-out index.json --format html --out review.html
```

An existing evaluation harness can also attach the **already serialized** request and response as they pass through it:

```python
from simtrail.tool_exchange import begin_request, finish_response, open_log

log = open_log("exchanges", "registration.json", expected_registration_sha256=registration_sha)
request_sha = begin_request(log, case_id, request_bytes, expected_registration_sha256=registration_sha)
# The existing harness supplies its own response_bytes.
finish_response(log, case_id, response_bytes, expected_request_sha256=request_sha,
                expected_registration_sha256=registration_sha)
```

Use `--exchange-dir exchanges` in place of `--returns returned-files.json`. These helpers write local files only. Duplicate requests or responses cannot replace the original attempt. A question that was never sent and a request awaiting a response remain in the registered denominator. A local index binds supplied files together; authorship and the deployment that generated them require independent release records.

## Interpret or archive the result

For a 200-question suite with a 99% inclusive target, a complete set requires at least 198 structurally valid answers. Store the valid, invalid and unresolved counts. The lower and upper possible scores retain the full denominator, including questions without a trustworthy final answer. The HTML report identifies failing calls and the offending field. When a known failure already places the upper possible score below target, collecting the remaining answers cannot recover the target.

```sh
simtrail tool-contract station-plan --registration registration.json --expect-registration-sha256 "$REG_SHA" \
  --evidence-root . --out release-station.json
simtrail tool-contract receive --registration registration.json --expect-registration-sha256 "$REG_SHA" \
  --capture captured.json --station-plan release-station.json --evidence-root . --out release-capture.json
simtrail intake run release-capture.json --plan release-station.json --evidence-root . --db ../release-records.sqlite3
```

The release station uses the release identity digest, not a robot serial number. When carrying a version-level result into a unit dossier, freeze the release policy and independently check the installed version against the release identity. Matching a marketing model name or firmware string alone is insufficient. [Installed-release evidence and binding format](software-release-binding.md) · [Whole-unit review](assembly-dossier.md)

## Check the suite before collecting completions

```sh
simtrail tool-contract preflight --registration registration.json \
  --expect-registration-sha256 "$REG_SHA" --evidence-root . --out preflight.json
```

Preflight opens the frozen prompts and configuration, compiles the schemas for the actual tools allowed in each case, and checks the independent release artifact. `ready_to_collect` means the questions can be evaluated once answers exist. `release_evidence_ready` indicates that a separate original for a software release matches its digest. Neither field is a score.

For each case, its request exposes the registered `allowed_tools` in the original catalogue-request order. Case limits must enforce the frozen request's selection policy. Set `max_calls: 0` for `tool_choice: "none"`. Set `min_calls` to at least one for `"required"`. For an explicitly named function, require at least one call and permit only that function in the case. With `parallel_tool_calls: false`, set the case maximum to one. Wider or contradictory limits leave that case inconclusive. A completed response exceeding a valid one-call limit is structurally invalid. Opaque provider extensions, streamed chunks and multiple completion choices require a separately supported contract.

One case covers one assistant completion. Earlier messages can be frozen as input context. The evaluator inspects the emitted function names and argument values as data. It does not dispatch the functions or establish the correctness of later tool results, follow-up model turns or the user's final outcome.


## Is the advertised Python interface compatible with that call?

Use a concrete, local argument object, the frozen catalogue and the actual source file. For a plainly defined, undecorated Python handler, SimTrail can compare JSON Schema validation with static keyword binding without importing the module or running the function. This catches cases such as a tool that advertises an open object but whose method has no keyword parameters.

```sh
simtrail tool-contract signature --catalogue catalogue.json --expect-catalogue-sha256 "$CATALOGUE_SHA" \
  --source-file handlers.py --expect-source-sha256 "$HANDLER_SOURCE_SHA" \
  --tool read_status --handler Reader.read_status --mode bound-method \
  --arguments one-call.json --out interface-review.json
```

This checks one witness for the explicitly selected callable. Successful binding says nothing about its return value, runtime initialization, authorization or the effect of invoking it. Check how the actual dispatcher forwards arguments and retain that mapping with the evidence. An incompatible witness exits 1, an inconclusive check exits 3, and invalid input exits 2.
