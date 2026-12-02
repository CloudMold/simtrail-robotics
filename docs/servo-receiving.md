# Receive an XL330 actuator before connecting a shared bus

Two servos can both be the correct model and still have incompatible addresses for a shared segment. The first check identifies one tagged device in isolation. The second takes those individual receipts and compares them against the planned wiring. They answer different questions.

Try the [offline synthetic example](../examples/servo-receipt/README.md) before selecting any port. You can open the [public comparison page](https://karekin.github.io/simtrail-robotics/servo/) directly.

## What the probe reads

The ROBOTIS XL330-M288-T reports model number **1200**, and XL330-M077-T reports **1190**. For these models, model number occupies two bytes starting at address 0, firmware version is at address 6, and primary ID is at address 7. These are distinct from the receiving label attached to the physical piece. [M288 control table](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/) · [M077 control table](https://emanual.robotis.com/docs/en/dxl/x/xl330-m077/)

The operator selects one port, baud rate and unicast ID. SimTrail issues a Protocol 2.0 PING. After a clean response from one of the supported models it issues a READ for addresses 0–7 at the same ID. It saves the actual transmitted and received bytes. Replaying the file checks the packet lengths, stuffing, CRC, status, model, firmware and address consistency. No device register changes are part of this workflow. [Protocol 2.0 packet specification](https://emanual.robotis.com/docs/en/dxl/protocol2/)

The observed firmware version is a recorded identifier. An engineering requirement for an allowed firmware revision must be reviewed separately. Measurements of position, torque, alignment and movement likewise belong to other inspections.

## Bring one identified piece to the fixture

Use an approved fixture and the manufacturer's electrical setup procedure. Isolate the tagged servo on its fixture branch. Follow the manufacturer's power-off procedure when connecting or disconnecting the actuator, and use a compatible adapter. The operator establishes which physical piece was attached. File and pixel checks do not authenticate the scene in a photograph. [Manufacturer's setup precautions](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/)

Save the single-piece label and fixture photo in the local evidence directory. Use the supplier's recorded communication settings or a known bench assignment. An unanswered query at a particular ID or baud rate leaves the identity unresolved. A clean PING followed by no READ may also result from the device's status-return configuration. The probe does not try other addresses automatically.

```sh
# From a source checkout, install the serial acquisition extra for this environment.
uv sync --locked --extra hardware
```

The following example registers one piece in a fictional assembly. Replace the identifying values with the actual labels. All later paths are relative to the same local evidence directory. Omit `--planned-bus` until the wiring plan is known.

```sh
simtrail servo register --profile test-assembly --unit-id assembly-01 --hardware-revision A \
  --part-id axis-actuator --side left --piece-id tag-017 --lot-id lot-02 --run-id check-001 \
  --fixture-id isolated-bench --fixture-revision 1 --source hardware \
  --expected-model-number 1200 --planned-bus link-A --out left-reg.json
simtrail servo probe --registration left-reg.json --port "$SELECTED_PORT" --id "$SELECTED_ID" \
  --baudrate "$SELECTED_BAUD" --operator-id "$INSPECTOR" --probe-bus-id isolated-branch \
  --single-tagged-specimen --tag-photo photos/tag-017.png --evidence-root . --out left-trace.json
simtrail servo evaluate --registration left-reg.json --trace left-trace.json --evidence-root . \
  --index-out left-index.json --out left-result.json
```

To generate a printable report use `--format html --out report.html` with `servo evaluate`, `replay` or `roster`.

Use new output filenames and retain the original trace, registration, photo and index together. The probe requires a new explicit invocation for each unit. Replay runs offline. A software-emulated port belongs in a registration marked `synthetic`.

| Finding | What to do with that piece |
| --- | --- |
| Required model and independent register read agree | Keep the receiving label, measured primary ID, bus speed, firmware and operation history. |
| A valid response identifies another model | Hold this piece for comparison against the supplier record. Treat a replacement as a different piece. |
| No reply, device alert, inconsistent identity, extra reply or invalid packet | Keep the raw trace and inspect the fixture setup, selected address, return settings or device-reported alert as appropriate. Repeat after the cause is understood. |
| Wire identity established, matching physical label evidence missing | Retain the wire observations. Physical identity remains inconclusive. |

## When the parts list gives only the servo family

Use `servo register --model-pending` in place of `--expected-model-number` when the exact variant is awaiting approval. Use the real assembly, physical piece label, lot and run ID as usual. The probe still reads the supported XL330 identity. A matching PING and control-table read preserves the observed model number, firmware and address. The model-acceptance result remains **INCONCLUSIVE**. A PING from an unsupported model leaves the control-table ID unconfirmed.

These receipts can reveal an address collision on a known planned bus before its exact model requirements are finalized. When an approved BOM supplies the model later, keep the original receipt. Freeze a new roster using a per-slot assignment, for example `{"left":{"expected_model_number":1200}}`. The new roster compares the recorded observations to that target; the original station receipt retains its original decision. Select the target and collect fresh evidence for a new approved receiving baseline. The roster helper rejects changes to a previously specified model, and the archive flags two reliable, conflicting model identities under the same tagged piece.

## Archive and check the intended assembly

Freeze the receiving policy for the identified piece. The station records the actual servo firmware inside the measured finding. The host's firmware field is marked inapplicable during this isolated receipt.

```sh
simtrail servo station-plan --registration left-reg.json --out left-station.json
simtrail servo receive --registration left-reg.json --trace left-trace.json --evidence-root . \
  --station-plan left-station.json --out left-capture.json
simtrail intake run left-capture.json --plan left-station.json --evidence-root . --db ../receiving.sqlite3
```

For a repeat inspection of the same piece, assign a new run ID, reacquire, prepare the new capture and use `intake retest` with the existing plan and ledger plus `--against latest`. A bus address is configurable, so it is never used as the physical serial number.

After separately reading the other piece, the wiring owner prepares the intended slot roster. Keep its printed digest separately. An optional `--assignments` JSON file may supply `group_id`, `expected_primary_id` or `expected_baudrate` for a slot when those targets have been specified.

```sh
simtrail servo roster-plan --slot left left-reg.json --slot right right-reg.json --out wiring.json
simtrail servo observations wiring.json --expect-roster-sha256 "$WIRING_SHA256" --evidence-root . \
  --entry left left-index.json --entry right right-index.json --out observed.json
simtrail servo roster wiring.json observed.json --expect-roster-sha256 "$WIRING_SHA256" \
  --evidence-root . --out wiring-report.json
```

Two distinct pieces with the same primary ID conflict when assigned to the same single-rate bus. The same ID can be used on physically independent segments. The planned assembly bus is taken from the registered wiring assignment, independent of the probe's isolated fixture branch and port name. Missing pieces, unknown topology or missing identity evidence remain visible. A compatible roster still needs verification of the installed wiring.
