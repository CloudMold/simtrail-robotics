# Can the published center of pressure be recovered from the force plate channels?

In a quiet-standing experiment, a force plate recorded vertical force and two horizontal-axis moments. The authors also published the horizontal center of pressure (CoP) they calculated. This example replays **all 6,000 frames of one trial** and compares SimTrail’s computed coordinates to those published values. Each frame agrees within the rounding precision of the displayed columns.

```sh
uv run --locked python examples/bds-forceplate/replay.py --out /tmp/bds-standing
uv run --locked python examples/bds-forceplate/replay.py \
  --input /tmp/bds-standing/BDS00001.txt --out /tmp/bds-standing-offline
```

The first command downloads one 521,067-byte file and verifies its SHA-256. The second reads that same file offline. The output directory retains the upstream text and `comparison.json`. No subject demographics, complete study archive or extra analysis packages are needed.

| Comparison with the published CoP | X (forward) | Y (right) |
|---|---:|---:|
| Largest absolute difference, mm | 0.0000059201 | 0.0000059067 |
| RMS difference, mm | 0.0000029696 | 0.0000029359 |
| Frames outside their own rounding allowance | 0 / 6,000 | 0 / 6,000 |

At 0.010 s, the plate reports Fz = 539.066061 N, Mx = 5.383505 N·m and My = 43.064851 N·m. Those values give **(−79.8878915, 9.9867259) mm**; the published columns give **(−79.887890, 9.986730) mm**. As deliberate controls, reversing the X moment sign or reading the publisher’s centimetres as millimetres places all 6,000 frames outside the rounding allowance.

## Calculation and scope

The paper defines X as anterior-positive and Y as positive to the participant's right. Its forces and moments describe loading **on the plate**. Map these axes to a robot's verified fixture frame before comparing positions; a robot coordinate system may use left-positive Y. The publisher acquired calibrated force and moment channels at 100 Hz, low-pass filtered them at 10 Hz, then calculated CoP. The text file contains those processed channels. The reader converts the authors’ formulas `x = −My / Fz` and `y = Mx / Fz` from metres to millimetres. The published CoP is in centimetres, also converted to millimetres. The vertical force ranges from 536.262738 to 539.270459 N in this trial. [Acquisition, axes, formulas and file format](https://doi.org/10.7717/peerj.2648)

The released files print Fz, moments and CoP to six decimal places. Assuming nearest rounding, let `dF`, `dM` and `dC` each be half a unit of the last printed digit in their respective units (N, N·m, cm). For each axis and sample the conservative discrepancy bound in millimetres is `1000 × (dM × Fz + |M| × dF) / (Fz × (Fz − dF)) + 10 × dC`. All finite input decimals, divisions and bound comparisons use rational arithmetic. This allowance applies to reprocessing *the same published signals*. It does not measure physical accuracy, known-position validation or calibration uncertainty.

The reader calls `simtrail.weighing.project_vertical_resultant` with the published resultant and the corresponding first moments. The file does not contain four separate support loads, so the example does not invent corner readings, test the weight-station hardware or estimate center-of-mass height. A person standing quietly still has postural sway. No robot stability margin or production tolerance is inferred.

## Attribution and reproducibility

Credit to D. A. Santos and M. Duarte, *A public data set of human balance evaluations* (2016). The trial is `BDS/data/BDS00001.txt` in the authors' repository at `966a232eea2fea9c4a533c69af8e7968983cca4b`. The time column runs from 0.010 to 60.000 s in 0.010 s steps. SHA-256 of the unmodified input is `479a8ae24f0804c27a3b46166ec079f2f48db7fc85047ee4e46ed6bb93bd750b`. The distributed text data are licensed under CC BY 4.0. This repository contains the independent reader; it fetches the original trial on request. [Source trial](https://github.com/BMClab/datasets/blob/966a232eea2fea9c4a533c69af8e7968983cca4b/BDS/data/BDS00001.txt) · [Authors’ data guide](https://github.com/BMClab/datasets/blob/966a232eea2fea9c4a533c69af8e7968983cca4b/BDS/README.md) · [Data license](https://creativecommons.org/licenses/by/4.0/)
