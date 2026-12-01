# Second-body check: Go2

Can the same probe selector and diagnostic software run on a different body? This small test uses the public [Go2 body and frozen walking actor](GO2.md#provenance). The transfer includes a Go2-specific probe/feature adapter and fresh labeled calibration examples. The algorithm, decoder thresholds, abstention rule and information-gain selector come from the same [diagnosis module](../simtrail/fault_diagnosis.py) that runs the duck. There is no Go2-specific classifier or retraining of the locomotion policy.

## Protocol

Each probe starts a fresh Go2 in the center of an empty arena and runs for 120 control ticks (2.4 s). The three choices are stand, straight (0.48 m/s requested), and turn (1.1 rad/s requested). For the two moving probes, motion starts after tick 15 and ends before tick 95. Only six aggregates leave the simulation: body angular rate RMS for each axis (a gyro surrogate), RMS joint offset from neutral, RMS joint speed and RMS joint-speed change per tick. The decoder receives neither fault parameters, global body pose, actuator limits nor the truth label.

The normal class uses the actor’s standard torque limits and a 0.4 sliding-friction coefficient on the foot collision geometry. The low-friction class changes those foot coefficients; they take precedence over the floor parameter in this model. The derating class caps the twelve MuJoCo actuator control ranges in N·m. A fixed seed changes the initial joint offsets and velocities; each class uses the same set of nuisance seeds. The calibration/development/held-out severity values and all nuisance seeds are disjoint across splits. “Normal” by definition has no alternative severity.

There are 18 calibration cases, 9 development cases, and 18 held-out cases (six per class). All three probe outcomes are precomputed once per case for paired evaluation: 135 physical runs. At test time, access is metered by a callback that releases only each selected probe's measurements. The budget is two; the shared decoder requires two observations before making a supported decision. This setup cannot show a reduction in probe count. The fixed schedule is selected on development data, maximizing correct known labels then minimizing wrong labels. Uniform random is scored by enumerating all six distinct ordered pairs without replacement.

## Reproduce

On the 18 held-out cases, the shared active procedure identified 9, misclassified 2, and abstained on 7. The best development-selected fixed order (stand, stride) identified 8, misclassified 2, and abstained on 8. An average over random orders identified 8. The active advantage is one case, not broad evidence of superiority.

The active method identified five of six healthy starts, three of six low-friction starts, and only one of six torque-limit starts. Two trials at the mildest held-out derating (11.5 N·m) were labeled healthy. For this pair the six stand-probe features exactly matched healthy controls with the same nuisance seeds; motion probes did change some measurements. This counterfactual observation describes why a standing test alone is weak here.

```sh
uv run --locked --extra go2 python -m simtrail.go2 fetch
uv run --locked --extra go2 python -m simtrail.go2_diagnosis --out go2-transfer.json
```

[Measured outputs for every held-out case](../benchmarks/faults/go2-transfer.json) · [Go2 adapter and fixed experimental design](../simtrail/go2_diagnosis.py)

The second-body check measures transfer of the software interface on a simulated quadruped. It covers two single-fault types, a normal class and this narrow family of starting states. It does not validate compound faults, true onboard sensor timing, root-cause attribution on physical robots, or a statistically significant advantage for an adaptive policy.
