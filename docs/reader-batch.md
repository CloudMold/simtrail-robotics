# Can the whole batch meet a timing deadline?

A camera gives a range for the time between the visible cue and the visible response. A batch combines these ranges for the **trials declared before acquisition**. Four people reading the same clip still produce one trial. You can replay the saved inputs and use the result in the local acceptance station.

## Try a complete example

From a checkout, generate the four [fictional shutter batches](../examples/reader-batch/README.md) in a new directory. Open each report, or reconstruct one from the saved evidence:

```sh
uv run --locked --python 3.11 python examples/reader-batch/generate.py /tmp/shutter-batches
cd /tmp/shutter-batches/p95-overlap
simtrail readers replay batch-index.json --expect-index-sha256 "$(cat batch-index.sha256)" \
  --registration registration.json --registry ../station.sqlite3 --evidence-root . \
  --format html --out fresh-report.html
```

For the command outside the checkout, use the installed `simtrail` executable or its absolute path in the project's virtual environment.

## Before recording

Prepare an identified station timing manifest with every independent trial ID and an approved quality plan. `protocol` derives the nearest-rank statistic and inclusive deadline from the selected numeric check. It checks the hardware, fixture revisions, source, declared sample count and configured observation window. Keep those source documents with the registration. The following names and frame definitions illustrate the workflow.

```sh
simtrail readers protocol --timing-manifest timing-manifest.json --quality-plan quality-plan.json \
  --check response.p95 --reader operator-a --reader operator-b --rounds 2 \
  --stimulus-definition 'First frame in which the left lamp lights' \
  --response-definition 'First frame in which the marker crosses the reference' \
  --out registration.json
simtrail readers register --registration registration.json --registry ../station-registrations.sqlite3
```

Keep the station registry under the quality owner's control. Registration stores the original file bytes, SHA-256 and local registration time. Repeating the same registration returns its original receipt. Changing the file under an existing unit and run is rejected. A digest and local time establish a station record. Independent clock evidence and acquisition procedure establish when the physical event occurred.

For a known **total error bound on elapsed time**, add `--error-bound-ns` to the protocol command. Hardware also requires `--calibration descriptor-ref.json`, an attachment descriptor with `calibration_id`, relative `ref` and `sha256`. The referenced JSON has schema `simtrail.reader-calibration/1`, the same calibration ID, source, unit, firmware, hardware and fixture revisions, fixture ID, the applicable `clock_id`, the integer `error_bound_ns`, a textual `basis`, and a `certificate` object with the independent file's `ref` and `sha256`. References are relative to the evidence root. The station verifies these files and the timebase recorded in the frames. The responsible engineer establishes the numerical bound and its applicability to the setup. An unknown bound may be left blank, which permits a frame-domain result and withholds a physical verdict.

## Capture and read

1. Generate metadata for each registered trial, for example `simtrail readers acquisition --registration registration.json --registry ../station-registrations.sqlite3 --trial trial-01 --clock-id camera-1 --out trial-01-meta.json`.
2. Use [video import](quality-video.md) on the corresponding original recording. The resulting sequence is bound to this run and registration. For native frame acquisitions, record the same `batch_binding` alongside the pixels. Keep each source recording, frame sequence and independent time reference.
3. Run `simtrail readers batch-plan --registration registration.json --registry ../station-registrations.sqlite3 --evidence-root . trial-01/sequence.json trial-02/sequence.json --out reader-plan.json` with every available trial file. The plan inherits the registered readers, rounds, deadline and event definitions. A missing clip remains on the registered list.
4. Issue the [offline packets](reader-study.md) and collect individual answers. Keep the plan, registration, returned JSON files and frame evidence together. Build the index using paths relative to this root.

```sh
simtrail readers batch --registration registration.json --registry ../station-registrations.sqlite3 \
  --evidence-root . --plan-ref reader-plan.json answers/*.json --out batch-index.json
```

Save the printed index digest. Replaying the index recomputes the result from the frozen registration, original clips and answers. The index lists references and hashes, so a copy of the index alone is insufficient for a later audit.

## Use the result in a serial-numbered inspection

`readers station-plan` creates a separate inspection stage for this criterion. Choose a profile, stage, stable check ID, readable label and the actual engineering basis. Keep the generated plan for comparable runs. Each new run requires its own advance registration and fresh physical evidence.

```sh
simtrail readers station-plan --registration registration.json --registry ../station-registrations.sqlite3 \
  --profile fixture-demo --stage timing-review --check optical.response --label 'Visible response time' \
  --basis 'Approved station timing specification' --out timing-station.json
simtrail readers capture --registration registration.json --registry ../station-registrations.sqlite3 \
  --quality-plan timing-station.json --check optical.response --recorded-at "$MEASUREMENT_COMPLETED_AT" \
  --evidence-root . --expect-index-sha256 "$INDEX_SHA256" batch-index.json --out inspection.json
simtrail intake run inspection.json --plan timing-station.json --evidence-root . \
  --registry ../station-registrations.sqlite3 --db ../inspections.sqlite3
```

The timestamp is the actual collection completion time including timezone. Use `intake retest` with the same plan, evidence root, registry and ledger flags, the new capture, `--against latest` and a repair note. To use the browser, start `simtrail serve --plan timing-station.json --evidence-root . --registry ../station-registrations.sqlite3 --ledger ../inspections.sqlite3`. Import the capture to assess or archive it. A changed acceptance policy calls for a new baseline.

## Read the verdict

For each trial, take the smallest lower and largest upper bound over all required independent readings. Sort the trial lower bounds and upper bounds separately, then select the predeclared nearest rank from each list. For P95 with 30 trials this is rank 29. The selected bounds can come from different trials. This is a bound on this batch's observed sample percentile. It does not estimate the future fleet percentile or provide a confidence interval for that population.

Apply the frozen timing error allowance to the resulting range. With inclusive upper limit T, an upper bound at or below T passes the criterion, a lower bound above T fails, and a range spanning T remains inconclusive. A missing required trial or reading leaves the percentile unscored. An incomplete clock or calibration record leaves the physical verdict inconclusive. Acceptance of a full unit still requires the applicable remaining checks.
