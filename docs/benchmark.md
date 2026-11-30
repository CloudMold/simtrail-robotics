# Reproducing a mission

Give a robot an ordered set of destinations in a small arena. The question is concrete: did it visit the requested places in order, and what happened on the way? Keeping a run makes it possible to review an experiment even if the original machine is offline.

## Where learning enters the experiment

1. The offline language compiler uses a labeled bilingual phrase set and character n-gram similarity to turn supported English or Chinese instructions into named goals. The ordered list is inspectable before judging the robot's performance. If a phrase is unsupported, try a simpler instruction or contribute a labeled example.
2. The `direct` baseline aims toward the current goal. The `astar` planner searches an occupancy grid that accounts for robot clearance. Both produce commands for a robot moving in MuJoCo. The rover uses wheel control. The optional Go2 controller translates commands and simulated observations into joint targets using a pretrained locomotion policy.
3. MuJoCo advances the physical state and solves contacts. A browser replay displays samples of that run. Replaying the samples does not run the policy again. [MuJoCo computation guide](https://mujoco.readthedocs.io/en/stable/computation/index.html) · [Go2 model](https://github.com/google-deepmind/mujoco_menagerie/tree/79a68d43c43bf2a2b281495be4c0fe7759506db2/unitree_go2) · [Pretrained controller](https://github.com/fan-ziqi/rl_sar/tree/376d42c9b128f963ab08579762d5a216a976ce39/policy/go2/robot_lab)

## Compare the planners

```sh
uv run simtrail run "Visit blue, then amber, and return home" --seed 7 --robot rover --planner direct --out direct.json
uv run simtrail run "Visit blue, then amber, and return home" --seed 7 --robot rover --planner astar --out astar.json
uv run simtrail verify astar.json
```

Open an exported run in the viewer to scrub through the approach to a wall or the final target. To independently rerun the experiment, use the same SimTrail revision and locked dependencies. The verifier checks the recorded run and executes its configuration again. A reproducible failed mission is valuable evidence. See the final stop reason and visited goals for the task outcome.

| Output | How to read it |
| --- | --- |
| `success`, `reached`, `reason` | Whether the complete ordered mission passed, the completed portion and the reason the episode ended. |
| `collisions` | Number of recorded collision episodes between the robot and the arena walls or obstacles. Ground contact is expected. |
| `distance_m` | Simulated horizontal path length, in metres. A robot that stops at a wall may travel a shorter distance than one that finishes. |
| `sim_seconds` | Elapsed time on the simulation clock. The host computer may take more or less wall time to run the episode. |

The controller advances every 20 ms. Replay frames sample the path at 10 Hz and include the terminal state. Positions are in metres, yaw is in radians, and positive yaw turns from +X towards +Y. A goal is reached within 0.16 m. The episode stops on the first obstacle or wall contact, fall, unreachable route or timeout. The total time budget is 40 simulated seconds per requested goal.

## Reference observation

On SimTrail 0.1.0 with MuJoCo 3.3.7, the command above produced these seed-7 measurements on macOS. Each result was independently rerun and verified on the same machine.

| Robot | Planner | Final reason | Completed goals | Contacts | Distance | Simulated time |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Rover | Direct | Collision | 0/3 | 1 | 0.63 m | 1.30 s |
| Rover | A* | Completed | 3/3 | 0 | 10.63 m | 27.92 s |
| Rover | Q-learning | Completed | 3/3 | 0 | 10.98 m | 33.20 s |
| Wide rover | Direct | Collision | 0/3 | 1 | 0.58 m | 1.22 s |
| Wide rover | A* | Completed | 3/3 | 0 | 11.21 m | 31.56 s |
| Wide rover | Q-learning | Completed | 3/3 | 0 | 11.37 m | 32.78 s |
| Go2 | Direct | Collision | 0/3 | 1 | 0.39 m | 0.98 s |
| Go2 | A* | Completed | 3/3 | 0 | 14.32 m | 43.24 s |
| Go2 | Q-learning | Policy stalled | 2/3 | 0 | 11.30 m | 36.68 s |

### Why publish a failed learned run?

The navigation learner updates a separate tabular policy per destination. A deterministic exploration budget of 153,600 sampled grid transitions per destination and 32 fixed probe starts make its progress inspectable. Training uses the known room geometry, robot footprint and rewards. The probes measure performance on that same room; they do not establish generalization to unseen rooms.

For Go2 on seed 7, every goal policy reached 32/32 grid probes after training, yet the physical episode completed only two destinations. On the return trip, the measured body pose was outside the grid's conservative clearance at replanning time. The policy could no longer extract a safe route from there. The physical contact counter remained zero. The JSON records both outcomes so a proposed tracking or planning fix can be tested against the same case.

To regenerate the nine published experiments with local Go2 assets installed, run `uv run --extra go2 python scripts/refresh_examples.py --with-go2`. Regeneration includes an independent verification of every file.

We repeated the same ordered mission on seeds 0, 7, 11, 42 and 99. Both rover profiles completed all five runs with A*. Both profiles met an obstacle on all five direct runs. The seeds vary a small family of arena layouts. These observations describe that fixture and those controllers.

## A comparison others can repeat

Choose the prompt, robot, seed list and time budget before examining outcomes. Hold the compiled goals and the robot constant when comparing planners. Publish the number of completed missions over all seeds, the failure reasons, and the path length and time on completed missions. Record the code revision and dependency versions with the results. For rollout onto a second robot, repeat the same protocol and identify any changes in footprint or control limits. The conclusions apply to these simulated bodies and conditions. Hardware performance needs separate measurement.
