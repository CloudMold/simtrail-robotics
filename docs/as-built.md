# Match installed pieces to the frozen assembly configuration

An incoming inspection identifies a loose piece. To show where it went, retain the assembly serial, individual piece labels, slot names, installation record and original photographs. SimTrail checks the documented assignments and returns each expected slot, including any missing one.

Freeze a configuration JSON file with schema `simtrail.as-built-config/1`, the `model`, `hardware_revision`, `configuration` and a `slots` array. Each slot contains `slot_id`, `part_id`, `side`, `piece_id` and `lot_id`. A null expected piece or lot allows the operator to record the individual actually installed. Every installed piece and its lot still need identifiers. A factory traveller or temporary physical tag can provide a traceable individual ID. Keep the configuration file’s SHA-256 independently of the installation record.

The installation record uses schema `simtrail.as-built-installation/1` and the following fields.

| Field | What to enter |
| --- | --- |
| `configuration_document` | Evidence-root-relative `ref` and the SHA-256 of the exact configuration file. |
| `source`, `unit_id`, `model`, `hardware_revision`, `configuration`, `firmware` | Observed assembly identity and firmware. Use `hardware` for an actual inspection or `synthetic` for an exercise. Firmware may be null where inapplicable. |
| `run_id`, `recorded_at`, `operator_id`, `inspection_complete` | Run and operator identifiers, timezone-aware observation time and a boolean confirming the record was completed. |
| `assembly_label` | Original PNG or JPEG showing the assembly tag, referenced by `ref` and `sha256`. |
| `placements` | Each observed `slot_id`, `part_id`, `side`, `piece_id`, `lot_id` and `installed_photo`. Show the installed position and its associated label in the original photo. |

## Use one photograph for several labels

A clear photograph can show an assembly tag and several installed pieces together. Keep the original file and assign each subject its own labelled area. For example, in a 1600 × 1200 image one slot might reference:

```json
{"ref":"photos/assembled.png","sha256":"<SHA-256 of the original file>","region":[180,260,400,210]}
```

The four integers are the left edge, top edge, width and height in the original stored pixel matrix, before any display rotation or resizing. A reference without a region uses the whole image. Both the assembly tag and component photos accept regions. Distinct regions may touch at their edges. Overlapping regions, one whole photo used twice, or identical decoded crops reused in different files leave the affected evidence inconclusive. A reviewer should open the full image and confirm the selected region identifies the label, its installed position and the indicated unit. Hash and region checks establish file integrity and separation; they do not recognize the text or certify physical installation.

Use `as_built.evaluate(config_ref, evidence_root=root, expected_config_sha256=pin)` before the unit arrives to list unverified slots. For a completed record, bind the record file to the station observation via `evidence: {"ref": ..., "sha256": ...}`. The station boolean rule selects `/inspection_complete` and expects true. In the dossier select that specific requirement plus the independently frozen configuration digest. The specialized replay reopens the installation record, design and photographs and compares the expected unit and run with the station identities. A corroborated wrong part, side or assigned piece fails the documented configuration check; missing identifiers or unverified evidence stay inconclusive. The dossier retains the final human review.
