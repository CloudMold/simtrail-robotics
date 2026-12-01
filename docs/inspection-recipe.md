# Open Duck first-boot capture recipe

The inspection evaluator accepts normalized, local observations for one 14-actuator Open Duck Mini V2 on a fixture. It runs without a robot connection. Its three checks follow the upstream bring-up checklist: joint positions and offsets, IMU orientation, and foot switches. The logical joint names follow the pinned simulation model's actuator map. Manufacturer-approved mechanical tolerances, raw servo IDs, mounting offsets and station capability must be established independently for each real hardware revision. The values in this document are pilot software settings. [Open Duck checklist](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/v2/checklist.md) · [Pinned model](https://github.com/apirrone/Open_Duck_Playground/blob/b9be205ac64488c23504ca42e5ec790337adeec3/playground/open_duck_mini_v2/xmls/open_duck_mini_v2_backlash.xml)

## Inputs and provenance

The required envelope fields are:

| Field | Meaning |
| --- | --- |
| `schema`, `profile` | `simtrail.inspection-input/1`, `open-duck-mini-v2-fixture/1`. Selecting this profile declares that the exporter implements the units, directions and polarity below. |
| `unit_id`, `run_id`, `firmware`, `fixture_id` | A unit identifier, unique capture identifier, firmware revision and independently identified fixture. A pseudonymous unit identifier is sufficient. |
| `source`, `hardware_revision`, `fixture_revision` | Source is `synthetic` or `hardware`. Supply both revisions for a real unit. They are operator/exporter declarations. Missing hardware identity or fixture revision prevents a passing hardware verdict. |
| `recorded_at`, `duration_ms` | ISO timestamp with timezone and a positive integer capture duration up to four hours. Sample timestamps use one monotonic, elapsed millisecond clock within the run. |
| `joints`, `imu`, `feet` | Objects keyed by the fixture stages below. Absent stages count as insufficient evidence. |

Every stage is a settled observation window. This example is the `joints.right_knee.positive` window from a fictional capture:

```json
{
  "run_id": "example-002",
  "fixture_confirmed": true,
  "start_ms": 4200,
  "end_ms": 4400,
  "samples": [[4200,12.1],[4250,12.0],[4300,12.1],[4350,12.0],[4400,12.0]]
}
```

Use the same `run_id` as the envelope. Confirm each stage from a physical reference or deliberately labeled synthetic fixture. A software command, prior offset table or the encoder under test cannot establish its own mechanical zero. Reposition the fixture, allow motion/contact bounce to settle, and only then record the window. Record only safe small movements of a supported, restrained unit, following the hardware manufacturer's instructions. The evaluator emits no motion commands.

Each 200–2,000 ms window must contain at least three strictly increasing samples in that window. The first and last samples must be within 50 ms of their respective edges. Adjacent samples may be at most 150 ms apart. The window must lie within the capture's duration. Different poses of any one joint, different IMU poses, or different switch states cannot share overlapping time intervals. Independent channels may sample concurrently where the physical fixture allows it. These checks detect gaps, foreign run IDs, and stale timestamps within a capture. A saved historical capture can be evaluated repeatedly.

## Measured channels

**Joints.** For each of the 14 named joints, supply `zero`, `positive`, `negative`. At independent mechanical marks of 0°, +12°, −12°, record normalized encoder angles in **degrees** in the model joint frame. The sample span inside each pose must be ≤2°. Both the mean angle at each mark and the directed displacement from the center mark must be within 3° of their references. The result identifies a reversed direction, insufficient or excess local travel, a zero offset, or an inaccurate individual pose. These three marks exercise a small local range; they do not certify end stops, torque, backlash or load performance. A revision whose fixture cannot safely support these poses requires a different qualified recipe.

The expected channels are `left_hip_yaw`, `left_hip_roll`, `left_hip_pitch`, `left_knee`, `left_ankle`, `neck_pitch`, `head_pitch`, `head_yaw`, `head_roll`, `right_hip_yaw`, `right_hip_roll`, `right_hip_pitch`, `right_knee` and `right_ankle`. The encoder adapter must independently map the unit's bus addresses and signs. The list order does not assign numeric servo IDs.

**IMU.** Supply stationary, three-axis proper acceleration in m/s² in the declared robot frame (+X forward, +Y left, +Z up), after the normal mounting transform. Preserve the stationary accelerometer response to gravity. Gravity-removed “linear acceleration”, a quaternion from the same IMU, unconverted raw counts or the simulator's true attitude cannot establish this measurement. Independently pose the unit with +Z pointing straight up (`level`), +X straight up (`nose_up`) and +Y straight up (`left_up`). The reference vectors in the robot frame are respectively `[0,0,9.81]`, `[9.81,0,0]`, `[0,9.81,0]`. Mean magnitude must be within 0.75 m/s² of 9.81; every sample must be within 0.6 m/s² of its mean vector. Outside these evidence bounds the direction test is inconclusive. A stable mean direction deviating by more than 10° fails. The nonparallel poses expose a mounting rotation hidden by a level-only check. The test does not measure absolute world heading or gyro dynamics.

**Feet.** Each sample is exactly two JSON booleans in left/right order, normalized to `true = contact` using the unit's documented input polarity. Exercise free, left-only, right-only and both-contact states. Expected pairs are `[false,false]`, `[true,false]`, `[false,true]` and `[true,true]`. A steady, mismatched window fails. A changing window is inconclusive and needs a new, settled capture. A single mismatched state does not by itself distinguish swapped wiring, a stuck input, an incorrect polarity conversion or fixture misloading.

## Results

`evaluate(capture)` returns `simtrail.inspection-report/1`. Each row includes a stable check ID, verdict, evidence, expected and measured values, reason and suggested action. On valid measurements one row is produced for each joint, IMU pose and switch state. Check counts are counts of evidence rows, not counts of physical defects. If any row fails, the overall result is FAIL; remaining incomplete rows are preserved. Otherwise any INCONCLUSIVE prevents PASS. A passing record therefore requires all 21 observations to pass and no identity or channel warnings.

The report carries SHA-256 of the canonical input JSON and the pilot recipe. They detect content changes and do not authenticate the fixture, operator, physical unit or source declaration. The same library provides `recipe()` and `JOINT_NAMES` for local adapters. [Evaluator and active thresholds](../simtrail/inspection.py)
