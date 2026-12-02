# Inspect and retest a robot at a local station

You can run this walkthrough with the files in [examples/private-station](../examples/private-station). The dial and switch readings are synthetic. The session runs on your workstation and requires no robot, account or model service.

1. From a source checkout, start the station. The ledger directory is created when you first archive a run.

   ```sh
   uv run --locked --python 3.11 simtrail serve --plan examples/private-station/plan.json --evidence-root examples/private-station/evidence --ledger .local-station/demo.sqlite3
   ```

2. Open **http://127.0.0.1:8765/station/**. Load `examples/private-station/before.json`. Evaluate it, then save it as the initial inspection for `EXAMPLE-001`. The center check fails because one reading is 2.4° and the inclusive upper limit is 2°. The switch passes.
3. Load `examples/private-station/after.json`. Record the adjustment and save the retest against the preceding record. The center now passes, and the switch still passes. The report links back to the initial inspection.
4. Open the unit's history, then reopen the initial inspection. Its original result remains available. Restarting the station with the same plan and ledger restores that history.

## Use your own measurements

Keep your station directory outside the public site. Choose one [plan](quality-plan.md) per stage and evidence source. Leave unknown criteria listed as unresolved. Generate a blank capture with `simtrail intake template --plan PLAN.json`. Enter the actual unit ID, run ID, firmware and timestamp when a measurement takes place. Keep the original trace beside the capture and specify its relative path and SHA-256 for each observation that uses it. Use a plan-owned JSON pointer to tie values to the attachment bytes.

The station checks attachments on the computer running the server. Pass an explicit `--evidence-root` to restrict file lookup to your measurement directory. When omitted it uses the local plan's directory. Omitting `--ledger` opens an evaluation-only station. A public static site cannot receive private station captures. The tool binds to the loopback address and the ledger is a local SQLite file.

The ledger stores plan and capture snapshots, findings and attachment digests. Back up the evidence directory along with the SQLite file so subsequent inspectors can recheck the originals. From the same Python environment run:

```sh
python -m simtrail.quality_evidence RECORD_ID --db PATH_TO_LEDGER --evidence-root PATH_TO_ATTACHMENTS
```

A digital-design finding applies to the files examined. A hardware finding applies to the stated unit, measurement procedure and fixture. Verify the as-built configuration, calibration, repeatability and acceptance limits before using results for physical disposition. See [first-boot pilot](first-boot-pilot.md) for the shadow inspection workflow.

## Print a blank worksheet for the bench

From the repository root, generate an offline HTML file from the same plan used at the station. Choose a new file for each plan revision.

```sh
simtrail intake worksheet --plan examples/private-station/plan.json --out bench-sheet.html
```

Open the local HTML file and print it. The bilingual sheet lists all required checks in plan order, marks the evidence source and gives each criterion, sample count, unit and basis. It leaves space for the actual serial, fixture, operator, timestamp, readings and original attachment references. Criteria awaiting approval are marked **INCONCLUSIVE**. After collection, enter the readings in a capture generated with `intake template` and verify them at the station with the original attachments. A completed worksheet records observations and requires separate review for physical release.
