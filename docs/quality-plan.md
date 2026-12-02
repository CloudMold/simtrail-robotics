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

## Use a registered reader batch at the inspection station

Choose `kind: "reader_batch"` when a requirement uses independently marked video frames from several trials. A rule has the common `id`, `label`, `basis` and `source` fields plus `batch_policy_sha256`. Generate a bound station rule using `simtrail readers station-plan --help` or compute the digest with `simtrail.reader_batch.policy_digest(registration)`. It covers the ordered trial IDs, device and fixture identity, readers, rounds, event definitions, deadline, percentile and calibration assumptions. A fresh run ID is permitted for repair retests.

Register each acquisition using the station's own registry before collecting the trials. In the quality capture, identify the run and point its observation to the completed batch index. The index digest refers to the actual file bytes.

```json
{
  "source": "hardware",
  "run_id": "inspection-02",
  "evidence": {
    "ref": "inspection-02/index.json",
    "sha256": "<64 lowercase hex digits>"
  }
}
```

Archive the initial inspection with these operator-selected paths, then remeasure the repaired device and compare the new capture.

```sh
simtrail intake run first.json --plan station-plan.json --registry registrations.sqlite --evidence-root evidence --db inspections.sqlite
simtrail intake retest after.json --plan station-plan.json --registry registrations.sqlite --evidence-root evidence --db inspections.sqlite --against latest
python -m simtrail.quality_evidence RECORD_ID --db inspections.sqlite --registry registrations.sqlite --evidence-root evidence
```

The station replays the index against the locally registered digest, original frames, independent answer sheets and calibration records. For hardware it checks the fixture, acquisition clock, calibration descriptor and certificate, and uses the physical timing interval. Synthetic batches use their stated timing assumptions. Missing trials, a changed deadline, wrong device or missing registration leave the check inconclusive. The receipt includes the local registration time. A hardware capture must have a timestamp at or after registration. This compares recorded times and relies on the station clock and the provenance of the original recording.

A retest uses the same policy, a newly registered run and fresh acquisitions. The ledger rejects image sequences copied from an earlier linked inspection, including overlapping frame ranges of an imported video. Back up the registration database, inspection database and evidence files together. Rechecking an archived verdict verifies the original registration receipt.

If a registered trial has no acquisition or a reader has not supplied a scoreable mark, the station lists the trial ID and remaining readings. It also shows the counts of eligible trials, contributing readers and scored readings. The batch stays inconclusive. When all supplied files replay successfully, the archived attachment check exits 0 and records a verified attachment with an inconclusive batch. A changed input that the index explicitly references, a mismatched recording or a changed registration receipt makes the attachment unverified and the recheck exits 3. Keep the original archive when collecting fresh measurements.

## Inspect one isolated servo

An isolated `servo_identity` check binds a tagged specimen and lot to one side of an assembly revision, the fixture, the registered model number and the read-only protocol. The returned bus address is a configuration value. Track the physical servo using its specimen label, and use `simtrail servo roster` to compare the independently inspected devices assigned to a whole bus. The station checks at most one servo in each capture.

Generate the station plan and capture with `simtrail servo station-plan` and `simtrail servo receive`. The capture uses `not-applicable:isolated-servo-receipt` for the assembly firmware field. The station displays the actual servo firmware when the trace contains a valid reading. A timeout, checksum error or error status leaves the identity unresolved. A confirmed different model can fail the individual identity check. Mechanical operation requires a separate physical test.

Use a new isolated query and run ID after resolving a connection problem. Repeated queries of one working device may legitimately return identical wire bytes. The ledger tracks the acquisition ID and trace digest, and preserves the original inspection. If two reliable readings identify different models for the same label and assembly revision, inspect the label and fixture connection. Use a new specimen label and initial inspection for a replacement. A new assembly hardware revision can carry a new recorded assignment.

## File a continuous-operation test

An `endurance` check pins the complete station policy for one unit, firmware, assembly configuration, fixture and evidence source. The policy specifies the operating duration, maximum observation interval, monitored counters or gauges, workload, power and environment. Keep unapproved limits and unqualified instruments visible in the original registration. If the actual operating conditions are still undecided, leave the corresponding physical dossier requirement pending until the responsible operator approves the protocol.

Generate a station plan from the approved registration and file the completed recording. Choose new output paths when recording a repair or rerun.

```sh
simtrail endurance station-plan --registration run-a/registration.json --out station.json
simtrail endurance receive --registration run-a/registration.json --station-plan station.json \
  --evidence-root . --acquisition run-a/acquisition.json --out first.json
simtrail intake run first.json --plan station.json --evidence-root . --db inspections.sqlite
```

The station reopens the start record, raw telemetry, closing receipt and qualification originals. The report shows confirmed violations alongside covered time, missing intervals and channel observations. A cumulative counter can start above zero. Its in-window increase is assessed against the registered allowance. A short acquisition or a break across device boots cannot establish an uninterrupted run. A verified violation during a partial run can still produce **FAIL**.

For a retest, register a new run, collect fresh telemetry and file the resulting capture with `simtrail intake retest after.json --plan station.json --evidence-root . --db inspections.sqlite --against latest`. Keep the originals for every run in the linked chain. The ledger checks acquisition IDs, raw digests and recorded windows for reuse. A firmware or configured-protocol change requires a new compatible baseline.

A hardware endurance dossier row must agree with the reviewed unit's model, configuration, hardware revision and exact firmware. It reports the most recent eligible station record and reopens its originals. A changed source file or a newer incomplete run prevents the earlier pass from supplying current physical evidence.


## Link release-qualified software

A `tool_contract` station records results under the separate `software-release` source. Use a release-scoped dossier requirement and verify the deployed version through the as-built station to apply that result to an individual machine. [Release identity, installation readback format and executable example](software-release-binding.md)
