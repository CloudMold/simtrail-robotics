# SimTrail Robotics · Find the fault. Retest the repair.

**A part passed after rework. The next inspection on the same serial measured 32.23 and 32.26 mm against a 32.10 mm limit. Which record will your reviewer see?**

SimTrail reopens the local station records and original evidence for one robot. Its review sheet shows the latest finding, the repair history, whether the tested pieces were installed, and who needs to resolve each open item. Try the synthetic two-station example with no installation.

[**Open the current unit review →**](https://karekin.github.io/simtrail-robotics/dossier/english.html) · [Reproduce all seven cases](examples/assembly-review/README.md) · [Use your own checks](docs/assembly-dossier.md) · [中文](docs/README.zh-CN.md)

## First power-on for a robot duck

**Your robot duck is assembled. Is the right knee really at zero, is the IMU facing the right way, and do both foot switches respond?** SimTrail turns those three questions into a serial-numbered inspection card with expected readings, observed values, actions to try and a comparable retest.

[**Open the first-boot card →**](https://karekin.github.io/simtrail-robotics/checkup/) · [中文](docs/README.zh-CN.md) · [Bench and factory pilot guide](docs/first-boot-pilot.md) · [Blank capture form](simtrail/web/checkup/template.json)

Try the fictional unit **DUCK-DEMO-002**. Its right knee reads **+8.01°** at the independent neutral reference. Two IMU poses and two switch states also fail. Open its retest: all five findings cleared, with the other 16 checks still passing. A separate incomplete example shows how the station handles a missing pose instead of assuming it passed. The samples validate the software workflow; no physical production performance is claimed.

**For a builder**, the card explains what to check next. **For support**, raw evidence, firmware, jig and immutable retest links live in one local SQLite history. **For a manufacturer**, first-pass results can be compared with existing manual inspection in shadow mode before the station has authority to release units. The pilot recipe covers static joint position and signed travel, accelerometer orientation and switch states. Dynamic load, endurance and functional safety need their own validation. [Origin of the checklist](https://github.com/apirrone/Open_Duck_Mini_Runtime/blob/1d6ccf61859c3ff3f06a2d26e1456ad1404cdbce/checklist.md) · [Measurement contract](docs/inspection-recipe.md)

```sh
git clone https://github.com/karekin/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 simtrail serve
```

Open **http://127.0.0.1:8765/checkup/**. A compatible station can use a read-only position acquisition path and supply independently posed IMU and switch evidence. The public viewer contains synthetic sample units. [Read-only capture](docs/inspection-capture.md) · [Save, retest and review a batch](docs/first-boot-pilot.md)

## Put your own robot on the bench

A first inspection shows a dial **2.4° off center**. After adjustment, can you show that the dial recovered and the switch still works? Try both runs in the local station. Each finding links to the measured values, the selected rule and the archived run. This example has two fictional checks. Your own plan sets the applicable revision, fixture and limits.

```sh
uv run --locked --python 3.11 simtrail serve --plan examples/private-station/plan.json --evidence-root examples/private-station/evidence --ledger .local-station/demo.sqlite3
```

Open **http://127.0.0.1:8765/station/** and load `examples/private-station/before.json` for the initial inspection. Load `after.json` for the retest. Missing readings stay visible. Your private plans, traces and serial histories remain on the local workstation. [Station walkthrough](docs/local-station.md) · [Write a plan](docs/quality-plan.md) · [Audit a binary STL](docs/quality-mesh.md) · [Replay timing evidence](docs/quality-timing.md)

### Does a well-formed call mean the model understood the task?

Replay three published model answers for small math tools. Changing the factorial argument from integer 5 to integer 6 still passes the argument schema; changing it to the string "5" fails. A software release needs its own frozen questions, complete raw evidence and deployment identity. [Published-answer replay](examples/bfcl-tool-contract/README.md) · [Inspect a six-question example](https://karekin.github.io/simtrail-robotics/tool-contract/) · [Run a release assessment](docs/tool-contract.md)

### Did the endurance run stay under observation?

The start and end timestamps match, yet one log is missing the hottest part of the cycle. In a published thermal-bench file, removing seven readings changes the observed peak from 53.96 to 53.74 °C and exposes a 24-second gap. Try that replay, then compare cumulative event counts on a registered operating window. [Replay the published measurements](examples/tclab-endurance/README.md) · [Explore coverage and events](https://karekin.github.io/simtrail-robotics/endurance/) · [Use a local collector](docs/endurance.md)

### Are these the right actuators, and will their addresses collide?

An XL330-M077-T and an XL330-M288-T look similar. An isolated read identifies model **1190** or **1200**. Even two correctly received pieces can share the same primary address when assigned to one link. Try the two-piece example to see where a receiving pass becomes a wiring-plan conflict. [Open the read-only example](https://karekin.github.io/simtrail-robotics/servo/) · [Use a receiving fixture](docs/servo-receiving.md)

### Same mass, different support margin

Two fictional assemblies both measure **720 g**. A shifted load moves the horizontal resultant and cuts the nominal foot-contact margin from **17 to 7 mm**. The receipt shows all support readings, independent placements and uncertainty intervals. A separate replay compares 6,000 published force-plate frames with their original center-of-pressure coordinates. An operator can enter readings offline, save a partial session or import a scale CSV and replay the original export. [Inspect the two cases](https://karekin.github.io/simtrail-robotics/static-weighing/) · [Weigh an assembly](docs/static-weighing.md)

### Check the printed part before plugging it in

A left bracket and its mirrored right mate can have exactly the same width. Open the three-view drawing to check the part orientation, then look at the two independent caliper readings. The fictional left bracket measures **32.21 and 32.24 mm** against a **31.90–32.10 mm** band. After correction the same piece measures **32.01 and 32.02 mm**. Missing tolerances stay on the receipt alongside the raw readings. [Inspect the drawing](https://karekin.github.io/simtrail-robotics/dimensions/) · [Measure a gap at a named height](https://karekin.github.io/simtrail-robotics/mesh-section/) · [See the failed receipt](https://karekin.github.io/simtrail-robotics/dimensions/receiving-report.html) · [Run a receiving station](docs/dimensional-receiving.md)

### Why did deleting an empty triangle open the mesh?

A zero-area triangle can sit on a seam between one long edge and two short edges. Deleting it leaves open edges. SimTrail can split its neighbor at the existing vertex, write a separate candidate and verify the exact edit against the original. [See the faces change](https://karekin.github.io/simtrail-robotics/mesh-repair/) · [Reproduce the repair](docs/quality-mesh.md)

### Would two inspectors agree?

Give two people the same recorded movement in separate blind sessions. If both pick the same frame, the true onset can still lie between frames. SimTrail shows the possible timing interval, each reader’s repeat difference, and clips where one reader passes the event and another fails it. [Mark a fictional clip in your browser](https://karekin.github.io/simtrail-robotics/readers/) · [Compare the four simulated readings](https://karekin.github.io/simtrail-robotics/readers/example-report.html) · [Run an offline reader study](docs/reader-study.md)

### Can the whole batch meet its deadline?

Twenty clips, two readers, two rounds: 80 readings still represent 20 trials. In the fictional optical shutter example, P90 falls inside the limit while the P95 interval crosses it. Remove one required trial and the station shows 19/20 with no percentile score. [Open the batch report](https://karekin.github.io/simtrail-robotics/readers/batch.html) · [Register and replay a batch](docs/reader-batch.md)

## Robot Duck Detective

**A robot duck stumbles. Is its balance sensor late, are its motors slow, or is the floor slippery? You get three experiments before you have to answer.**

[**Open a blind case →**](https://karekin.github.io/simtrail-robotics/detective/) · [中文](docs/README.zh-CN.md) · [Protocol and reproduction](docs/fault-investigation.md) · [Race the duck](https://karekin.github.io/simtrail-robotics/duck/)

SimTrail runs a frozen public walking policy in MuJoCo, privately injects a fault for each trial, and lets a diagnosis algorithm choose which movement to try next. A movement reveals ten signal summaries from sensors and issued commands. Evidence can support a fault, a healthy diagnosis, or an abstention. After the verdict, the viewer reveals the injected settings. Every published observation can be regenerated from public inputs.

**One surprising result:** on 32 held-out healthy or single-fault cases, active probing identified 22 correctly, made one error and abstained nine times. The best fixed sequence chosen on a separate development set identified 23 correctly with no errors. Active selection used slightly fewer probes (2.31 vs 2.41 per case). All eight IMU delays were identified, but only one of eight low-friction cases was identified. We then changed the physical probe: shifting weight and measuring relative foot separation raised traction detection from 4/8 to 8/8 on a fresh set, while overall correct diagnoses stayed at 25/32. [Read the three-arm follow-up](docs/slip-study.md). [Compare the strategies](docs/fault-investigation.md) · [Download the captured signals](simtrail/web/detective/observations.json)

The next test asks whether a diagnosis helps the robot walk. On new eight-second tasks we leave the hidden fault in place and try the previously frozen inertial observer only when the diagnosis selects it. A shadow control measures what would happen if every robot got the same patch. A second adapter runs the same diagnostic software on a simulated Go2 after body-specific calibration. [Repair evidence](simtrail/web/detective/repairs.json) · [Go2 transfer test](docs/go2-diagnosis-transfer.md)

[![The same weight shift on two surfaces. Foot spacing reconstructed from encoders changes faster on the lower-friction floor during this trial.](docs/images/duck-footing.png)](docs/slip-study.md)

## The controller under investigation

The earlier sprint experiment measures how the frozen compensation changes the duck's walking performance. [Open the one-metre sprint](https://karekin.github.io/simtrail-robotics/duck/) · [Run it on CPU](#quick-start)

[![Measured robot duck sprint on a shared ruler. The enhanced controller reaches one metre at 6.32 s. The original falls at 5 s.](docs/images/duck-speed.gif)](https://karekin.github.io/simtrail-robotics/duck/)

Give Open Duck Mini V2 a **0.15 m/s** forward command. At five simulated seconds the original controller falls after travelling **0.506 m**. At that same instant the enhanced duck has covered **0.784 m**. It reaches one metre at **6.32 s** and finishes eight seconds at **1.279 m**.

| Measured on the same clock | Original | Enhanced |
| --- | ---: | ---: |
| First 10 cm from the start request | 0.88 s | **0.82 s** |
| Forward displacement at 5 s | 0.506 m | **0.784 m** |
| First metre | Fell before the gate | **6.32 s** |

## How it gains speed

Both ducks use the same public neural gait, motor limits, ground and delayed gyro and accelerometer readings. SimTrail learns a small **inertial observer** from 1,200 samples of public-input simulation: joint encoders, earlier motor actions, foot contacts and gait phase help estimate what the balance sensors would read now. At runtime the enhanced controller blends that estimate with the delayed reading. At launch it briefly asks the gait for extra speed. During a later gear change it sends the new target directly. The sensor delay stays in place. [Controller](simtrail/duck_fast.py) · [Experiment design, training and limits](docs/duck-speed.md)

**Does it work away from the headline run?** Across twelve held-out speed/delay pairs, the enhanced duck finished eight seconds in **10/12**, up from **4/12**. It reached 10 cm earlier in eleven pairs and tied once. Both controllers still fell at 0.21 m/s with 160 or 180 ms lag. In the two held-out mid-walk acceleration tests the enhanced duck finished both runs, with one measured response 80 ms earlier and one 20 ms later. Start-up and mid-walk response are scored separately. These results come from one simulated body and surface.

## Quick start

The [public lab](https://karekin.github.io/simtrail-robotics/detective/) works in a browser. To check the diagnoses locally with Git and [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
git clone https://github.com/karekin/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 python -m simtrail.fault_bench --from-observations simtrail/web/detective/observations.json --verify simtrail/web/detective/benchmark.json
```

To regenerate the physical observations as well, omit `--from-observations …` and add `--extra duck` to `uv run`. The first run fetches pinned public robot assets. To independently reproduce the sprint use `uv run --locked --python 3.11 --extra duck python -m simtrail.duck_race --verify`. [Full commands, blind protocol and intervention tests](docs/fault-investigation.md#reproduce)

## Explore and contribute

- [Eight-frame delay experiment](https://karekin.github.io/simtrail-robotics/duck/delay.html) · Isolate the effect of changing sensor delay using the original gait.
- [Navigation regression report](https://karekin.github.io/simtrail-robotics/regression/) · Compare revisions on the same simulated mission.
- [Contributing](docs/CONTRIBUTING.md) · Share the input revision, user command, delay and full timing record with a new challenge. [Issues](https://github.com/karekin/simtrail-robotics/issues) · [Releases](https://github.com/karekin/simtrail-robotics/releases)

SimTrail code and original telemetry illustrations use **Apache-2.0**. Open Duck Mini and the upstream walking policy are the work of Antoine Pirrone and contributors. Upstream physics and policy files are fetched separately and retain their own terms. [License](LICENSE) · [Notices](NOTICE) · [Asset sources](docs/duck-delay.md#public-inputs)
