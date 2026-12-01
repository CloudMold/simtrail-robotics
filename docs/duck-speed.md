# One metre, on the clock

[Watch the sprint](https://cloudmold.github.io/simtrail-robotics/duck/) · [All outcomes and telemetry](../simtrail/web/duck/fast.json) · [The original sensor-delay experiment](duck-delay.md)

Can a biped start moving sooner **and** make faster forward progress while the feedback remains late? We kept the public walking actor, 50 Hz control, motor limits, flat floor, initial pose and fall criteria from the original experiment. Each pair gets the same user request and gyro/accelerometer delay. The candidate changes how it estimates balance and how it delivers a launch request to the actor.

## The controller

1. **Offline identification.** Collect 1,200 labelled samples from three zero-delay simulated runs at 0.15, 0.18 and 0.20 m/s. Fit a six-output ridge regression (λ = 3). Its inputs are joint positions and velocities, two previous actions, foot contacts, gait phase and the actor's speed command. Clean inertial readings provide the offline labels.
2. **Online estimation.** Normalize features with training statistics and clamp extrapolations. Blend the estimated gyro and acceleration signals 50:50 with the delayed measurements before inference. Current ground-truth body motion is available to the scorer only. During sensor-buffer warmup both policies hold the first measured sample. The public actor and the physical actuator limits are unchanged. [Observer implementation](../simtrail/duck_fast.py) · [Frozen coefficients](../simtrail/data/duck-fast-observer.json)
3. **Launch response.** At launch the candidate adds 30% of the positive speed increment to the internal request, decaying linearly over 0.60 s. We initially applied the same pulse while moving: on a 0.12→0.18 m/s change at 2 s the duck fell at 6.24 s. The released version applies the pulse only on launch; it sends later setpoints directly. This development case was used to revise the controller.

## Scoring

The trunk's signed displacement along world X is sampled at 50 Hz. Gate times are the first samples reaching 10 cm or 1 m from the initial pose. Compare displacement at the same time while both controllers are still running. The race also reports terminal forward displacement divided by the full eight-second budget. For an early fall this is a task score. Average walking speed over a completed run is reported separately. Finishing requires the original tilt and height conditions throughout the episode. The replay uses measured 10 Hz body poses and includes the terminal pose.

For the showcase request of 0.15 m/s with 160 ms delay, the baseline and candidate reached 10 cm at 0.88 and 0.82 s. At the baseline's terminal time of 5 s their displacements were 0.506 and 0.784 m. The candidate continued to 1 m at 6.32 s and finished at 1.279 m. At the 0.20 m/s development request the candidate’s first 10 cm took **0.78 s**, slightly longer than the baseline's **0.76 s**. A higher setpoint does not guarantee a higher achieved speed.

## Held-out starts and changes of pace

After fitting and choosing launch parameters on the three development speeds, we tested four other requests (0.16, 0.17, 0.19 and 0.21 m/s) at 140, 160 and 180 ms delay. The launch rule remained frozen during the later change-of-pace work. These twelve deterministic pairs share one robot and one terrain. Baseline → candidate: **4→10 finishes**, 10 higher and 2 lower full-window scores, 11 earlier first-10-cm times and one tie. Both controllers fell at 0.21 m/s with 160 or 180 ms lag. At 0.21 m/s and 180 ms lag the candidate covered less distance before falling.

To measure response to a command **while already moving**, compare the step run against a second run of the same controller that continues at the earlier speed. Each tick computes the extra mean forward velocity over a trailing 0.20 s window. Count a response at the first of five consecutive ticks with at least 0.02 m/s extra velocity. Windows must fall entirely after the step, so 0.20 s is the earliest detectable response. Detection measures a short-lived physical response and does not establish sustained tracking. All three conditions use 160 ms IMU delay.

| Speed change | Step time | Baseline response / outcome | Candidate response / outcome |
| --- | ---: | --- | --- |
| 0.12→0.18 m/s (development) | 2.0 s | 0.20 s / finished | 0.24 s / finished |
| 0.10→0.16 m/s (held out) | 1.6 s | 0.32 s / fell | 0.24 s / finished |
| 0.14→0.19 m/s (held out) | 2.4 s | 0.46 s / fell | 0.48 s / finished |

On the last pair the enhanced duck completed the run, but travelled 1.137 m versus 1.241 m for its own unchanged-command control. This is a remaining speed-tracking weakness. All reported comparisons are simulation measurements, without hardware trials.

## Reproduce

```sh
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_race --verify --out my-race.json
uv run --locked --python 3.11 --extra duck python -m simtrail.duck_fast fit --out my-observer.json
```

The race command fetches or checks the same public inputs as [the delay sweep](duck-delay.md#public-inputs). The controller verifies the published observer digest before loading it. Verification compares the entire regenerated record to the reference, including all showcase frames, held-out summaries and paired step-displacement traces. Run the score only with one of `--out` or `--verify`, or combine them. The release baseline uses the Python 3.11 lock on macOS ARM64. Float trajectories may differ on other numerical runtimes. [Race scorer](../simtrail/duck_race.py) · [Cover generator](../scripts/render_duck_speed.py)
