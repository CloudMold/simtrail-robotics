# Receive a printed part and check its external dimensions

A receiving inspector needs to answer three different questions. Which file defines this part? What did the supplier print? What does this particular piece measure? SimTrail keeps the source file, print-job evidence and measured readings together and shows which questions still need evidence.

## Start from the design before the shipment arrives

From a source checkout, use the installed `simtrail` executable (or `uv run --locked simtrail`). Keep each inspection's working files outside the public site. The following examples assume that `cad/bracket.stl` is relative to the current evidence directory.

```sh
simtrail dimensions draft cad/bracket.stl --evidence-root . --profile assembly-a \
  --part-id bracket-v1 --side left --hardware-revision A --source hardware \
  --cad-unit mm --out part-plan.json
simtrail dimensions reference --plan part-plan.json --evidence-root . --out design-reference.json
simtrail dimensions guide --plan part-plan.json --evidence-root . --out three-views.html
```

Specify a CAD unit only when a drawing or export record establishes it. STL does not encode this convention. Supply `--axis-scale X Y Z` only when there is a basis for those scale factors. The guide uses the original vertices and highlights the **external extent along each design axis**. A technician needs the physically identifiable orientation and approved contact surfaces to repeat the measurement. A bounding box cannot validate a mounting hole, wall thickness or internal clearance.

The draft retains all three axes with pending tolerances. The responsible engineer can set the fixture and instrument IDs and revisions, the absolute inclusive lower and upper limits in integer nanometres, uncertainty of the measured span and the minimum number of setups. Include each axis's `measurement_instruction` and `basis`. Instrument resolution alone does not establish uncertainty. An operator enters decimals in mm or inches. The unit in the captured reading is preserved.

## At receiving

1. Identify the parent assembly or receiving unit, supplier lot and individual physical piece. Record the actual part and side. Attach the applicable source documents. A descriptor links to the underlying dispatch record, approved limits or instrument certificate by relative path and SHA-256. The [synthetic example](../examples/dimensional/README.md) shows complete files. You may omit missing descriptors. The report preserves available readings and identifies what still needs review.
2. Create a registration and give the inspector the offline worksheet. Keep the registration under the quality owner's control. Issue a fresh run ID for each acquisition.

   ```sh
   simtrail dimensions registration --plan part-plan.json --unit-id assembly-001 --lot-id lot-01 \
     --piece-id left-001 --run-id receiving-01 --evidence-root . --dispatch documents/job.json \
     --tolerance-approval documents/drawing-approval.json --calibration documents/instrument.json \
     --out receiving.json
   simtrail dimensions sheet --registration receiving.json --out receive-part.html
   ```

3. Open the worksheet locally. Identify the operator and actual measurement time. Take a reading at the defined contact points, remove the piece and set it up again, and retain each original setup photograph in the evidence directory using the relative path recorded on the sheet. Export the acquisition JSON into that directory. Repeated numbers entered from the same placement count as one setup.
4. Review the raw results, including measurements waiting for approved limits. This command can write a new index for later replay. The registration, acquisition and attachments all remain available under the same evidence root.

   ```sh
   simtrail dimensions evaluate --registration receiving.json --acquisition readings.json \
     --evidence-root . --out receiving-report.json --index-out index.json
   ```

Use `--format html` with `reference`, `evaluate` or `replay` for a printable report. The [public example](https://karekin.github.io/simtrail-robotics/dimensions/receiving-report.html) shows both original readings and the measurement interval for each.

## Archive the inspection and compare the repair

Once you can identify the actual fixture, freeze a station plan for this piece and lot. It binds the reference STL, draw limits, applicable supporting document digests, part and side. Preserve this plan as the independently selected station configuration.

```sh
simtrail dimensions station-plan --registration receiving.json --stage dimensional-receipt \
  --check dimensions.part --out station-plan.json
simtrail dimensions receive --registration receiving.json --acquisition readings.json \
  --station-plan station-plan.json --evidence-root . --out station-capture.json
simtrail intake run station-capture.json --plan station-plan.json --evidence-root . --db ../receiving.sqlite3
```

For the same piece after a repair, reuse its approved policy, assign a new run ID, repeat the setup with fresh evidence and use `intake retest` with the new station capture and `--against latest`. A replacement gets its own piece identifier and baseline. The original remains in the parent's inspection history. To use the browser, start `simtrail serve --plan station-plan.json --evidence-root . --ledger ../receiving.sqlite3` and load the prepared station capture.

## Read the result

The report shows the verified design span, the expected span at the declared scale and the dispatched nominal span when supporting print evidence matches. Each caliper reading has a value and unit, its comparison with the confirmed nominal when available, a measurement interval and a setup ID.

An axis can pass when the required independent setups have complete evidence and every interval is inside its approved band. Consistent intervals outside the same boundary indicate a failure. Opposing outcomes across setups or an interval crossing the limit call for review of placement, instrument and source readings. Unapproved tolerances retain measurements as **INCONCLUSIVE**. Verified file digests identify the submitted bytes. Inspectors still need to establish that the labels, physical piece, setup and calibration actually match them. These results concern only the specified external dimensions.
