# Did the unit actually stay under observation?

Two timestamps two hours apart establish elapsed time. An endurance receipt also needs to show what the unit was doing, which conditions were in force, what the instruments could observe, and what happened between those timestamps.

Try the [generated counter example](../examples/endurance/README.md) and the [independent TCLab temperature file](../examples/tclab-endurance/README.md). The latter contains 201 measurements from a publisher's thermal-bench experiment. Removing seven samples around its peak leaves the same first and last timestamps and a lower observed peak. The two-hour robot criteria require their own unit, monitoring methods, conditions and evidence.

## Freeze the operating protocol

For a specified assembly and firmware, choose the duration, maximum acceptable sampling gap, workload, power and environmental conditions, and the set of required and reference channels. A counter needs a documented event definition and counter generation (epoch); an instantaneous gauge needs its physical unit. The protocol uses integer nanoseconds and integer readings in the declared unit. Omit unapproved thresholds instead of substituting defaults. Use a new run ID on a repeat. Keep the selected run registration digest outside the evidence bundle.

A protocol JSON uses schema `simtrail.endurance-protocol/1`. Its fields are those of the [example registration](../examples/endurance/generate.py), except `unit_id`, `firmware`, `run_id`, `qualification` and `collector_config`, which are set when registering the unit. Where approved, the separate qualification descriptor links to original evidence for the measurement method, criterion and three condition monitors. The input-map pin identifies the collector setup used for this run.

```sh
simtrail endurance register --protocol protocol.json --unit-id unit-17 --firmware build-07 \
  --run-id inspection-01 --qualification qualification.json --collector-config inputs.json \
  --evidence-root . --out registration.json
```

## Read the fixture locally

