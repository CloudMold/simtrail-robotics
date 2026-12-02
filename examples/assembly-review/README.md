# Does the repair hold? 同一台装配的修后复查

A part can pass after rework and fail again on the next inspection. Follow one fictional shutter assembly through two stations, one measuring a labeled step block and the other checking the identity of an isolated drive. All input measurements and serial responses are synthetic. Each scenario has a real local SQLite ledger and its own copies of the original evidence.

同一件台阶块按初检、返修、再次超限留下三份档案。把修好时保存的整机报告拿到最终状态复核，能同时看到旧报告仍完整、最新证据已改变判断。七种情形都保留实物验收待定。 [中文报告](relapse.zh.html) · [English report](relapse.en.html)

From the repository root, generate all seven cases in a new directory and open its bilingual `index.html`.

```sh
uv run --locked --python 3.11 python examples/assembly-review/generate.py .local-station/assembly-demo
```

| Case | Observation | Dossier result |
| --- | --- | --- |
| `01-missing` | The drive matches. No dimensional inspection is in the ledger. | HOLD |
| `02-fault` | The same labeled block measures 32.21 and 32.24 mm on X. The upper limit is 32.10 mm. | BLOCKED |
| `03-repaired` | On two fresh placements the repaired block measures 32.01 and 32.02 mm. The same assembly now meets both synthetic checks. | EVIDENCE_ONLY |
| `04-relapse` | A third inspection of the same block records 32.23 and 32.26 mm. The latest result supersedes the earlier pass. | BLOCKED |
| `05-tampered` | A copy of the passing ledger is intact. One indexed placement image has different bytes. | HOLD |
| `06-wrong-model` | A separately labeled replacement is registered for model 1200. Its isolated responses identify model 1190. The replacement has its own initial inspection and plan. | BLOCKED |
| `07-hardware-required` | The review calls for hardware evidence. The available station records are synthetic. | HOLD |

**Reopen a dossier.** Each case contains `plan.json`, the frozen plan digest, `stations.json`, the ledger, both stations' original files and standalone English and Chinese reports. Read it again after moving the entire case folder.

```sh
demo=.local-station/assembly-demo
scene="$demo/04-relapse"
uv run --locked --python 3.11 simtrail dossier review "$scene/plan.json" \
  --expect-plan-sha256 "$(cat "$scene/plan.sha256")" --stations "$scene/stations.json"
```

**Check an earlier decision.** Replay the earlier passing snapshot against the later stations. The result reports `snapshot_integrity=VERIFIED`, `review_comparison=CHANGED`, and the current status `BLOCKED`. The earlier report still records `EVIDENCE_ONLY`. The command exits 1 when the review changes.

```sh
earlier="$demo/03-repaired"
uv run --locked --python 3.11 simtrail dossier recheck "$earlier/snapshot" \
  --expect-receipt-sha256 "$(cat "$earlier/snapshot.sha256")" --stations "$scene/stations.json"
```

The exercise distributes the pins together with the examples to make local replay easy. In an actual inspection, retain the approved plan and snapshot digests independently. Rebuilding the exercise creates new archival timestamps and record IDs. The measurements and expected decisions are reproducible.
