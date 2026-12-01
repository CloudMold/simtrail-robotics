# From the first power-on to the repair bench

[Open the first-boot card](https://cloudmold.github.io/simtrail-robotics/checkup/) · [Inspection recipe and units](inspection-recipe.md) · [Read-only servo acquisition](inspection-capture.md)

Open Duck’s own pre-policy checklist asks for joint positions/offsets, IMU orientation and foot switches. SimTrail turns those three checks into a local evidence record for a supported 14-actuator Mini V2 fixture profile. The rules classify signals; they cannot infer that a specific component must be replaced. The public captures are fictional and are clearly labeled **synthetic**. [Pinned upstream checklist](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/checklist.md)

## Work through a unit

1. **Identify it.** Record the serial, actual hardware revision, firmware, independently characterized fixture and its revision. Check that the physical landmarks, travel and axis conventions suit that exact build. The provided angles and tolerances are pilot engineering settings. Obtain the manufacturer or station engineer's approval before collecting on a new build.
2. **Measure it independently of its commands.** Support the device in the prescribed fixture, with autonomous motion stopped. Use approved mechanical references to establish neutral and signed travel for each joint. Three known static body orientations check accelerometer axis mapping. Four controlled foot loads distinguish left, right and stuck contact readings. Use one run ID and monotonic acquisition clock for all windows. A commanded angle and a cached last reading cannot prove mechanical position or acquisition freshness.
3. **Explain the result.** In the published example, a physically referenced right knee reports about +8° at neutral. The sign and position checks show what the station observed. They guide the operator to inspect alignment, mounting and the offset settings. The fixture, wiring and calibration remain alternative explanations until independently checked.
4. **Make an approved correction and remeasure.** Capture new observations under a new run ID. Link them to the immediately preceding compatible record and describe the work performed. A new firmware, hardware or fixture revision needs a new baseline. Store raw inputs and recipe snapshots alongside the reports.

The public viewer reads demonstration data or opens a local report in the browser. In the local studio, an explicit request can send raw observations to the loopback evaluator. The browser evaluation route does not archive them. The CLI below writes an inspection history to a SQLite file you choose.

```sh
work=$(mktemp -d)
sample=simtrail/web/checkup/samples
uv run simtrail intake run "$sample/faulty.json" --db "$work/checks.db" > "$work/before.json" || test "$?" -eq 1
uv run simtrail intake retest "$sample/repaired.json" --db "$work/checks.db" --against latest --action "Demo: alignment, axes and switch corrected" > "$work/after.json"
uv run simtrail intake history DUCK-DEMO-002 --source synthetic --db "$work/checks.db"
```

Inspection command exit codes are 0 for pass, 1 for detected failures, 3 for inconclusive evidence and 2 for input or compatibility errors. A credible failure takes precedence over missing checks; inspect the counts and individual findings. Every initial and retest result is a **shadow-only** judgment. Repeating a run with the same ID and identical evidence is idempotent; conflicting evidence cannot overwrite it. Stored digests detect edits; they do not authenticate an operator or sensor.

## Connect a bench

- Use `uv run simtrail intake template > capture-template.json` for an empty form. Branded demo files must retain their synthetic origin. Populate a hardware capture only from independently acquired measurements.
- For the supported STS3215 mapping, the [explicit serial adapter](inspection-capture.md) sends unicast position reads and records responses. It does not set torque, move motors or write calibration. A partial joint capture can be evaluated, and missing channels remain inconclusive.
- A station that already has suitable sensors configured can provide same-process, timestamped, fresh IMU and foot readings through the [station adapter example](../examples/duck_checkup_sensors.py). Verify the alignment of the body frame, static specific force in m/s² and normalized contact polarity on that station. Opening a serial port requires a free, compatible interface. The current release was software-tested, including a pseudo-terminal, with no physical unit attached.

## Run a factory shadow pilot

Start with one hardware revision and one calibrated fixture. Preserve the existing human release decision. Select consecutive units from a defined lot, include known-good units and representative known defects, and re-run a subset across operators. Track separately which defects are outside this recipe (e.g. motor torque under load). Review every disagreement against an independent reference. Use a separate reference set before changing acceptance thresholds.

To compare initial inspections with the existing station, create a manifest using saved record IDs. Each reference ID points to the existing inspection or independently adjudicated work order. The station time is an operator-supplied wall-clock duration including handling. The raw sensor sampling duration alone does not establish throughput.

```json
{"schema":"simtrail.shadow-reference/1","lot":"PILOT-01","units":[
  {"unit_id":"YOUR-SERIAL","record_id":"SAVED-INITIAL-RECORD-ID",
   "reference":"good","reference_id":"MANUAL-INSPECTION-ID","station_seconds":180}
]}
```

```sh
uv run python -m simtrail.intake_shadow reference.json --db checks.db > shadow-summary.json
```

Use `good`, `defective` or `unresolved` based on the agreed inspection scope. The summary keeps a 3×3 matrix, counts definite good units incorrectly flagged and defective units marked pass, lists inconclusive inspections, and shows timing coverage. It rejects retest substitution, duplicated units and mixed measurement configurations. A missing denominator is reported as null. The software does not verify that manual labels are independent or that the selected lot is representative.

Before using results for production, establish repeatability across units, operators and fixtures. Agree limits on missed defects, unnecessary holds and cycle time with the quality owner, and review sample sufficiency by defect type. A handful of successful synthetic cases cannot establish any of those limits.
