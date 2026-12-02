# Use your own local acceptance plan

A plan describes **one product profile, hardware revision, fixture revision, stage and evidence source**. Keep the actual plan, station traces and serial-specific measurements on your own machine. The example below uses fictional values and has no manufacturing approval.

## Start with a requirement and an independent observation

For example, suppose a team wants to check the time between an input event and a visible response on a test fixture. The plan below expects at least three observations. Its tolerance applies to the longest observed delay.

```json
{
  "schema": "simtrail.quality-plan/1",
  "profile": "example-indicator",
  "hardware_revision": "A",
  "fixture_id": "bench",
  "fixture_revision": "2",
  "stage": "response-study",
  "checks": [
    {
      "id": "indicator.latency",
      "label": "Visible response delay",
      "kind": "numeric",
      "source": "synthetic",
      "basis": "Fictional example criterion v1",
      "unit": "ms",
      "stat": "max",
      "min_samples": 3,
      "upper": {"value": 20, "inclusive": true},
      "evidence_pointer": "/response_ms"
    }
  ]
}
```

Save the file as `plan.json`. A separate acquisition must identify its unit, run, firmware and time with a timezone. The template copies the five plan identity fields, source, all required observation keys and the SHA-256 of the canonical plan. Thresholds, check scope and revision all contribute to that digest. If a check is currently required but lacks an approved limit, retain it as `unresolved`. It remains inconclusive until the acceptance basis is defined and the plan is revised.

```sh
simtrail intake template --plan plan.json > capture.json
```

Assume a station produced `evidence/reading.json` containing `{"response_ms":[9,15,22]}`. An observation for the numeric check would contain the following fields. Populate the digest with the actual SHA-256 of the file bytes.

```json
{
  "source": "synthetic",
  "run_id": "run-001",
  "unit": "ms",
  "values": [9,15,22],
  "evidence": {"ref": "reading.json", "sha256": "REPLACE_WITH_FILE_SHA256"}
}
```

The same run ID must appear at the capture's top level. With the stated inputs this check **fails**: the maximum is 22 ms, above the 20 ms inclusive limit. Omitting the file or changing a reported value without changing the referenced JSON produces **inconclusive**.

```sh
simtrail intake evaluate capture.json --plan plan.json --evidence-root evidence
simtrail intake run capture.json --plan plan.json --evidence-root evidence --db inspection.db
simtrail intake retest second-capture.json --plan plan.json --evidence-root evidence --db inspection.db --against latest
```

The ledger saves the exact plan snapshot, declared acquisition, report and retest relationship. A changed plan requires a fresh baseline. For field names, CLI behavior and codes see also the [first-boot pilot guide](first-boot-pilot.md).

## What each rule means

| Kind | Fields | How an observation is assessed |
| --- | --- | --- |
| `numeric` | `unit`, `stat`, `min_samples`, at least one of `lower` / `upper` | Each bound has a finite `value` and an explicit boolean `inclusive`. Units must match exactly. `all` applies limits to each sample, `min` / `max` / `mean` apply them to the selected statistic. `p90` and `p95` use the nearest rank rounded up, with no interpolation. |
| `boolean` | `expected`, optional positive integer `min_samples` (default 1) | Every recorded boolean must equal the expected boolean. Numeric 0/1 and text such as "pass" are invalid input. |
| `unresolved` | Common fields only | The named criterion is pending. A value or an attached file cannot make this check pass. |

Every check requires a unique ID, a readable label and a non-empty `basis` explaining where the requirement comes from. The plan must be nonempty. A minimum sample count checks how many values were supplied. When a procedure calls for independent trials, preserve trial IDs or timestamps in the source record so a reviewer can verify the sampling method. Removing observations cannot waive requirements. The evaluator cannot know requirements that were never declared in the first place: the quality owner reviews the complete stage scope before using its plan digest.

Allowed evidence sources are `hardware`, `digital-design` and `synthetic`. All checks in a plan must use the same source. Keep CAD findings and physical measurements in their own plans and reports. A complete digital-design stage or synthetic walkthrough is not approval of any physical unit.

## Evidence and decisions

- The file reference is relative to an explicitly trusted evidence directory. Its digest is checked before any observation can pass or fail a measured criterion. Keep this directory private if it contains design files or identifiable measurements.
- A plan can pin an RFC 6901 `evidence_pointer` to a value in a JSON attachment. A scalar matches a single-element `values` list. A JSON array must match all values in order. The report marks matching values as `matched_attachment_json`. This verifies agreement with the source bytes. It does not establish accuracy, physical origin, fixture setup, sign convention or authorship.
- A timing rule can require `evidence_schema` equal to `simtrail.timing-summary/1`. Choose `/values` in milliseconds for latency or `/responded_by_deadline` for booleans. Pin the integer `observation_ms` window on a boolean timing rule to prevent a recorder from extending the deadline. Numeric timing rules may also pin their window. Replaying the full series binds the report to the raw acquisition.
- When the evidence is a photo, PDF or other document with no JSON pointer, a verified digest identifies the attachment and `value_provenance` remains `operator_reported`. SimTrail evaluates the supplied values without independently reading their meaning from the attachment.
- A valid measured failure takes precedence over an unresolved or missing check. Missing evidence, source mismatches, a changed plan, wrong units and unverified attachments cannot produce a passing report. All results are `shadow_only`; factory disposition and final acceptance remain separate human decisions.
