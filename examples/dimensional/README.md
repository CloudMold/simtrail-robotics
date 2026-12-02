# Can a reworked part come back into tolerance?

Inspect a fictional left-hand stepped block before and after material is removed from its end face. Run one command from the repository root, using a new output directory.

```sh
uv run --locked python examples/dimensional/generate.py /tmp/step-block-inspection
```

Open **worksheet.html** to try the offline form. **cad/left-guide.html** and **cad/right-guide.html** show end, front and top projections of the two original meshes. Both blocks span 32 × 14 × 8 mm. Their steps face opposite directions. The drawing and dispatch record bind the selected side to its own file digest. An overall length, width and height measurement alone cannot identify handedness on a physical bench.

## Five receipts from the same exercise

The script creates the tolerances, instrument assumptions, two illustrated placements per axis and decimal caliper readings locally. No download or physical device is needed after dependency installation. The fictional X limit is 31.90–32.10 mm. Here the instrument's stated uncertainty expands each reading by 0.02 mm in each direction.

| Receipt | X readings (mm) | X result | What happened |
| --- | --- | --- | --- |
| before | 32.21, 32.24 | FAIL | Both expanded readings are wholly above 32.10. |
| after | 32.01, 32.02 | PASS | Each interval fits. Y and Z also pass. The ledger links this new run to the same piece and original plan. |
| pending | 32.01, 32.02 | INCONCLUSIVE | The engineering limits and approval are absent. All six raw readings and placement IDs remain available. |
| split | 32.20, 31.98 | INCONCLUSIVE | One placement is above the band and one is inside. Averaging would hide the disagreement. |
| boundary | 32.09, 32.10 | INCONCLUSIVE | The first interval reaches 32.11. The second reaches 32.12. Each crosses the upper limit. |

Each directory has its registration, acquisition, pictures and **report.json**. The **after/ledger-entry.json** comparison identifies the resolved check and the parent record. **results.json** lists the digest of each replay index. All five results have `source: synthetic` and `physical_status: INCONCLUSIVE`. The setup images are drawings, the supporting documents are exercise inputs and no physical hardware has been inspected.

## Replay after a handoff

Move or copy the whole generated directory together. This command recomputes the post-rework decision from the original mesh, registration, linked documents, pictures and readings. Save the expected digest separately when handing evidence to someone else.

```sh
demo=/tmp/step-block-inspection
digest=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["after"]["index_sha256"])' "$demo/results.json")
uv run simtrail dimensions replay after/index.json --evidence-root "$demo" --expect-index-sha256 "$digest"
uv run simtrail intake history example-assembly --source synthetic --db "$demo/ledger.sqlite3"
```

## Take a blank sheet to your own bench

Start a fresh station directory with your real part and side, dispatched STL and scale, approved absolute limits, instrument uncertainty and calibration, and actual lot and piece IDs. Use `dimensions sheet` with that registration. The standalone HTML records readings and setup photographs offline and exports the acquisition JSON. Preserve the original photographs under the chosen relative paths. The demo sheet remains bound to the synthetic example. Follow the [receiving workflow](../../docs/dimensional-receiving.md) to create your registration, export the blank sheet, inspect, archive and retest.
