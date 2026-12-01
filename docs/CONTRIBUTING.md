# Contributing to SimTrail

For first-boot inspection changes, include a healthy example, a known fault and a missing-evidence case. Keep fixture ground truth separate from captured readings and publish the named hardware/firmware/fixture scope. Regenerate the public cards using `uv run python scripts/refresh_checkup.py` after a change to their data or rules. Review real-device identifiers and other personal details before sharing records publicly. [Recipe](inspection-recipe.md) · [Shadow pilot](first-boot-pilot.md)

For diagnosis work, freeze calibration and development choices before inspecting held-out outcomes. Compare probe policies under the same decision budget and report wrong answers, refusals and normal false alarms. New physical measurements must be producible from named sensor channels or issued commands, with explicit missing-data behavior. Run the [blind benchmark](fault-investigation.md#reproduce) or rescore its public observations to test your change.

For a duck challenge, start with public, versioned inputs. Describe the one condition you will change, the control, the observation window and the failure rule. Run the full matrix, keep counterexamples, and provide a command that regenerates the measurements. Use `uv run --locked --python 3.11 --extra duck python -m simtrail.duck_check` to check the existing reference. No logs from robot owners are needed. [Duck protocol](duck-delay.md)

Run `sh scripts/check.sh` for the default CPU test suite and a command-line record/verification smoke test. To include the real quadruped test, install the Go2 extra and fetch the pinned files first, then run `uv run --extra dev --extra go2 python -m pytest`.

For navigation changes, retain baseline and candidate results for the same cases. The check script runs a two-revision local planner example in both directions and verifies that reintroducing its collision fails the gate. [Regression workflow and fixture](navigation-regression.md)

The public demo serves only the tracked `simtrail/web` directory from the `gh-pages` branch. After a reviewed web change on `main`, maintainers can republish that directory with `git subtree push --prefix simtrail/web origin gh-pages`. Refresh example JSON with the command in the [benchmark guide](benchmark.md) whenever a change affects measured results.

A useful contribution gives someone else an experiment they can run. A teacher might contribute a mission that illustrates a planning mistake. A robot builder might contribute an adapter and the same mission on a second body. A developer might contribute a better controller and the evidence that it helps.

## Run the default experiment

With Python 3.11 and [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, run these commands from the checkout.

```sh
uv sync --locked --extra dev
uv run python -m pytest
uv run simtrail run "Visit blue, then amber, and return home" --seed 7 --robot rover --planner astar --out run.json
uv run simtrail verify run.json
```

The base rover exercises the whole workflow on a CPU. The optional Go2 adapter and its separately downloaded assets have [their own instructions](GO2.md).

## Share a change

- **A mission or a bug.** Include the exact prompt, compiled goal order, seed, robot, planner, SimTrail revision and the result you expected. An exported run lets a reviewer inspect both the path and an early failure.
- **A planner.** Compare against the existing baseline across the same seeds and the same robot. Publish the failures alongside the successes. Include one regression case for the behaviour your change improves.
- **A language contribution.** Put new phrases into either training or evaluation. Keep paraphrases separated by meaning when claiming generalization. Include an ambiguous or unsupported command that should be rejected.
- **A robot.** Identify the physical model, units, actuator/observation conventions and controller frequency. Include a small local test. For third-party assets, record the source URL, revision, digest and license for both the body and any policy weights.

Please review exported files for personal details before attaching them to a public issue. Use small, redistributable examples. The project code is available under [Apache-2.0](../LICENSE). Independently licensed models and trained weights retain their upstream terms.