The [release download](https://github.com/karekin/simtrail-robotics/releases/tag/v0.14.0) includes `simtrail-endurance-recorder-v0.14.0.pyz` for a Linux board with Python 3.11+ and its standard library. Run `python3 simtrail-endurance-recorder-v0.14.0.pyz collect ...` or `seal-interrupted ...` with the same recorder options. Registration, replay and archiving run on the workstation.

The local collector reads files. The robot workload, instruments and independent condition monitor are run by the fixture operator under its approved procedure. The command does not start the robot, enable power, stress a CPU, generate traffic or set motor goals. For real hardware it runs on a Linux station, reads that host's boot ID and uses `CLOCK_BOOTTIME`. All live-feed timestamps must share that clock. For an importer running elsewhere, supply a properly registered CSV or JSONL acquisition with its own clock evidence.

An input map specifies an atomically updated live monitor file, the maximum allowed age of its update and the source for every channel. Paths in `live_ref` are resolved relative to the input map. For hardware collection omit `synthetic_boot_id`; that field is used only for explicitly synthetic fixture runs. The following is an illustrative hardware map:

```json
{
  "schema": "simtrail.endurance-inputs/1",
  "live_ref": "/run/my-fixture/observations.json",
  "max_feed_age_ns": 1000000000,
  "channels": {
    "stall-events": {"reader": "live_feed"},
    "board-temp": {"reader": "linux_thermal_zone", "path": "/sys/class/thermal/thermal_zone0/temp"}
  }
}
```

The monitor publishes a fresh JSON object with `schema: simtrail.endurance-live/1`, `unit_id`, `run_id`, `boot_id`, the registered `clock_id`, `t_ns`, `dropped_total`, `conditions` and `channels`. Conditions carry the **observed** workload, power and environment IDs, not default values copied from the test request. For a feed channel return `{"valid": true, "value": 13, "epoch": "encoder-epoch-1"}` only if the qualified monitor actually observed that value. A gauge uses a null epoch. Missing or stale feed data is recorded as unknown; it cannot establish an event-free window.

Two optional native readers capture Linux sysfs values. A `linux_thermal_zone` channel uses quantity `temperature` and unit `mdegC`. A `linux_carrier_down` channel uses quantity `carrier_down_transitions`, unit `count` and the selected interface's `carrier_down_count` attribute. Its epoch includes the boot ID and interface index. Check the actual interface, sensor and their semantics on the fixture. Carrier loss, missing pings, loss of Wi-Fi association and lack of Internet service are different observations. Low sampled CPU frequency alone does not establish thermal throttling. [Linux thermal-zone attributes](https://www.kernel.org/doc/html/latest/driver-api/thermal/sysfs-api.html) · [Network device counters](https://docs.kernel.org/5.15/networking/kapi.html) · [CPU frequency policy attributes](https://docs.kernel.org/admin-guide/pm/cpufreq.html)

```sh
simtrail endurance preflight --registration registration.json --expect-registration-sha256 "$REG_SHA256" \
  --inputs inputs.json --evidence-root . --period-ms "$APPROVED_POLL_MS"
simtrail endurance collect --registration registration.json --expect-registration-sha256 "$REG_SHA256" \
  --inputs inputs.json --evidence-root . --period-ms "$APPROVED_POLL_MS" --out inspection-01
```

The one-read preflight reports missing monitors and mismatched workload, power or environment identities before you spend time on a long run. It does not operate the robot or create an endurance result.

The pinned collector input map records which local measurement sources were selected. Retain its original path and bytes. Hardware approval relies on a registered collector setup plus the qualification records. An input-map hash proves which mapping was used, not which physical sensor a person installed.

The new directory contains the start record, an append-only JSONL stream flushed after each observation, and a close record with the raw file digest. Polls that were skipped are counted. The collector retains actual sample times and does not backfill an empty interval. Ctrl-C records an incomplete close and a stop reason. A partial file sealed after a terminated process cannot establish the planned test duration. If the process was killed, first make sure the recorder has stopped, then run `simtrail endurance seal-interrupted inspection-01 --evidence-root .`. Recovery retains the surviving raw bytes and cannot supply missing finish evidence.

## Recheck or archive

```sh
simtrail endurance evaluate --registration registration.json --acquisition inspection-01/acquisition.json \
  --evidence-root . --format html --out inspection-01-report.html --index-out inspection-01-index.json
simtrail endurance station-plan --registration registration.json --out endurance-station.json
simtrail endurance receive --registration registration.json --acquisition inspection-01/acquisition.json \
  --station-plan endurance-station.json --evidence-root . --out station-capture.json
simtrail intake run station-capture.json --plan endurance-station.json --evidence-root . --db ../quality.sqlite3
```

Keep the registration, qualification records, collector setup, start/close and raw data. The assembled station capture refers to an immutable index. Use `intake retest` with a new run, fresh evidence and the same policy to compare the unit after a repair. Review the station finding as part of the [unit dossier](assembly-dossier.md). A successful `evaluate` command means the report was generated; inspect the report status.

A cumulative counter can start above zero. The change across verified samples establishes a lower bound on events observed in the window. A rise between two reliable samples locates events between those sample times; the individual event times may be unknown. Missing samples, a change in boot/epoch, unverified methods, or no independent workload observations restrict what the report can conclude. A known violation still deserves attention when another portion of the test is missing. A sampled gauge reports its observed minimum and maximum, subject to the sensor's scope, precision and time resolution.

## Import a recorder export

An external recorder can produce an append-only JSONL or CSV stream. Record a separate start receipt at acquisition, retain the raw bytes, and write the closing receipt when logging stops. All file references use relative paths under the chosen evidence root. The [example generator](../examples/endurance/generate.py) shows complete JSON objects.

| Original | What replay checks |
| --- | --- |
| `simtrail.endurance-start/1` | The exact registration-file SHA-256, run and unit identity, model, firmware, fixture, configuration, clock, recorder boot ID, first sequence number, monotonic start, UTC timestamp and acquisition UUID. For an approved hardware run, the collector's actual configuration digest must match the frozen control file. |
| JSONL or CSV | Every row binds the acquisition UUID and run ID. The stream records sequence numbers, monotonic timestamps in nanoseconds, boot ID, dropped-record counter, observed conditions and actual channel readings. A newline completes each record. |
| `simtrail.endurance-acquisition/1` | The start and raw file references and SHA-256, format, actual final sequence, number of written rows, observed monotonic end, UTC close and completion status. A recovered partial log may leave the unobserved closing values null. |

For CSV use the header `acquisition_id,run_id,seq,t_ns,boot_id,dropped_total,workload_id,power_id,environment_id`, followed by `<id>.valid,<id>.value,<id>.epoch` for every registered channel. Each row spans one line. Use decimal integers for readings and timestamps and `true` or `false` for validity. A gauge leaves its epoch blank. A cumulative counter identifies the generation of the counter so a restart is detectable. An unknown reading remains blank; a measured zero is `0`. JSONL uses nested `conditions` and `channels` objects. Each channel has `valid`, `value` and `epoch`.

Replay reads up to 128 MiB, 250,000 records and one million channel observations per stream. A well-formed line is at most 64 KiB. A malformed or unterminated line breaks continuous coverage; trusted observations elsewhere can still establish a fault. A missing file, changed raw hash or mixed acquisition identities prevents the stream from proving a physical verdict. The report retains the recorded close time separately. Cross-run ordering can use the UTC end only when the actual first and final samples, recorder boot and monotonic duration corroborate the recorded UTC interval.

A historical import can preserve readings, timestamps and source hashes. Start receipts, sensor wiring and instrument qualification each need evidence from the original acquisition. Mark missing facts as unknown.
