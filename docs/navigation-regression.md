# Catching navigation regressions before a merge

A planner can produce a route and still lose the robot during execution. A narrow-passage report from the Nav2 community illustrates how following, replanning and stopping can interact. Nav2 already runs system tests for navigation behavior. SimTrail focuses on a narrower question: which previously usable mission changed between two revisions, and what did the simulated robot do when it stopped? Its inputs are SimTrail trials and trusted local Python waypoint planners. A ROS bag or a hardware log needs a separately validated adapter. [Nav2 incident #4964](https://github.com/ros-navigation/navigation2/issues/4964) · [Nav2 system tests](https://github.com/ros-navigation/navigation2/blob/main/nav2_system_tests/README.md)

## Try it with your own planner

Start in a cloned checkout with `uv sync --locked --python 3.11`. The included warehouse example takes one local planner that drives straight into a shelf and a revision that uses the delivery lane. Both run in the same rover on CPU. An output directory is published only after a complete capture or comparison. Use new paths for each command.

```sh
work=$(mktemp -d)
uv run python examples/custom_planner.py "$work/runs"
uv run simtrail suite capture "$work/runs/suite.json" --from-records "$work/runs/v1" --revision v1 --out "$work/baseline"
uv run simtrail suite capture "$work/runs/suite.json" --from-records "$work/runs/v2" --revision v2 --out "$work/candidate"
uv run simtrail suite compare "$work/baseline" "$work/candidate" --out "$work/report"
```

Open `$work/report/index.html` directly in a browser. Select the case and jump to the baseline stop time. The JSON summary and both source records are packaged alongside the offline HTML. Swap the two capture directories and choose a fresh report directory to see a known regression return **1**. The public negative control compares the working warehouse revision against its older revision: the rover loses its goal and hits the shelf. [Open the intentionally failing comparison](https://cloudmold.github.io/simtrail-robotics/regression/blocked/)

To run your own implementation, pass its Python function to `run_custom_mission`. It receives a `PlanningRequest` containing the measured pose, current goal, body radius and world snapshot, and returns a sequence of XY waypoints in metres. SimTrail drives the simulated body and records what happened. Run the same wrapper from each trusted checkout, record the Git revision and configuration you used, and pass its exported files to `suite capture --from-records`. Reviewing a recording does not import the author's Python code. [Two runnable planner revisions](../examples/custom_planner.py) · [Python interface](../simtrail/integration.py)

### A real upstream planner with two configurations

We also ran the unmodified A* example from PythonRobotics through the released 0.2.0 wheel. The input map, goal, 10 cm grid and upstream source revision stay the same. The baseline supplies the body's planning radius to A*. The candidate supplies zero, as if the robot were a point. For the compact rover, the footprint-aware configuration reached the blue station in 21.46 simulated seconds with zero contacts. The point configuration hit the shelf at 4.44 s. The wide rover shows the same change from arrival at 22.96 s to contact at 4.22 s.

This reproduces a configuration error introduced by the caller. It is an integration test of a public planner in SimTrail's simulated arena, not a defect report about PythonRobotics or evidence of customer adoption. The adapter loads an explicitly supplied, pinned local source file. The core package has no PythonRobotics dependency. [Run the adapter](../examples/pythonrobotics_regression.py) · [Pinned upstream A* source](https://github.com/AtsushiSakai/PythonRobotics/blob/ef64608ceb0012f2a0b3d532fddc80243e807cfa/PathPlanning/AStar/a_star.py) · [Open both measured failures](https://cloudmold.github.io/simtrail-robotics/regression/pythonrobotics/)

## Use the gate in CI

1. Freeze a baseline capture in a known-good checkout. The case matrix uses stable case IDs, prompt, seed, robot and planner. A capture stores each complete recording and its digest. Retain the baseline as a build artifact.
2. Capture the same cases in the candidate checkout. Compare the two captures with `simtrail suite compare BASELINE CANDIDATE --out REPORT`. The same matching rules apply if an older checkout only produced exported `simtrail.run/1` JSON. Import those files under `<case-id>.json` with `--from-records`.
3. Preserve the process exit code and upload the entire report directory on success **or** failure. Exit **0** means no new regressions were found, **1** means at least one case regressed, and **2** means the comparison could not be established. Data errors such as a missing case, changed world or modified digest cannot produce a passing report.

The gate checks task completion, number of goals reached, increased contact count and a new fall. Optional `--max-time-increase-pct 10` also flags a completed mission that takes over 10% longer than its completed baseline. A continuing failure remains visible even if the gate passes. A fix cannot cancel a regression in a different case. Robot identity, compiled goals, prompt, world, physics version and declared model/weight digests must agree to compare navigation revisions. An operator-supplied revision label documents provenance and does not authenticate authorship.

## Release evidence

[Interactive seed-7 report](https://cloudmold.github.io/simtrail-robotics/regression/) · [Per-case outcomes and fingerprints](../benchmarks/clearance/results.json) · [Full release evidence ZIP](https://github.com/CloudMold/simtrail-robotics/releases/download/v0.2.0/simtrail-clearance-evidence-v0.2.0.zip) · [Case matrices](../benchmarks/clearance/)

The baseline uses the original v0.1.0 source and `qlearn`. The candidate changes follow-up steering only through the opt-in `qlearn-tracked` option. Both use the same learning algorithm, robot, weights, obstacle geometry, and 0.16 m arrival criterion. Physical contacts and falls still terminate the trial.

At seed 7 the baseline's last inside sample is at 36.50 s, its first outside sample at 36.60 s, and it stops at 36.68 s. The measured center is approximately 1.95 mm inside the **grid planner's forbidden region** at the stop. This margin is measured against axis-expanded obstacle rectangles and includes a 7 cm planning reserve around a conservative footprint. The recorded obstacle contact count is zero. The candidate first intervenes at 36.68 s and returns to the planning grid at 37.52 s. It then completes the mission at 46.16 s. The training table and trajectory up to the intervention match the baseline.

The controller can attempt a bounded return only after the learned route lookup fails near the clearance boundary. It may use up to 2.5 cm of the 7 cm planning reserve in the geometric check. Forward speed is capped at 0.18 m/s, each attempt at 4 simulated seconds and each episode at three attempts. It drives using physical commands and checks the measured pose at each control tick. These settings describe this simulated benchmark.

| Cases using the three-stop mission | Baseline completed | Candidate completed | Newly broken | Candidate contacts |
| --- | ---: | ---: | ---: | ---: |
| Reference incident, Go2 on seed 7 | 0/1 | 1/1 | 0 | 0 |
| Held-out Go2 maps | 7/12 | 12/12 | 0 | 0 |
| Compact rover, same held-out maps | 12/12 | 12/12 | 0 | 0 |
| Wide rover, same held-out maps | 12/12 | 12/12 | 0 | 0 |

The controller was developed on seeds 0, 1, 2 and 7. Before comparing results, twelve other seeds were fixed in the holdout manifest. Every seed was run on all three bodies with both revisions. All 31 previously passing held-out cases kept identical sampled frames. The comparison used a 10% completion-time allowance on passing pairs. These are paired simulated trials from one indoor layout family. Real deployments, multi-robot traffic and customer integration time require separate evaluation.

To rerun the entire matrix with the preserved baseline behavior in the current release:

```sh
uv run --extra go2 python -m simtrail.go2 fetch
uv run --extra go2 simtrail suite capture benchmarks/clearance/holdout.json --out holdout-before
uv run --extra go2 simtrail suite capture benchmarks/clearance/holdout.json --planner qlearn-tracked --out holdout-after
uv run simtrail suite compare holdout-before holdout-after --max-time-increase-pct 10 --out holdout-report
```

To evaluate adoption with your team, choose one known-good and one known-bad planner revision before you run the comparison. Record whether an engineer can locate the case, goal and stop time from the report and whether the same gate catches the next change without help from the tool's authors.
