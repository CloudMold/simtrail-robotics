# Capturing held servo positions from an Open Duck Mini V2

This optional adapter reads the encoder position on an STS3215 bus. Use it to collect one missing piece of a first-boot inspection: did the encoder track three independently established, stationary joint poses? The report keeps unmeasured IMU and foot-switch checks inconclusive. The station can collect those channels separately in the same inspection session.

## What the station needs

- A supported, powered Open Duck Mini V2 servo bus, using the upstream motor IDs, 1 Mbaud, a local no-echo half-duplex USB adapter and single-turn encoders. Stop other bus controllers. The capture routine preserves the servo's existing torque state. Use a supported fixture and a mechanically free, safely supported limb that an operator can position without forcing an energized joint.
- Independent fixture marks or an angle gauge for the neutral, +12° and −12° reference poses. Check the fixture's neutral and positive sign for each supported joint before using the recipe. The station-specific reference maps raw encoder ticks to the fixture's coordinate frame. Learning that reference from the very unit being tested can hide a mounting or calibration error.
- The unit identifier, hardware revision and firmware identity supplied by the operator. Reading an encoder cannot attest to these identities or measure the absolute angle of an output link.

Create a local `station.json` for the subset of joints that have a qualified fixture. The numbers and identifiers here illustrate the file format. Replace them with measured station values.

```json
{
  "schema": "simtrail.sts3215-fixture/1",
  "fixture_id": "example-knee-jig",
  "fixture_revision": "r1",
  "reference_id": "example-independent-calibration-record",
  "joints": {
    "left_knee": {"bus_id": 23, "zero_tick": 2048, "sign": 1}
  }
}
```

For this fixture convention, one revolution spans 4,096 counts. SimTrail computes the shortest signed angular difference from the independently calibrated zero tick, then applies the joint sign. Captures are intended for small movements near the fixture reference. The adapter rejects multi-turn or negative register values. It checks all logical joint names and bus IDs against the [pinned upstream wiring map](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/mini_bdx_runtime/mini_bdx_runtime/rustypot_position_hwi.py).

## Capture, decode, evaluate

From an installed source checkout, set `PORT` to the actual local serial device selected by the operator.

```sh
uv run --extra hardware python -m simtrail.intake_capture capture \
  --port "$PORT" --station station.json --unit-id DUCK-17 \
  --firmware my-tested-fw --hardware-revision my-v2-revision \
  --joint left_knee --out wire.json
uv run python -m simtrail.intake_capture decode wire.json --out capture.json
uv run simtrail intake evaluate capture.json
```

The live command prompts before each pose. Type `HELD` only after the fixture independently establishes the requested mechanical pose. The adapter then takes five position readings nominally 80 ms apart, on the same monotonic clock. It sends only unicast READ (opcode 2) for two bytes starting at address 56. The responder ID, status, checksum and single-turn range must all match. A missing or invalid packet invalidates that pose window. On an unapplied fixture pose, cancel the attempt. Use new output paths.

Offline decoding needs no USB device or serial dependency. The original wire JSON retains the requests, replies, pose confirmations, run ID and station map. Decoding preserves the declared source and elapsed timestamps. A SHA-256 digest of the complete station map is appended to the fixture revision in the normalized observation. Changing the mapping therefore changes the comparison identity. Fixture confirmations and raw recordings are operator evidence, without hardware-backed signatures. Complete the other required channels with their own independent references before interpreting a whole-unit result.

## Compatibility and verification

Register 56/57 is the vendor's little-endian present-position word. A flagged device status, truncated reply, checksum mismatch or wrong ID yields missing evidence rather than an angle. The supported envelope assumes a correctly addressed single servo for each configured ID. Two physical servos sharing an ID can sometimes answer indistinguishably; the adapter cannot certify unique wiring. [Vendor register table](https://github.com/ftservo/FTServo_Python/blob/9e6e342f6011dc727ba7144fc835bca5357b3ca9/scservo_sdk/sms_sts.py) · [Vendor packet protocol](https://github.com/ftservo/FTServo_Python/blob/9e6e342f6011dc727ba7144fc835bca5357b3ca9/scservo_sdk/protocol_packet_handler.py) · [Open Duck startup checks](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/checklist.md)

```sh
uv run --extra dev --extra hardware python -m pytest -q tests/test_intake_capture.py
```

The tests decode generated status packets and use a POSIX virtual serial line for a pyserial transport check. The fixture example is synthetic. No physical STS3215, USB/TTL adapter, load, IMU or foot switch was qualified by these tests. Verify adapter polarity, bus timing, fixture measurements and frame conventions on representative hardware before operating a factory pilot.
