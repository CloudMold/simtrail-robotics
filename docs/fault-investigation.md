# Blind fault investigation

Can a program choose what a robot should try next, distinguish a late sensor from a slow actuator or slippery feet, and show when it cannot tell? The experiment uses a publicly downloadable robot, a frozen walking policy and generated faults. The true fault is available to the simulator and scorer. The diagnostic policy receives measurements only for the probe it requests.

## Evaluation commitments

- Fix the calibration, development and held-out conditions before opening held-out scores. Keep all tested conditions, including abstentions and incorrect diagnoses. The available single-mode labels are normal, delayed IMU, delayed actuator command and reduced floor friction. Score combined faults separately as out-of-scope challenges.
- Compare active selection, a development-selected fixed order and random order. Give them the same calibration observations, feature set, classifier, stopping rule and probe budget. Report accuracy over **all** cases, coverage, wrong answers, normal false alarms and the number of probes. An abstention does not count as a correct single-fault diagnosis.
- Run equal-duration, controlled movements from repeatable initial conditions. A simulated evaluation harness may precompute the same observations for fair comparisons. Count unique physical simulations separately from probe calls consumed by a diagnostic policy. Record the probes and evidence needed to inspect every decision.
- Test one repair separately. Only a diagnosis of delayed IMU authorizes the trial of the existing inertial observer. Keep the injected fault in place. Compare the same held-out duck, request and nuisance settings with and without compensation, using a walking task distinct from the diagnosis probes. Report incorrect triggers, deterioration and no-effect cases. Other diagnoses have no automatic remedy in this release.
- Test portability separately from generalization. Recalibrating a second body can establish reuse of the diagnostic software, not zero-shot transfer. These synthetic faults describe the tested simulator and conditions. Real-world maintenance and deployment safety require independent evidence.

Known precedents include fault injection in flight software and closed-loop simulation for finding counterexamples. SimTrail's research question concerns the **additional value of adaptive experiments** at a fixed budget and whether they lead to a useful intervention. [PX4 fault injection](https://docs.px4.io/main/en/debug/failure_injection) · [VerifAI](https://escholarship.org/uc/item/5qd0m69j)
