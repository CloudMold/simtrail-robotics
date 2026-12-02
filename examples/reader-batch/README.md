# One optical shutter, twenty trials

Run this fictional example from the repository root.

```sh
uv run python examples/reader-batch/generate.py /tmp/shutter-batches
```

Open `report.html` in any of the four scenario directories. The generator registers the trial list before drawing the first frame. It creates a small lamp and shutter in a shared grayscale image, generates two rounds of scripted annotations for each of two observers, then runs the normal batch evaluator. All four scenarios use a fictional **73 ms** inclusive deadline. Their results demonstrate the software on simulated acquisitions.

| Scenario | What the report shows |
| --- | --- |
| `p90-complete` | 80 readings cover 20 trials. The 18th lower and upper endpoints give a frame-level P90 of 30–50 ms. A 2 ms assumed error bound widens the interval to 28–52 ms. |
| `p95-overlap` | The 19th endpoints give 60–80 ms. The simulated interval of 58–82 ms overlaps the deadline. |
| `p90-missing` | Trial 20 was scheduled but never acquired. The report shows 19/20 eligible trials, 76/80 readings and no batch percentile. |
| `p90-unbounded` | Frame timing is measurable. The error bound is unknown, so the adjusted criterion is inconclusive. |

Each scenario directory is its evidence root. To replay the original frames and reader sheets from the generated files:

```sh
study=/tmp/shutter-batches/p95-overlap
uv run simtrail readers replay batch-index.json \
  --evidence-root "$study" --registration "$study/registration.json" \
  --registry /tmp/shutter-batches/station.sqlite3 \
  --expect-index-sha256 "$(cat "$study/batch-index.sha256")" \
  --format html --out "$study/replayed.html"
```

The registry records local registration time. The generated images, marks and timing results are reproducible. Every physical timing result in this synthetic example is inconclusive.
