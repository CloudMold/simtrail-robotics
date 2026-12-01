# Can a duck test its footing?

In the initial blind benchmark low friction could look like normal walking. We changed one diagnostic action: gently transfer weight from side to side while measuring whether the two foot markers keep their separation when both contact sensors are active. This provides a concrete experimental alternative to retuning the classifier. [Frozen case specification](../benchmarks/faults/slip-holdout.json) · [All 32 decisions](../simtrail/web/detective/slip.json)

## What the experiment measures

![Measured double-support foot spacing under two floor conditions on seed 1381](images/duck-footing.png)

The plotted condition was selected by its fixed position in the second case matrix. In this example the RMS foot-separation rate rises from 29.7 to 47.4 mm/s. Gaps are intervals without double support. [Rebuild the figure](../scripts/render_footing.py).

The Open Duck Mini takes four-second probes from the same starting pose for a case. The new command alternates lateral direction every 0.6 s. After warmup, a sinusoidal opposing hip-roll offset transfers load between legs. For each consecutive pair of double-support samples, forward kinematics (FK) estimates the change in distance between the feet using the encoder angles alone. The base pose is fixed for this calculation. The model never sees actual world-frame foot positions, contact forces, privileged body velocity or the injected coefficient.

The additional channels are the number of usable double-support sample pairs, RMS and 90th-percentile absolute foot-separation rate, and mean peak-to-peak separation within a contiguous stance. With fewer than four usable pairs the augmented diagnostic abstains. A foot pad can roll, backlash can change the estimate and both feet can slide together without changing their distance. These signals support an empirical signature; they cannot directly measure the friction coefficient. [Probe and kinematics](../simtrail/slip_probe.py)

## Frozen comparison

Eight new nuisance seeds each receive all four labels: normal, IMU delay, actuator lag and low friction. This yields 32 single-condition simulated cases, including eight low-friction episodes. The calibration set has 24 separately seeded cases. The weight-transfer excitation was developed on calibration data. The case matrix was committed before the new held-out measurements were scored. All arms use the original classifier and thresholds, at most three probes, and the same stopping rule. Fixed schedules deliberately isolate the effects of **probe design** and **sensor summarization**.

| Arm | Probe order | Correct low-friction diagnoses | Overall correct / wrong / abstained | Normal false alarms | Mean probes |
| --- | --- | ---: | ---: | ---: | ---: |
| Original fixed schedule | Crawl, stride, pulse | 4/8 | 25 / 1 / 6 | 0/8 | 2.31 |
| Change the first action | Weight transfer, stride, pulse | 5/8 | 22 / 0 / 10 | 0/8 | 2.34 |
| Also expose foot kinematics | Same weight transfer, stride, pulse | 8/8 | 25 / 0 / 7 | 0/8 | 2.34 |

The motion-only and augmented arms use the very same physical observations; the motion-only arm hides the four additional features. The complete library contains 224 reset-and-run measurements, 56 scenarios × 4 distinct actions. The diagnostician receives only the observations it requests. The augmented arm correctly identified all eight friction cases but recognized five of eight normal cases and six of eight delayed-IMU cases; the original schedule recognized seven and eight respectively. The other cases in those two classes were abstentions. Overall accuracy remained 25/32. This is a targeted improvement on one simulated biped and terrain, at the cost of rejecting additional cases elsewhere.

In a post-hoc ablation we kept the new action, support-count channel and abstention gate but removed the three geometric summaries from both calibration and inference. Low-friction hits returned to 5/8 and total correct to 22/32. This uses the already-scored cases; it is not a new independent validation.

## Reproduce on CPU

```sh
uv run --locked --python 3.11 --extra duck python -m simtrail.slip_study --verify simtrail/web/detective/slip.json
```

The first run fetches or verifies the pinned public robot and walking policy. To separate the decision logic from physics, replay the published measurement library offline:

```sh
uv run --locked --python 3.11 python -m simtrail.slip_study \
  --from-observations simtrail/web/detective/slip-observations.json \
  --verify simtrail/web/detective/slip.json
```
