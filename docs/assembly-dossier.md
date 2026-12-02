# Can this individual robot go to a human reviewer?

Use one dossier for one hardware revision, configuration and unit. A station receipt may pass and a replacement may look identical while the assembled robot still contains a different piece. The dossier brings the current station history, installed inventory and outstanding criteria into one read-only review.

## Try the relapse case

The [two-station example](../examples/assembly-review/README.md) uses a fictional assembly and synthetic readings. A labeled part fails, passes after correction, then fails on its next inspection. Its earlier snapshot remains intact. Replaying that snapshot against current station evidence shows the change and the affected requirement. [Open the example report](https://karekin.github.io/simtrail-robotics/dossier/)

## Freeze what this review covers

Record the model, hardware revision, configuration, actual unit ID and firmware policy. Declare every required item with a stage, owner and next action. If no method or acceptance limit has been approved, keep the requirement with a null binding and a specific pending reason. When a unit or a piece is still unknown, leave its identity null.

An executable requirement pins a named station, the SHA-256 of the entire quality plan, an exact check ID, profile and applicable firmware. The following produces requirements for all checks in the supplied station plan. For a piece-specific station supply the actual `--piece-id`. Passive component or isolated servo stations use their own explicit inapplicable-host-firmware label. Whole-unit firmware checks can use `@unit` when the unit firmware is frozen.

```sh
simtrail dossier station-rows receiving receiving-plan.json --prefix receipt \
  --owner 'Receiving inspector' --next-action 'Check the latest original measurements' \
  --firmware 'not-applicable:passive-part' --piece-id part-017 --out receiving-rows.json
```

For context such as design studies and training exercises, use `--use reference` and, where applicable, `--evidence-unit-id` for the reference specimen. Reference rows have their own counts. A design check can instead be an explicit blocking prerequisite. Neither type supplies a hardware measurement.

Combine the reviewed requirement lists with `dossier assemble`. Set `--configuration-requirement-id` to the unit-level installation-inventory requirement and `--configuration-sha256` to the SHA-256 of the separately approved build-definition file. These bindings must lead to actual original installation evidence before the unit can be presented as ready.

```sh
simtrail dossier assemble receiving-rows.json unit-rows.json outstanding-rows.json \
  --model demo-assembly --hardware-revision A --configuration 'assembly revision A' \
  --unit-id unit-01 --firmware-mode exact --firmware 1.2 \
  --configuration-requirement-id unit.installation --configuration-sha256 "$BUILD_DEFINITION_SHA256" \
  --out unit-plan.json
simtrail dossier pin unit-plan.json
```

Keep the **canonical plan digest** printed by `pin` or `assemble` independently. Formatting-only changes can alter the original file digest while preserving the canonical plan digest. A changed requirement, identity or evidence binding requires a new review pin. The quality owner is responsible for approving the completeness of this list.

## Attach the actual installed inventory

The expected build definition lists the slots, part IDs and sides; it can also specify piece or lot IDs. The actual worksheet starts with blank observed part IDs and actual identity fields. Preserve what was found, including a mismatch. Each assembled piece and the unit label require a corresponding original photo or a distinguishable region in an original photo. [Installed inventory and photo regions](as-built.md)

```sh
simtrail dossier fit-worksheet build-definition.json --expect-configuration-sha256 "$BUILD_DEFINITION_SHA256" \
  --evidence-root . --source hardware --out installation-worksheet.json
# Fill the returned worksheet using the unit and installed-piece labels at the station.
simtrail dossier fit-record installation-worksheet.json --expect-configuration-sha256 "$BUILD_DEFINITION_SHA256" \
  --evidence-root . --out installation.json
simtrail dossier fit-check build-definition.json --expect-configuration-sha256 "$BUILD_DEFINITION_SHA256" \
  --installation-ref installation.json --expect-installation-sha256 "$INSTALLATION_SHA256" \
  --source hardware --unit-id unit-01 --run-id fit-01 --evidence-root .
```

In the editable worksheet, a photo is a path relative to the evidence root, or an object with a `ref` path and a `region` array. The compiler hashes the selected original files. Use `fit-capture` with the same subject, digests and root, plus `--quality-plan installation-station.json --check installation --out capture.json` to prepare the normal intake capture. The selected station records a boolean at `/inspection_complete`: this says that the inventory was submitted. The dossier separately reopens the installed inventory, checks the expected unit, current run and frozen design, checks the slots and verifies whether the tested pieces are among those installed.

## Review from trusted local stations

Choose the local paths independently of the checklist and returned captures. In the example below `receiving` and `installation` are symbolic station names. The paths resolve relative to this configuration file. Batch stations can also specify their separate `registry`.

```json
{
  "receiving": {"ledger": "receiving/ledger.sqlite3", "evidence_root": "receiving/originals"},
  "installation": {"ledger": "assembly/ledger.sqlite3", "evidence_root": "assembly/originals"}
}
```

```sh
simtrail dossier review unit-plan.json --expect-plan-sha256 "$PLAN_SHA256" --stations stations.json \
  --format html --out unit-review.html
mkdir -p reviews
simtrail dossier snapshot unit-plan.json --expect-plan-sha256 "$PLAN_SHA256" \
  --stations stations.json --out reviews/unit-01-first
simtrail dossier recheck reviews/unit-01-first --expect-receipt-sha256 "$SNAPSHOT_SHA256" \
  --stations stations.json --out recheck.json
```

Use a new destination for each snapshot. Keep its printed receipt digest separately, and retain station databases, registrations and original measurements. The snapshot contains the frozen checklist, JSON report and printable HTML. The station path configuration and the raw measurement files are separate. HTML defaults to Chinese; `--language en` produces English.

Check each row’s evidence method: a JSON pointer can confirm a number in a saved report. To reproduce a mesh measurement from the binary STL, use a source-backed mesh rule and retain that exact file.

The reader follows the current comparable records, checks the archival hashes and re-evaluates the original observations. A later failure or conflicting chain cannot be hidden by supplying an earlier passing record. If a selected row passes but the full bound station report fails or is incomplete, it cannot clear the whole unit. The auditor reads each selected SQLite ledger in a read transaction. A distributed set of workstations does not share a single atomic clock. For formal review, retain the station exports and time of collection. “Latest” refers to the operator-selected ledgers. A station export that omits a later inspection cannot reveal that omission by itself. Retain independent station handover receipts to establish which exports were current.

| Result | Meaning |
| --- | --- |
| `BLOCKED` | A required failure or applicable station failure needs investigation. The physical and design conclusions are reported separately. |
| `HOLD` | A requirement, original file, identity, firmware or configuration proof remains unresolved. |
| `EVIDENCE_ONLY` | The supporting exercise has evidence to review but supplies no physical acceptance. |
| `READY_FOR_HUMAN_REVIEW` | The frozen requirements and installed configuration have acceptable evidence for the identified unit. A responsible reviewer makes the disposition. |

A successful `review` command means a report was produced; read its status. `recheck` exits 0 for an unchanged report, 1 if the archived files are intact but today's recomputation differs, and 2 for an invalid command or unverifiable snapshot. A changed result can reflect a new measurement, a missing original or an evaluator change. The old snapshot stays unchanged.

## Hand a frozen snapshot to another workstation

A transfer ZIP can contain the four files of a saved snapshot under `snapshot/`, a receiver-specific `stations.json`, the applicable SQLite backups, and the original files needed by the recorded checks. Use relative locations inside the package. Copy a live SQLite database with SQLite's backup interface or use a consistent closed export; an isolated main database file may omit transactions still in its write-ahead log. Keep the expected ZIP SHA-256 and snapshot receipt SHA-256 independently of the transfer.

With the appropriate SimTrail installation on the receiving workstation, run the [standalone receiver script](../scripts/replay_offline_snapshot.py). It verifies the archive, extracts into a new folder and recomputes the review from there. Specify the receiving virtual environment's Python explicitly if it differs from the interpreter running the script.

```sh
python3 scripts/replay_offline_snapshot.py station-evidence.zip --out received-unit-01 \
  --expect-zip-sha256 "$TRANSFER_SHA256" --expect-receipt-sha256 "$SNAPSHOT_SHA256" \
  --python /path/to/receiving-environment/bin/python
```

Exit 0 means the frozen inputs and current evidence reproduce the saved review. Exit 1 retains the intact snapshot and the changed review in `current.html` and `recheck.json`. Exit 2 means the transfer, configuration or verifier could not be validated. An unchanged review can still contain an open failure or an uninspected machine. Replaying this package can only account for station records included in the export.
