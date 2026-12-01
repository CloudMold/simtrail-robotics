# Blind diagnosis on a simulated robot duck

[Interactive case viewer](../../simtrail/web/detective/) · [Registered case matrix](../../simtrail/data/fault-matrix.json) · [400 measured probe responses](../../simtrail/web/detective/observations.json) · [Scored decisions](../../simtrail/web/detective/benchmark.json)

**Task.** Identify the single injected fault, classify a healthy duck, or abstain. A probe is a four-second closed-loop MuJoCo trial with a newly reset robot. Five command profiles are available: stand, crawl, stride, pulse, stop–go. During diagnosis the callback reveals the ten deployment-channel features for a chosen probe only. It receives no case identifier, fault severity, simulator truth, future observation, or action/IMU buffer index. Public matrix labels and case settings are reattached for scoring and publication. This is a deterministic evaluator of the bundled diagnostician, not a secure competition server where an untrusted entrant can never inspect the public answers.

**Splits.** The known classes are healthy, delayed IMU delivery, lagged actuator commands and reduced sliding friction. Each split balances the four classes and uses matched nuisance seeds to vary the initial physical state across reset cases. Calibration has 24 cases, development 16, and known-class holdout 32; a separate challenge has 8 combinations. The holdout uses new nuisance seeds, with unseen severity combinations in the same physical model and partially overlapping severity values relative to development. Mixed cases are outside the set of single-fault answers. Their results show the fraction the method refused to simplify to one label. An abstention does not identify the fault components.

**Budget and baselines.** The known-class scorer counts every held-out case. Wrong and abstained cases receive no accuracy credit. Coverage is the fraction receiving any known label. Every method uses the same classifier, evidence gate and maximum of three probes. The fixed schedule is the best on the development cases among all 60 ordered three-probe schedules: maximize correct, minimize wrong, minimize probes charged, break remaining ties lexicographically. Random metrics are the exact arithmetic expectation over those same 60 equiprobable schedules. Each random case illustration shows just one such schedule. Fractional random counts represent these expected counts. Also report the actual observations purchased and the budget charged when a decision is wrong or abstained. Stopping early with the wrong answer does not improve the charged cost.

**Reproduce.** From the repository root:

```sh
uv run --locked --python 3.11 --extra duck python -m simtrail.fault_bench --out my-report.json --observations-out my-observations.json
uv run --locked --python 3.11 python -m simtrail.fault_bench --from-observations simtrail/web/detective/observations.json --verify simtrail/web/detective/benchmark.json
```

The first command runs all 400 probe responses once (80 settings × 5 fresh resets). This precomputation permits an exact random-order baseline and gives all methods the same sensor data. The logical probe counts in the report are the calls made by each decision policy, not a reduction in the total wall time of this offline experiment. The second command validates the feature matrix fingerprint and case coverage, then replays the diagnosis and scoring without fetching assets or running a physics trial. All observations come from one pinned robot, policy and flat scene. This is not physical hardware validation.
