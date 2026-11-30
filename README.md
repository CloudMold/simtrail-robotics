# SimTrail Robotics

Give different robots the same mission and find out what actually works. SimTrail compiles a short English or Chinese instruction, trains or plans a route, runs the robot in MuJoCo, and produces a replay somebody else can independently verify.

**[Open the public lab](https://cloudmold.github.io/simtrail-robotics/)** · **[Watch the pretrained Go2](https://cloudmold.github.io/simtrail-robotics/?robot=go2&planner=qlearn)** · **[中文说明](docs/README.zh-CN.md)**

> “Visit blue, then amber, and return home.”
>
> “先去蓝站，再到黄站，最后回家。”

Try seed 7. The direct rover drives into the first barrier. Switch to A* to see a route around it, then to Q-learning to see what a policy learned from rewards. Switch the body to a wider rover or a quadruped and inspect the measured path and contacts. On the public site, the timeline plays real recorded runs. The local lab runs new instructions, seeds and experiments.

On Go2, all 96 learned-policy probes passed in the training grid. The simulated quadruped still stopped after the second destination when its measured pose left the grid's clearance margin. A* finished the same three-stop mission in 43.24 simulated seconds. [Compare both results](docs/benchmark.md#why-publish-a-failed-learned-run).

## Who this is for

| If you are… | Start with this experiment | What you can take away |
| --- | --- | --- |
| A teacher or learner | Compare a failed direct run with the learned policy. | A replay and measurements you can discuss in class, without buying a robot. |
| A maker or robot owner | Give the same mission to two different bodies. | A check of whether the new body can follow a route with its own footprint and controller. |
| A robotics or AI developer | Keep the seed and goals constant and change the planner. | Per-frame measurements, stop reasons and a small regression case a collaborator can rerun. |

The shared object is a **mission plus evidence**. An experiment is useful to somebody who has a different robot, works in another language or only wants to inspect the result.

## What is learned

- **Ground a bilingual instruction.** An offline, example-based classifier fits character/word TF–IDF features on 52 original labeled names. A restricted command grammar preserves order. Each accepted clause exposes its nearest example and similarity score. Negation, unsupported destinations and conditions are rejected. The supported task is ordered landmark visits.
- **Learn a route and check it in physics.** The Q-learning planner starts fresh in a discrete proxy of a seeded room. Sixty-four explorers sample transitions and receive rewards. Each destination gets a separate table. Before/after scores on fixed probe starts are recorded alongside the subsequent continuous-physics run. A stalled greedy policy ends the trial. Direct steering and classical A* are independent baselines.
- **Run a pretrained locomotion policy.** The optional Unitree Go2 uses a public TorchScript actor. At 50 Hz, 45 observations become 12 joint targets. Contact forces and the body pose come from MuJoCo. The Go2 replay includes all twelve measured joint angles. This actor is frozen during a mission; the navigation learner runs above it. [Sources and licenses](docs/GO2.md)

## Quick start

With [uv](https://docs.astral.sh/uv/) and Git installed:

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv sync --locked --python 3.11
uv run simtrail serve
```

Open **http://127.0.0.1:8765/**. The two wheeled robots and the language compiler run on CPU with no credentials. Once dependencies are installed, the rover needs no network connection. To add Go2, explicitly install its optional dependencies and fetch the pinned public assets once.

```sh
uv run --extra go2 python -m simtrail.go2 fetch
uv run --extra go2 simtrail serve
```

### Run, export and independently verify

```sh
uv run simtrail run "先去蓝站，再到黄站，最后回家" --robot rover --planner qlearn --seed 7 --out run.json
uv run simtrail verify run.json
uv run --extra go2 simtrail run "Visit blue, then return home" --robot go2 --planner astar --seed 7 --out dog.json
uv run --extra go2 simtrail verify dog.json
```

Exported JSON includes the input, compiled goals, map, planned waypoints, measured frames, collision count, software versions and SHA-256. Go2 records also identify the upstream model and policy by digest. Verification checks file integrity and reruns the mission, checking the decision and trajectory; the digest is not an author signature. The local HTTP server binds to loopback. This project controls simulated robots only.

## Reproduce or contribute

```sh
uv run --extra dev python -m pytest
```

Start with a new utterance, a failure case, or an independent planner. Adapter contributions should state the control contract and provide a reproducible trial. [Benchmark protocol and results](docs/benchmark.md) · [Contribution guide](docs/CONTRIBUTING.md) · [Go2 setup](docs/GO2.md)

The project code and original examples are licensed under [Apache-2.0](LICENSE). Optional upstream assets retain their respective licenses. The playback site runs locally in the browser, without accounts or telemetry.
