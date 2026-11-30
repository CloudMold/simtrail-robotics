# Run the pretrained Unitree Go2 policy

Go2 gives the same waypoint mission a different body. At 50 Hz a frozen neural network turns the robot's measured state and a velocity request into targets for twelve leg joints. MuJoCo integrates actuator torques and contacts. The mission planner only sees the resulting pose. The browser replay renders the recorded result without running Torch or the physics engine.

## Install and run

Use Python 3.11–3.13 on a system that supports PyTorch and MuJoCo. From the repository:

```sh
python -m pip install -e '.[go2]'
python -m simtrail.go2 fetch
simtrail run "Visit blue, then amber, then return home" --robot go2 --seed 7 --out go2-run.json
simtrail verify go2-run.json
```

The fetch command installs approximately 0.8 MB of model, policy and license data, in addition to the Python dependencies. It verifies each file's SHA-256 before making it available. It reuses valid files and can replace damaged cached files. The default path is `~/.cache/simtrail/go2-v1`, or set `SIMTRAIL_CACHE_DIR` to choose a cache root; `XDG_CACHE_HOME` is supported. A regular simulation never downloads anything. The pretrained actor enables inference; the training optimizer and training environment state are not part of the artifact.

## What the simulator measures

The robot starts in the arena's designated start pose with the feet resting on the floor. It reads body angular velocity, the gravity direction in the body frame, commanded forward/lateral/yaw velocities, joint position offsets, joint velocities and its previous action. The 45 numbers enter the original TorchScript actor. Its 12 outputs move position targets in policy leg order (front-right, front-left, rear-right, rear-left; hip, thigh, calf). SimTrail uses model joint names to resolve positions and actuators so MJCF array order can differ.

The controller takes four 5 ms physics steps per policy inference, with proportional gain 20, velocity damping gain 0.5 and simulated motor torque capped at 23.5 N·m. The global planner's footprint includes room for four legs. On seed 7, one local CPU run reached blue, amber and home with the A* planner in 43.24 simulated seconds, with 14.32 m traveled and no obstacle contacts. The direct planner stopped on a contact at 0.98 s. These values illustrate one seed and software configuration, not a real robot test.

The model uses the original explicit mass, inertia, joint and collision components. SimTrail drops visual-only mesh elements before compiling, places the body in the same navigation arena as the rovers and uses the flat-ground actor settings for timestep, damping and friction. No mesh download or offscreen renderer is needed. This adapter provides local simulation, with no device communication interface.

## Provenance

| Input | Fixed public source | License |
| --- | --- | --- |
| Unitree Go2 bodies, inertias and collisions | [MuJoCo Menagerie Go2 MJCF](https://github.com/google-deepmind/mujoco_menagerie/blob/79a68d43c43bf2a2b281495be4c0fe7759506db2/unitree_go2/go2.xml) | [BSD-3-Clause, HangZhou YuShu TECHNOLOGY CO.,LTD.](https://github.com/google-deepmind/mujoco_menagerie/blob/79a68d43c43bf2a2b281495be4c0fe7759506db2/unitree_go2/LICENSE) |
| Pretrained walk policy and observation/action mapping | [Ziqi Fan, rl_sar robot_lab actor](https://github.com/fan-ziqi/rl_sar/tree/376d42c9b128f963ab08579762d5a216a976ce39/policy/go2/robot_lab) · [joint order and timing](https://github.com/fan-ziqi/rl_sar/blob/376d42c9b128f963ab08579762d5a216a976ce39/policy/go2/base.yaml) | [Apache-2.0](https://github.com/fan-ziqi/rl_sar/blob/376d42c9b128f963ab08579762d5a216a976ce39/LICENSE) |
| Dynamics reference | [rl_sar_zoo Go2 MJCF](https://github.com/fan-ziqi/rl_sar_zoo/blob/7dd30bdc7806898950b354260655d5a7f0ce844e/go2_description/mjcf/go2.xml) | Reference for parameter values |

The precise upstream SHA-256 values and filenames are recorded in [the adapter](../simtrail/go2.py). The two upstream licenses are delivered unchanged alongside their original files in the local cache.
