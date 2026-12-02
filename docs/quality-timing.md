# Measuring an event on a station clock

Use this adapter when an acceptance item needs elapsed time between an actual stimulus and an independently observed response. For example, a fixture can timestamp a button edge and a photodiode edge at a status lamp. A motor command, queued acknowledgement or predicted motion cannot establish when the physical response occurred. For sustained conditions, the station's response detector must measure the required dwell before it emits an edge. Document and validate that detector independently.

The analyzer reads files and never connects to or commands a device. The example below is synthetic; its observation window is illustrative. Keep real product rules, serial numbers and captures in your own station workspace.

## Declare the trials before acquisition

Save the following as `manifest.json`. The observation window begins at the stimulus edge. Select a window long enough to test your actual requirement. Use a monotonic clock shared by the stimulus detector, response detector and acquisition-end recorder. A board reboot or a switch of clocks requires a new measurement run.

```json
{
  "schema": "simtrail.timing-manifest/1",
  "identity": {
    "unit_id": "fixture-demo", "run_id": "light-test-1", "source": "synthetic",
    "hardware_revision": "example-a", "firmware": "example-fw",
    "fixture_id": "example-bench", "fixture_revision": "v1"
  },
  "clock_id": "bench-boot-1", "time_unit": "ms", "observation_ms": 400,
  "stimulus_channel": "button-edge", "response_channel": "photodiode-edge",
  "end_channel": "recorder", "trial_ids": ["tap-1"]
}
```

In `trace.json`, repeat the manifest identity, clock and units. Store actual event ordering. Each event carries its acquisition trial, run and clock IDs. The end marker comes from the recorder after confirming coverage and the loss count for this window. An exporter should omit confirmation if coverage cannot be determined. Never manufacture an end marker from a planned duration.

```json
{
  "schema": "simtrail.timing-trace/1",
  "identity": {
    "unit_id": "fixture-demo", "run_id": "light-test-1", "source": "synthetic",
    "hardware_revision": "example-a", "firmware": "example-fw",
    "fixture_id": "example-bench", "fixture_revision": "v1"
  },
  "clock_id": "bench-boot-1", "time_unit": "ms",
  "events": [
    {"trial_id":"tap-1","run_id":"light-test-1","clock_id":"bench-boot-1","tick":1000,"kind":"stimulus","channel":"button-edge"},
    {"trial_id":"tap-1","run_id":"light-test-1","clock_id":"bench-boot-1","tick":1160,"kind":"independent_observation","channel":"photodiode-edge"},
    {"trial_id":"tap-1","run_id":"light-test-1","clock_id":"bench-boot-1","tick":1400,"kind":"window_end","channel":"recorder","complete":true,"dropped_events":0}
  ]
}
```

## Derive and use measurements

```sh
uv run python -m simtrail.quality_timing manifest.json trace.json --out summary.json
```

Use a new output path. Place both input files in the output directory or one of its children. The summary includes their relative paths and exact SHA-256 hashes. The example yields `values: [160.0]` in milliseconds and `responded_by_deadline: [true]`. File exports must use one unit throughout (`ns`, `us`, or `ms`, integer ticks); the output latency unit is always `ms`.

| Observation | Outcome |
| --- | --- |
| One response reached a distinct, independently observed channel in each window | The numeric vector includes every expected trial, in manifest order. A late observed edge retains its actual latency and a false deadline flag. |
| No response, loss-free recorder explicitly covered the complete window | `NO_RESPONSE` for that trial. The deadline flag is false; no numeric vector is emitted for the batch because latency is censored. |
| Missing trial, missing or conflicting events, unexpected phase order, unconfirmed recorder, lost data, or prematurely closed window without a response | `INCONCLUSIVE`. Individual observations remain available. Both aggregate vectors are withheld. |
| Invalid document, mixed clocks, source/run mismatch, unknown channels or trial IDs, invalid or backwards tick | Invalid input. No summary is created. |

Command exit codes are 0 for measured in-window responses, 1 for a confirmed missed deadline, 3 for incomplete evidence and 2 for input/output errors. These are acquisition statuses. Product pass/fail depends on the locally approved acceptance plan.

For a local numeric rule use `evidence_pointer: "/values"`, unit `ms` and the required minimum sample count. A boolean requirement that *every* trial respond by its deadline can use `evidence_pointer: "/responded_by_deadline"`. Bind the attachment reference and its SHA-256 to the capture. Retain the manifest and trace together with the summary for rechecking. Never replace an unobserved response with zero, the configured timeout, or a percentile computed from the surviving trials.

The recorder explicitly declares physical channels, timebase and recording completeness. Valid file structure or a matching hash cannot authenticate those declarations. Acceptance of a physical timing measurement still requires a qualified clock, independent detector, verified fixture and station procedure for that body.
