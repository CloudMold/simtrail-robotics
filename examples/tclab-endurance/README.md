# What disappears when a temperature logger misses seven samples?

APMonitor publishes a two-heater laboratory experiment spanning **600.573 seconds**. Temperature 1 reaches **53.96 °C**. Remove seven readings around that peak and both the start and end timestamps still match the original. The highest remaining reading falls to **53.74 °C**. The endurance evaluator catches the **24.007-second gap**.

## Reproduce the three cases

Run from the repository root. By default the script downloads one pinned 25,186-byte file from the publisher. It verifies its size and SHA-256 before reading any measurements. The new output directory contains the untouched source, provenance, per-case inputs and full reports. It also checks the production evaluator's extrema, timestamps, dropout flags and evidence disposition against independent arithmetic on the selected CSV rows.

```sh
uv run --locked python examples/tclab-endurance/replay.py --out /tmp/tclab-replay

# Replay the identical local input with networking disabled in the example.
uv run --locked python examples/tclab-endurance/replay.py \
  --input /tmp/tclab-replay/source.txt --out /tmp/tclab-offline
```

| Case | Samples | Time from first to last sample | Longest adjacent interval | T1 peak | T2 peak | Production evaluator |
|---|---:|---:|---:|---:|---:|---|
| Publisher's CSV | 201 | 600.573 s | 3.205 s | 53.96 °C | 38.69 °C | Records both peaks. No adjacent interval exceeds the 4 s review limit. |
| Remove source indices 160–166 | 194 | 600.573 s | 24.007 s | 53.74 °C | 38.69 °C | Detects a sample interval above the limit and a break in the source-row indices. |
| Keep source indices 0–100 | 101 | 300.225 s | 3.048 s | 51.32 °C | 34.88 °C | Detects the missing end sample. The unobserved tail relative to the original is 300.348 s. |

Indices start at zero and exclude the header. The middle gap goes from 477.520755291 to 501.527800083 s. The original T1 peak lies inside it, at 492.523427486 s. The last two cases are deliberate data-removal experiments. Neither represents a fault reported by the original lab. All cases retain their observed raw extrema; their **endurance and physical decisions remain INCONCLUSIVE**.

## Source and measurement limits

The source is APMonitor's Temperature Control Lab repository, frozen at commit `f36e65a70dd7122d1829883899e40e56bf6c4279`. SHA-256 of the original CSV is `60d009e96a592c3379cf2808cc06180ff517fd28b133eea9edf7038ce2d76b01`. The publisher places the project under Apache License 2.0. No upstream data or acquisition code is bundled in this repository; the example only reads the published file. [Publisher's CSV](https://github.com/APMonitor/arduino/blob/f36e65a70dd7122d1829883899e40e56bf6c4279/2_Regression/2nd_order_MIMO/GEKKO/data.txt) · [License](https://github.com/APMonitor/arduino/blob/f36e65a70dd7122d1829883899e40e56bf6c4279/LICENSE)

The lab documents an Arduino-mounted heater board with USB readout. Its fitting program takes `Temperature 1` and `Temperature 2` from this exact CSV as measured temperatures. Its acquisition example reads T1/T2 in degrees Celsius, records elapsed host `time.time()` seconds and sends heater commands Q1/Q2 as percentages. The acquisition example was added after the CSV and its initial heater command differs from the file. We can verify the publisher's measurement description and original bytes; the exact acquisition script version, physical specimen, clock calibration and sensor calibration are unknown. [Instrument](https://github.com/APMonitor/arduino/blob/f36e65a70dd7122d1829883899e40e56bf6c4279/README.md) · [Original publication commit](https://github.com/APMonitor/arduino/commit/f7972e1914bcfc24998c2e06cb4ca0d337def250) · [Acquisition example](https://github.com/APMonitor/arduino/blob/f36e65a70dd7122d1829883899e40e56bf6c4279/2_Regression/2nd_order_MIMO/GEKKO/generate_data.py) · [Publisher's fit](https://github.com/APMonitor/arduino/blob/f36e65a70dd7122d1829883899e40e56bf6c4279/2_Regression/2nd_order_MIMO/GEKKO/tclab_2nd_order_linear.py)

| CSV columns | How the replay uses them |
|---|---|
| `Time (sec)` | Elapsed seconds converted to integer nanoseconds using decimal round-to-nearest, ties-to-even. The increasing row times provide an archive time axis. No hardware monotonic clock is attested. |
| `Heater 1`, `Heater 2` | Published command percentages. Preserved in the source file; no power or operating-condition qualification is inferred. |
| `Temperature 1`, `Temperature 2` | Two observed gauges, rounded to the nearest integer millidegree Celsius. No temperature limit is approved in this example. |

The review span is chosen retrospectively from the original file's first and last timestamps and held fixed in all three cases. The 4-second gap budget is an analytical choice for the source's nominal 3-second cadence. The original uses the hardware source category only to identify the publisher-reported measurements; generated local run IDs and row indices describe the import. Device identity, firmware, boot ID, drop counter, workload confirmation and end receipt are unknown. This leaves **zero independently qualified duration** even in the intact file. In the report, the longest unverified interval can therefore be the entire window; the “longest adjacent interval” in the table compares only consecutive timestamps actually present.

The archive supplies no CPU throttling counter, wireless outage/reconnection history, servo event counter or robot operating conditions. Its 10-minute temperature trace cannot substantiate a two-hour robot endurance result.
