# SimTrail Robotics

[中文](docs/README.zh-CN.md) · [Before/after regression report](https://cloudmold.github.io/simtrail-robotics/regression/) · [Replay lab](https://cloudmold.github.io/simtrail-robotics/) · [Quick start](#quick-start) · [Releases](https://github.com/CloudMold/simtrail-robotics/releases)

**SimTrail is an open-source lab for finding out why a robot succeeds or fails at a navigation task.** Give a rover or a Unitree Go2 the same instruction in English or Chinese, choose a planner, and run the mission in MuJoCo. A single JSON file lets another person inspect the route the planner requested, the path the robot actually took, and the decision that ended the run.

## Will this planner change break an existing route?

SimTrail 0.2 compares two revisions on the same robot, map and mission. Each case gets a result, its measured trajectories and its stopping evidence. A newly broken case fails the check even if the change also fixes another case. A team can supply its own Python waypoint planner and keep the HTML report as a CI artifact. [Run the CPU-only walkthrough](docs/navigation-regression.md#try-it-with-your-own-planner) · [Inspect the Go2 incident](https://cloudmold.github.io/simtrail-robotics/regression/)

An independent example uses the unchanged A* implementation from PythonRobotics. Changing only the radius supplied by the caller makes two simulated rovers hit a shelf they previously cleared. [See the rejected configuration change](https://cloudmold.github.io/simtrail-robotics/regression/pythonrobotics/)

In the reference incident, the baseline Go2 reaches two stops and stalls at 36.68 simulated seconds. Its measured center is about 1.95 mm beyond the planner’s conservative grid margin, with zero contacts in MuJoCo. The opt-in `qlearn-tracked` controller physically steers back into the planning grid and finishes all three stops in 46.16 seconds using the same learned tables. On 12 held-out maps across the three bodies, five other failures recovered, 31 cases kept their original passing trajectories, and no new regressions were observed. [Protocol, limits and downloadable traces](docs/navigation-regression.md#release-evidence)

## Start with one experiment

*“Visit blue, then amber, and return home.”* On the same seed-7 map, the Go2 quadruped ran that mission with two navigation policies. A* reached all three destinations in **43.24 simulated seconds**. Q-learning reached **two of three** and stopped at **36.68 seconds**, with zero obstacle contacts in both runs.

![Measured Go2 paths for seed 7. A* reaches blue, amber and home. The learned policy reaches blue and amber, then stops on the return trip.](docs/images/go2-seed7.png)

Why did the learned policy stop? After training, it passed all **32 grid probes per destination**. On the return leg in MuJoCo, the measured body position drifted beyond the clearance margin used by the grid planner. At the next planning step the policy could no longer produce a safe route. Open either recording and move the timeline to compare the requested route with the measured trajectory. [A* replay](https://cloudmold.github.io/simtrail-robotics/?robot=go2&planner=astar) · [Q-learning replay](https://cloudmold.github.io/simtrail-robotics/?robot=go2&planner=qlearn) · [Benchmark protocol and all nine results](docs/benchmark.md)

## What you can use it for

| Who | A useful first experiment |
| --- | --- |
| Teachers and learners | Show the rover driving straight into the first barrier, then switch planners. Students can explain the difference using the paths and contact count. |
| Robot builders | Keep the room and goals fixed, then switch from the compact rover to the wide rover or Go2. See how footprint and steering change the path a body can follow. |
| AI and robotics developers | Export a failing run, change one planner or controller, and rerun the same seed. A teammate can inspect the original failure and measure what changed. |

## Technical challenges and design choices

The contribution is an experiment that connects **language, planning and physical execution** in one inspectable record. Each stage leaves evidence for diagnosing the next.

1. **Grounding a short command.** The offline language compiler matches landmark names against 52 labeled English and Chinese examples using TF–IDF similarity. A restricted grammar keeps the order of visits. Each accepted clause records its chosen landmark, nearest example and score. Ambiguous commands and unsupported conditions produce a rejection the caller can inspect. The current task vocabulary covers blue, amber and home. [Language compiler](simtrail/language.py)
2. **Taking a learned route off the grid.** A tabular Q-learning policy trains from rewards on a discrete map, separately for each destination. Direct steering and A* give two baselines. In continuous physics the controller steers from the measured pose, and the grid planner accounts for the body's footprint when it replans. Each run reports training-grid probes separately from destinations reached and contacts in MuJoCo. New seeds let you test other rooms in the same layout family. [Navigation learner](simtrail/learning.py) · [Physics trial loop](simtrail/runner.py)
3. **Driving different bodies through one interface.** The planner requests forward speed and turn rate. The rovers translate those commands into wheel speeds. On Go2, a frozen pretrained neural network maps 45 observations to 12 joint targets at 50 Hz. The adapter maps actuator names to the policy’s expected joint order. The replay includes all twelve measured joint angles, so a developer can inspect what the legs did during a turn. [Rover controller](simtrail/rover.py) · [Go2 adapter and policy provenance](docs/GO2.md)
4. **Verifying a failure.** Each record contains the prompt, ordered goals, seed, world geometry, planned waypoints, sampled poses, stop reason and software versions. Go2 records also identify the model and policy by digest. The verifier checks the record’s SHA-256 and runs the mission again. It accepts an identical trace or checks explicit numeric tolerances and matching outcomes. A reproducible two-stop failure is a valid verification result. [Record format and verifier](simtrail/records.py)

## Quick start

**In the browser.** The public lab plays nine recorded trials covering three robot configurations and three planners. Choose a robot and a planner, then scrub the timeline or export the recording. All measurements here come from simulation. [Open the lab](https://cloudmold.github.io/simtrail-robotics/)

**On your computer.** Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/). SimTrail supports Python 3.11–3.13. The following uses Python 3.11 and the repository's dependency lock. Both rovers run on CPU without credentials and work offline after installation.

```sh
git clone https://github.com/CloudMold/simtrail-robotics.git
cd simtrail-robotics
uv sync --locked --python 3.11
uv run simtrail serve
```

Open the [local studio](http://127.0.0.1:8765/) to run your own instruction or change the world seed. To run and independently verify a trial from the command line, use a second terminal in the checkout.

```sh
uv run simtrail run "Visit blue, then amber, and return home" --seed 7 --robot rover --planner qlearn --out run.json
uv run simtrail verify run.json
```

The bundled seed-7 reference for this command reaches all three goals with **0 contacts in 33.20 simulated seconds**. Other examples and metric definitions are in the [benchmark guide](docs/benchmark.md).

**Optional Go2.** Install the Torch extra and fetch the pinned model and weights once. The second command independently reproduces the published Go2 failure, including its stop reason. For interactive quadruped experiments, start the studio with `uv run --extra go2 simtrail serve`. [Go2 setup and asset checks](docs/GO2.md)

```sh
uv run --extra go2 python -m simtrail.go2 fetch
uv run --extra go2 simtrail verify simtrail/web/example-go2-qlearn.json
```

## Contributing and support

A good first contribution is a bilingual instruction, a small reproducible failure, or a planner comparison. To report a bug, include the prompt, robot, planner, seed and expected outcome. Attach the exported JSON if you are comfortable sharing its original prompt. Run the default test suite with `uv run --extra dev python -m pytest`. [Open an issue](https://github.com/CloudMold/simtrail-robotics/issues) · [Contribution guide and pull request checklist](docs/CONTRIBUTING.md)

## License and credits

SimTrail's code and original examples are open source under **Apache-2.0**. The optional Go2 body comes from MuJoCo Menagerie under **BSD-3-Clause**. The pretrained walking policy comes from Ziqi Fan's rl_sar under **Apache-2.0**. The Go2 setup downloads the upstream licenses with the pinned assets. [License](LICENSE) · [Notices](NOTICE) · [Third-party sources and licenses](docs/GO2.md#provenance)
