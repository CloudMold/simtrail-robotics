# Blind fault investigation

Can a program choose what a robot should try next, distinguish a late sensor from a slow actuator or slippery feet, and show when it cannot tell? The experiment uses a publicly downloadable robot, a frozen walking policy and generated faults. The true fault is available to the simulator and scorer. The diagnostic policy receives measurements only for the probe it requests.

## Evaluation commitments

- Fix the calibration, development and held-out conditions before opening held-out scores. Keep all tested conditions, including abstentions and incorrect diagnoses. The available single-mode labels are normal, delayed IMU, delayed actuator command and reduced floor friction. Score combined faults separately as out-of-scope challenges.
- Compare active selection, a development-selected fixed order and random order. Give them the same calibration observations, feature set, classifier, stopping rule and probe budget. Report accuracy over **all** cases, coverage, wrong answers, normal false alarms and the number of probes. An abstention does not count as a correct single-fault diagnosis.
- Run equal-duration, controlled movements from repeatable initial conditions. A simulated evaluation harness may precompute the same observations for fair comparisons. Count unique physical simulations separately from probe calls consumed by a diagnostic policy. Record the probes and evidence needed to inspect every decision.
- Test one repair separately. Only a diagnosis of delayed IMU authorizes the trial of the existing inertial observer. Keep the injected fault in place. Compare the same held-out duck, request and nuisance settings with and without compensation, using a walking task distinct from the diagnosis probes. Report incorrect triggers, deterioration and no-effect cases. Other diagnoses have no automatic remedy in this release.
- Test portability separately from generalization. Recalibrating a second body can establish reuse of the diagnostic software, not zero-shot transfer. These synthetic faults describe the tested simulator and conditions. Real-world maintenance and deployment safety require independent evidence.

Known precedents include fault injection in flight software and closed-loop simulation for finding counterexamples. SimTrail's research question concerns the **additional value of adaptive experiments** at a fixed budget and whether they lead to a useful intervention. [PX4 fault injection](https://docs.px4.io/main/en/debug/failure_injection) · [VerifAI](https://escholarship.org/uc/item/5qd0m69j)

## What the first blind test found

Each probe is a four-second reset experiment. The first 0.6 s is excluded from the features, which summarize delivered IMU signals, encoders, issued commands, contact indicators and disagreement with a proprioceptive estimate. True pose, buffer depths and injected settings are outside the diagnostic interface. The simulator and public scorer retain the settings. This is a reproducible held-out evaluation, not a secret competition server.

Twenty-four labeled cases teach the diagnostician what measurements look like. Sixteen separate cases select the strongest fixed order from 60 possibilities. The test consists of 32 balanced cases on new initial-condition seeds. Some severity values occur in development too. Eight new compound faults test the limits of a single-label diagnosis. All methods use the same evidence thresholds and at most three probes. A decision requires at least two. The random baseline averages all 60 equally likely orders; fractional counts are expectations.

| Strategy | Correct / 32 | Wrong | Abstentions | Mean requested probes |
| --- | ---: | ---: | ---: | ---: |
| Best fixed order selected on development | 23 | 0 | 9 | 2.41 |
| Active expected information gain | 22 | 1 | 9 | 2.31 |
| Uniform random order | 21.30 | 0.57 | 10.13 | 2.44 |

Active probing slightly reduced requested observations; the strong fixed schedule classified one more case correctly. The active method identified 8/8 healthy cases, 8/8 IMU delays, 5/8 actuator delays and 1/8 low-friction cases. One slippery case was called healthy. On compound cases it abstained six times and returned an incomplete single cause twice. A high model score is not a calibrated hardware failure probability. [Interactive cases](https://cloudmold.github.io/simtrail-robotics/detective/) · [Measurement tables and scoring details](../benchmarks/faults/README.md)

## Was the prescribed intervention useful?

The follow-up attacked the weakest class with an explicit weight shift and a measurement derived from joint encoders. Low-friction diagnoses on a new matrix increased from 4/8 to 8/8 under the same three-probe budget, with total accuracy tied. [Read the three-arm test and its trade-offs](slip-study.md).

The decision rule selects the frozen inertial observer only on an active IMU diagnosis. Each case gets two additional eight-second walking tasks at 0.15 and 0.18 m/s. The scorer repeats each with and without the observer, with identical nuisance settings and **the original fault still injected**. These tasks do not supply features to the diagnostician. The offline shadow control also evaluates applying the observer to everyone. A new fall dominates the decision; among runs with the same outcome a signed forward-distance change above 5 cm counts as meaningful here.

Among the 64 known-class task runs, all 64 already finished without compensation. The selection rule applied the observer 16 times. Fourteen of those runs gained over 5 cm, two stayed inside the tolerance, and none fell. The test demonstrates a change in progress, with no additional completions to claim. Across the sixteen compound-fault tasks, completion changed from 8/16 to 9/16 with the selection rule; applying the observer indiscriminately in the offline control completed 16/16. The diagnostic rule left improvements on the table in this group. [Paired outcomes, including negative controls](../simtrail/web/detective/repairs.json)

## Second body

The same diagnostician, thresholds and callbacks were reused on Unitree Go2 with a new calibration and body-specific movements, feature extraction and fault classes. On 18 known-class cases it identified 9 correctly, versus 8 for the tuned fixed order. It identified only one of six torque-limit faults. This is a software portability check; the duck’s signatures were not transferred to the quadruped. [Go2 measurements and limitations](go2-diagnosis-transfer.md)

## Reproduce

From the source checkout, the first command only rescores published measurements. It requires no robot, model weights or inference service.

```sh
uv run --locked --python 3.11 python -m simtrail.fault_bench --from-observations simtrail/web/detective/observations.json --verify simtrail/web/detective/benchmark.json
uv run --locked --python 3.11 --extra duck python -m simtrail.fault_bench --verify simtrail/web/detective/benchmark.json
uv run --locked --python 3.11 --extra duck python -m simtrail.fault_repair simtrail/web/detective/benchmark.json --verify simtrail/web/detective/repairs.json
```

The second command recomputes 400 actual simulations (80 cases × five actions) to create the counterfactual probe library. Each decision can read only the requests it pays for. The third command independently reruns 160 physical intervention/control episodes. Exact report comparison targets the locked Python 3.11 numerical environment. [Public sources and physics licenses](duck-delay.md#public-inputs) · [Diagnostic implementation](../simtrail/fault_diagnosis.py) · [Sealed physical harness](../simtrail/fault_lab.py)
