# SimTrail Robotics · Race the robot duck

**Same duck. Same walking brain. Same 160 ms sensor lag. Which controller gets it to one metre first?**

[**Watch the sprint →**](https://cloudmold.github.io/simtrail-robotics/duck/) · [中文](docs/README.zh-CN.md) · [Run it on CPU](#quick-start) · [All measurements](https://cloudmold.github.io/simtrail-robotics/duck/fast.json)

[![Measured robot duck sprint on a shared ruler. The enhanced controller reaches one metre at 6.32 s. The original falls at 5 s.](docs/images/duck-speed.gif)](https://cloudmold.github.io/simtrail-robotics/duck/)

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

The [public race](https://cloudmold.github.io/simtrail-robotics/duck/) replays measured poses on a shared race clock. For a fresh CPU run, install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_race --verify --out my-race.json
```

The command downloads and checks pinned public inputs, runs both controllers and compares the result with the published data. No hardware, API key or private logs are required. To reproduce the observer fit, run `uv run --locked --python 3.11 --extra duck python -m simtrail.duck_fast fit --out my-observer.json`.

## Explore and contribute

- [Eight-frame delay experiment](https://cloudmold.github.io/simtrail-robotics/duck/delay.html) · Isolate the effect of changing sensor delay using the original gait.
- [Navigation regression report](https://cloudmold.github.io/simtrail-robotics/regression/) · Compare revisions on the same simulated mission.
- [Contributing](docs/CONTRIBUTING.md) · Share the input revision, user command, delay and full timing record with a new challenge. [Issues](https://github.com/CloudMold/simtrail-robotics/issues) · [Releases](https://github.com/CloudMold/simtrail-robotics/releases)

SimTrail code and original telemetry illustrations use **Apache-2.0**. Open Duck Mini and the upstream walking policy are the work of Antoine Pirrone and contributors. Upstream physics and policy files are fetched separately and retain their own terms. [License](LICENSE) · [Notices](NOTICE) · [Asset sources](docs/duck-delay.md#public-inputs)
