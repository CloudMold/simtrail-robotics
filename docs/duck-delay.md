# Open Duck Mini V2: eight frames of delayed balance feedback

[Play the original delay challenge](https://cloudmold.github.io/simtrail-robotics/duck/delay.html) · [Raw JSON](../simtrail/web/duck/trial.json) · [Experiment code](../simtrail/duck.py)

## Question and design

What changes when a walking controller sees old gyroscope and accelerometer readings? SimTrail applies a controlled sensor fault to a public biped policy in MuJoCo. The idea comes from fault injection in flight-controller testing and the Open Duck community's sim-to-real work. Issue #43 describes a walking failure without an established cause. Our sweep is a separate, generated experiment. [PX4 failure injection](https://docs.px4.io/main/en/debug/failure_injection) · [Open Duck issue #43](https://github.com/apirrone/Open_Duck_Mini/issues/43) · [Open Duck sim-to-real guide](https://github.com/apirrone/Open_Duck_Mini/blob/v2/docs/sim2real.md)

| Held constant within each speed | Experimental setting |
| --- | --- |
| Robot and controller | Open Duck Mini V2 backlash model, 101-input / 14-output walking policy, fixed home keyframe and flat floor |
| Timing | 2 ms physics steps, 50 Hz control and stop checks, 10 Hz replay samples plus terminal pose |
| Intervention | Delay only the three gyro and three accelerometer channels by 0, 20, 40, 80, 120 or 160 ms. Hold the first measured sample until the history buffer fills. |
| Other inputs | Current joint measurements, contact indicators, previous actions, target history and phase follow the same adapter in each paired run. |
| Commanded speed | 0.08, 0.12 or 0.15 m/s, forward only. Forward metres report signed displacement along world X. |
| Termination | Stop at the first control check with trunk tilt ≥60° or trunk height <0.08 m, or at eight simulated seconds. |

The source model supplies body inertias and foot collision geometry. The loader strips visual meshes and retains the contact foot mesh. The browser and README show schematic reconstructions using measured joint anchors and body rotations. Geometry, weight files, initial conditions, controller and software are fixed for a given comparison. The fixed delay is a SimTrail intervention. The trials do not establish the latency of any physical duck or a universal failure threshold.

## What the sweep measured

| Command | 0 ms feedback | 160 ms feedback |
| --- | --- | --- |
| 0.08 m/s | Finished 8 s, +0.036 m | Finished 8 s, +0.490 m |
| 0.12 m/s | Finished 8 s, +0.814 m | Fell at 6.02 s, +0.460 m |
| 0.15 m/s | Finished 8 s, +1.038 m | Fell at 5.00 s, +0.506 m |

Sixteen of eighteen conditions finish the observation window. The three speed commands are deterministic comparisons on one terrain and policy. They are not repeated random trials and do not estimate a probability of failure. Each side's displacement is measured up to its own termination; the viewer lets you compare both poses at one clock time.

## Public inputs

We chose a robot with an active public builder community. On 1 December 2026, Open Duck Mini had 4,821 GitHub stars and 630 forks. Of the visible forks, 160 were created during September–November (65, 49 and 46 by UTC calendar month). That is evidence of ongoing community activity; it does not measure active robots or demand for this experiment. [Upstream project](https://github.com/apirrone/Open_Duck_Mini) · [Fork activity](https://github.com/apirrone/Open_Duck_Mini/forks)

The loader pins Git commits and verifies file-level SHA-256 before use. The self-contained browser demo serves only SimTrail telemetry, code and original artwork.

- [Open Duck Mini](https://github.com/apirrone/Open_Duck_Mini/tree/b23317a485b3cec7d8417f352478778b3475173c) provides the public `BEST_WALK_ONNX_2.onnx` checkpoint. The repository includes an [Apache-2.0 license](https://github.com/apirrone/Open_Duck_Mini/blob/b23317a485b3cec7d8417f352478778b3475173c/LICENSE).
- [Open Duck Playground physics files](https://github.com/apirrone/Open_Duck_Playground/tree/b9be205ac64488c23504ca42e5ec790337adeec3/playground/open_duck_mini_v2/xmls) supply the flat scene XML, the matching 14-actuator backlash body XML and a foot contact mesh. We could not confirm a repository-wide license at the pinned revision. SimTrail fetches these publicly accessible files from upstream into the runner's cache; they are excluded from SimTrail's repository and release packages. Check upstream permissions before redistributing them. [Upstream licensing question](https://github.com/apirrone/Open_Duck_Mini_Runtime/issues/45)
- [Full source manifest with file digests](../simtrail/duck.py). `SIMTRAIL_CACHE_DIR` selects a cache location. A populated cache allows offline runs.

## Regenerate and compare

```sh
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_check --out my-duck-trials.json
```

The default comparison checks source digests, protocol, all speed/delay pairs, outcomes, termination/fall times (one control tick), forward displacement (2 cm), and maximum tilt (2°). With `--strict`, every recorded frame, metric and library version must match. The release reference used MuJoCo 3.3.7, ONNX Runtime CPU 1.23.2 and NumPy 2.4.6. A fresh environment reproduced all 1,409 frames. Numeric libraries and platforms can affect trajectories.

For a new experiment, use `python -m simtrail.duck fetch` and `python -m simtrail.duck sweep --out trial.json` from the duck-enabled environment. Choose the factor, levels and stop rule before looking at the result. Publish the complete matrix, including conditions that stayed upright, and keep the earlier reference for comparison. The [README cover generator](../scripts/render_duck_cover.py) reads the telemetry directly.
