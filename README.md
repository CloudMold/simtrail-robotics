# SimTrail Robotics · The eight-frame duck

**How long can a robot duck stay up when it feels itself tipping eight frames late?**

[**Play the duck challenge →**](https://cloudmold.github.io/simtrail-robotics/duck/) · [中文](docs/README.zh-CN.md) · [Reproduce it on CPU](#quick-start) · [Download the trials](https://cloudmold.github.io/simtrail-robotics/duck/trial.json)

[![Two simulated Open Duck Mini V2s walking side by side using the same learned gait, with fresh and delayed balance feedback.](docs/images/duck-challenge.gif)](https://cloudmold.github.io/simtrail-robotics/duck/)

One Open Duck Mini V2. One public neural walking policy. Both ducks get the same command and start in the same pose. The duck on the left gets fresh gyro and accelerometer readings. The one on the right gets readings from 160 milliseconds ago. At 50 control updates per second, that's eight decisions behind.

At a requested **0.12 m/s**, the first duck travels **81 cm** in eight simulated seconds. Its twin reaches **46 cm** and crosses the fall criterion at **6.02 s**. Now change the speed: at **0.08 m/s**, the delayed duck stays upright for the full eight seconds. Try predicting a pair before revealing the result. The browser animates measured poses from MuJoCo.

## Where the idea came from

An Open Duck builder reported that the published walking policy fell over as soon as they commanded forward motion. The report raises a useful question: what exactly did the policy see? The cause of that builder’s failure remains unconfirmed. SimTrail tests one answerable question about the same public policy: how much does delayed balance feedback change its gait? [Open Duck issue #43](https://github.com/apirrone/Open_Duck_Mini/issues/43) · [The builders’ sim-to-real notes](https://github.com/apirrone/Open_Duck_Mini/blob/v2/docs/sim2real.md)

We borrowed **fault injection** from flight-controller testing: introduce a known error into one signal, keep the other inputs fixed, and measure the response. The duck’s trained policy still drives its 14 joints while MuJoCo computes contacts and motion. Only the gyro and accelerometer histories are delayed. Joint feedback and foot contacts stay current. [PX4’s simulation testing method](https://docs.px4.io/main/en/debug/failure_injection) · [SimTrail experiment protocol](docs/duck-delay.md)

## Try to break the gait

1. Pick a commanded speed and two delays. Predict which duck will stay upright.
2. Reveal the pair, scrub to the first fall, and compare body tilt and forward displacement at the **same simulated time**.
3. Explore all **18 conditions**: three speeds × six delays, with an eight-second window. Download the same data the viewer used, or regenerate it from public sources.

These are deterministic simulation trials. A green cell means the duck stayed above the height limit and within the tilt limit for that window. It can still make very little progress. The slowest zero-delay run moved just **3.6 cm**. The 160 ms result describes these runs, not a hardware limit.

## Quick start

The [public challenge](https://cloudmold.github.io/simtrail-robotics/duck/) needs only a browser. To rerun the experiments with Git and [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_check --out my-duck-trials.json
```

This command downloads the pinned public inputs on first use, verifies their SHA-256 digests, runs the original ONNX policy on CPU and compares the sweep with the published reference. Subsequent runs reuse the verified local files. Add `--strict` to require identical frames, measurements and library versions. No account, API key, robot or private recording is needed. [Comparison tolerances, versions and sources](docs/duck-delay.md)

## For builders

- **Change one condition.** Start with the open experiment and report the source revision, speed, delay, stop rule and measured outcome. A paired failure is a useful contribution. [Experiment implementation](simtrail/duck.py) · [Contribution guide](docs/CONTRIBUTING.md)
- **Compare code revisions.** SimTrail also includes offline before/after reports and a CI-compatible regression check. The Go2 clearance case shows how a policy can pass its grid tests but still stop in simulated physics. [Regression report](https://cloudmold.github.io/simtrail-robotics/regression/) · [Python planner integration](docs/navigation-regression.md) · [Navigation studio](https://cloudmold.github.io/simtrail-robotics/?studio=nav)
- **Report a problem or send an improvement.** Include a command or a public input another person can run. [Issues](https://github.com/CloudMold/simtrail-robotics/issues) · [Releases](https://github.com/CloudMold/simtrail-robotics/releases)

## License and credits

SimTrail’s code and original illustrations use **Apache-2.0**. Credit for Open Duck Mini V2 and its pretrained walking policy belongs to Antoine Pirrone and the upstream contributors. The policy and physics assets are fetched from pinned upstream repositories. This repository ships SimTrail’s measured traces and original telemetry-based artwork. [License](LICENSE) · [Notices](NOTICE) · [Duck asset provenance](docs/duck-delay.md#public-inputs) · [Optional Go2 assets](docs/GO2.md)
