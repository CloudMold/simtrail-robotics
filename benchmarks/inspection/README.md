# Open Duck first-boot fixture recordings

These are four fictional, deterministic acquisition records. They test a software evaluator and repair workflow. No real duck, factory, serial number, measured production tolerance or hardware yield is represented.

[Four raw records](../../simtrail/web/checkup/samples/) · [Known outcomes](expected.json) · [Generator](../../simtrail/inspection_fixture.py)

| Input | What the generator injected | Expected result |
| --- | --- | --- |
| healthy | Fourteen correctly aligned logical joint coordinates, three known fixture orientations, two independent foot switches | PASS |
| faulty | A +8° offset throughout the right knee measurements, an IMU rotated 180° around +X, a right foot switch stuck active | FAIL on one joint, two IMU poses and two foot states |
| repaired | Separate acquisition for the same unit, firmware and fixture, with the three injected defects removed and a different measurement variation | PASS on repeat inspection |
| incomplete | The positive knee movement carries a different run ID; one IMU pose is absent; the both-feet reference was not confirmed | INCONCLUSIVE |

The checker receives only the raw input JSON. A failed pose or switch combination names a failed check and its measured symptom. Several checks may refer to the same underlying defect. Outside generated cases, observations by themselves need not identify a unique cause.

## Provenance and units

- The public [Open Duck Mini Runtime pre-policy checklist](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/checklist.md) names joint positions/offsets, IMU orientation and feet switches.
- The 14 logical joint names come from the [pinned public Open Duck Mini V2 model](https://github.com/apirrone/Open_Duck_Playground/blob/b9be205ac64488c23504ca42e5ec790337adeec3/playground/open_duck_mini_v2/xmls/open_duck_mini_v2_backlash.xml). The fixture reuses their names; the upstream model XML and meshes are not included. Servo bus IDs, firmware labels and hardware pass tolerances need device-specific verification. The pinned model's actuator order is not evidence of any particular bus wiring.
- Each JSON timestamp in a sample is elapsed acquisition time in milliseconds. Joint readings are logical degrees; IMU readings are static proper acceleration in body coordinates, m/s² (+X forward, +Y left, +Z up). The nose-up and left-up poses are fixture positions in which +X or +Y respectively points straight upwards. Foot pairs are [left, right], where true means engaged.
- The profile uses fixture landmarks at zero and ±12 logical degrees. Every window records five separate readouts over 200 ms. The expected physical reference must be independent of the encoder or commanded target. These illustrative values describe a software exercise, not an approved movement or acceptance recipe for a physical robot.

## Replace synthetic data with real measurements

A local adapter or a technician can fill the same raw-input fields from read-only encoder positions, IMU readings and foot-switch states, a known fixture reference confirmed by the operator, firmware and unit identity, and capture-local timestamps/run IDs. Record a fresh window after each change; omit unavailable channels so the evaluator can request more evidence. A hardware record is meaningful only when both sensor and fixture mappings for that unit are known. The factory must map native ticks and board axes into the documented coordinates, record hardware and fixture revisions, and establish acceptance bands with known-good and known-defect physical units before using the station for release. Static gravity checks verify observable axis mapping across the named poses; they do not characterize gyroscope bias or dynamic latency. The generator sends no commands to a robot.

To regenerate into a new directory and compare with the published samples:

```sh
out=$(mktemp -d)
uv run python -m simtrail.inspection_fixture --out "$out/samples"
diff -r "$out/samples" simtrail/web/checkup/samples
```

## Single-session station adapter

The [read-only callback example](../../examples/duck_checkup_sensors.py) runs serial position reads and then all IMU and foot checks using one UUID, unit identity, revisioned station map and monotonic clock. A vendor process supplies a genuinely fresh acquisition timestamp, monotonically increasing source frame sequence and the appropriate physical quantity for each callback. It returns the raw serial wire trace and the completed capture for archiving. Supply verified `imu_reference_id` and `feet_reference_id` in the station map so changing a sensor mapping also changes the fixture revision digest used for retest compatibility. Swapping sensors, USB ports or the unit mid-session invalidates the operator's identity and fixture declarations.

The upstream [IMU reader](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/mini_bdx_runtime/mini_bdx_runtime/raw_imu.py#L123-L155) applies an axis offset and can return its last value when no new frame is available. Its [initialization](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/mini_bdx_runtime/mini_bdx_runtime/raw_imu.py#L76-L88) can write stored calibration to the sensor. The example does not instantiate that driver. Ensure units, offsets, board-to-body transform and frame freshness are verified for the station exporter. The upstream [contact reader](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/mini_bdx_runtime/mini_bdx_runtime/feet_contacts.py#L5-L21) uses pull-ups and returns inverted pin levels; confirm actual wiring before assigning left and right. The concrete hardware exporter and independent fixture require local qualification. The published end-to-end callback tests use synthetic transport and sensor packets only.
