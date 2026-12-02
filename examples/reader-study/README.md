# Can two readers agree on when a slider moved?

A lamp turns on beside a sliding block. Mark the first lit frame, then mark the first frame where the block crosses the fixed ticks. A blurred edge makes the answer depend on which frame a reader chooses. This example generates the actual grayscale images for four fictional recordings and repeats the readings with two scripted readers.

From the repository root, generate the study into a new or empty directory.

```sh
uv run --locked --python 3.11 python examples/reader-study/generate.py .local-station/reader-demo
```

Open one file under `blind/` for each reader and round. Each HTML file includes the frames and works offline. For a hands-on exercise, give each person only their assigned file, keep rounds separate and save their exported annotations in a fresh folder. Keep `responses/` and `expected.json` with the study coordinator. They contain the scripted answers and results. `plan.json` freezes the instructions, study deadline and source digests. `evidence/` holds the original synthetic frame sequences.

To replay the scripted readings using the same command that evaluates returned annotation sheets, run the following from the repository root.

```sh
study=.local-station/reader-demo
uv run --locked --python 3.11 simtrail readers compare --plan "$study/plan.json" \
  --evidence-root "$study/evidence" "$study"/responses/*.json \
  --format html --out "$study/report.html"
```

The fictional camera takes a frame every **40 ms**. The example deadline is **135 ms**. SimTrail also considers the preceding frames when bounding the elapsed time. The table lists the expected result in reader A round 1, A round 2, B round 1, B round 2 order.

| Recording | What the reader sees | Scripted results |
| --- | --- | --- |
| Clear | The slider crosses the line in one sharp step. | Four PASS, with an elapsed interval of 40–120 ms. |
| Boundary | A faint edge smears across the line before the solid edge passes it. | PASS, INCONCLUSIVE, FAIL, INCONCLUSIVE. Each reader shifts by 40 ms on the second pass. The largest difference between readers in the same round is 120 ms. |
| Late | The lamp is already lit for several frames before the slider moves. | Four FAIL, with an elapsed interval of 200–280 ms. |
| Obscured | A cover hides the slider while the lamp remains visible. | Four INCONCLUSIVE. The response marks stay blank. |

All four answer sheets are present. Twelve of the sixteen readings yield a timing interval, so the report is **INCOMPLETE** and counts four missing readings. Two intervals in the boundary case cross the deadline. The example demonstrates software behavior with deliberately different scripted observations. Assessing real people or devices requires independently collected readings.
