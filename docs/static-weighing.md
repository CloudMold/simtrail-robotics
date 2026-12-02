# A robot can weigh the same and load its feet differently

A level, rigid weighing platform with at least three noncollinear measured support locations can estimate total mass and the horizontal point of action of the vertical load. Tare the assembled platform, read the loaded supports at rest, then unload and check the zero. Keep each channel and each independent placement. The published example uses two objects of equal nominal mass with different load distributions. [Compare the two placements](https://karekin.github.io/simtrail-robotics/static-weighing/) · [Generate their original files](../examples/static-weighing/README.md)

For net readings `wᵢ` and support coordinates `(xᵢ, yᵢ)`, the total is `Σwᵢ` and the point is `(Σwᵢxᵢ/Σwᵢ, Σwᵢyᵢ/Σwᵢ)`. A positive total and appropriate nonnegative vertical reactions are needed. Interpreting the result as the horizontal projection of the center of mass requires static equilibrium, a level frame, a rigid platform and no other external load path through a cable, clamp or hand. A horizontal weighing observation cannot give center-of-mass height, single-foot control performance or stability in motion.

## Prepare the method before using its results

```sh
simtrail weighing draft --model sample-robot --profile receiving --hardware-revision A \
  --configuration assembled --source hardware --min-setups 2 --out weighing-draft.json
```

Two placements here are an example choice. The method owner chooses the actual number. A new draft has an empty support list, missing instrument IDs and no approved tolerance. Fill the geometry in integer micrometres and the mass-related fields in milligrams. Specify the coordinate frame, fixture/revision, pose, payload and battery state. Record each instrument and its calibrated **net reaction uncertainty** and permitted zero drift. The registered maximum time span of a phase controls how far apart the individual channels may be observed. When the allowance or the actual timestamps are unknown, readings remain available for review.

Choose just the criteria needed for the method: `mass_mg`, `cop_x_um`, `cop_y_um`, and `margin_um`. For each, retain its owner-approved lower and/or upper bound and the source document. Use `reference` for a value that is only contextual. A CAD mass estimate or sole silhouette alone does not set an acceptance band. See the [file protocol and calibration documents](weighing-evidence.md).

```sh
simtrail weighing register --draft weighing-draft.json --unit-id unit-01 --run-id incoming-01 \
  --firmware release-01 --evidence-root . --qualification method-qualification.json --out registration.json
simtrail weighing worksheet --registration registration.json --expect-registration-sha256 "$REGISTERED_SHA" \
  --language en --out print-sheet.html
simtrail weighing prepare --registration registration.json --expect-registration-sha256 "$REGISTERED_SHA" \
  --evidence-root . --out capture-01
```

The registration command prints the original file SHA-256 and stable station policy digest. Retain the approved digest independently. The editable/printable HTML supports field work. The new acquisition folder contains a CSV with blank readings and a worksheet JSON. Put the **actual** instrument label, monotonic acquisition time, decimal reading and unit in each CSV row. Time values are nanoseconds relative to this acquisition's actual start (`recorded_at`, with timezone). Keep missing channels blank. A line number is not a timestamp. For a scale export, retain the original file and record how it maps to the supported columns. Select `operator_transcription` for readings entered from a display.

## Distinguish real contact from the supports of the scale

The scale reaction coordinates describe the measuring platform. For a foot-contact margin, separately capture the actual contacting region in the same XY frame and physical placement, for example with a qualified pressure-film method. A registered footprint has an identity, method, original coordinates and vertex-location uncertainty. A design polygon may supply a nominal margin but cannot qualify an actual contact margin. The signed margin is the distance to the nearest boundary segment, positive inside; the report widens its range for projection and footprint uncertainty. A near-zero result with an uncertainty interval crossing the limit requires review.

Use `weighing conditions` to bind observed setup conditions and their evidence. For example, record `--observe level true evidence/level-record.txt` when the fixture level was actually checked. Use `weighing footprint` with the original convex perimeter coordinate export (`--vertices-ref`), the method description and method document (`--method`, `--method-ref`), and the independently established `--vertex-error-um`. Both commands take the selected registration, its SHA, the generated `--form`, `--setup`, `--evidence-root` and a new `--out` path. In the worksheet JSON, enter the actual operator, recording method, acquisition start and relative file references for each setup. Each setup refers to its own placement photo and observations.

```sh
simtrail weighing record --registration registration.json --expect-registration-sha256 "$REGISTERED_SHA" \
  --form capture-01/worksheet.json --evidence-root . --out acquired.json
simtrail weighing evaluate --registration registration.json --acquisition acquired.json --evidence-root . \
  --index-out evidence-index.json --format html --out bench-report.html
simtrail weighing station-plan --registration registration.json --out stage.json
simtrail weighing receive --registration registration.json --acquisition acquired.json --evidence-root . \
  --station-plan stage.json --out station-capture.json
simtrail intake run station-capture.json --plan stage.json --evidence-root . --db ../quality.sqlite3
```

For a reinspection after adjustment, retain the original unit, approved policy and comparable configuration. Register a new run, remove and replace the load, and acquire fresh original files. Use `intake retest` with `--against latest` on the new capture. Missing foot-contact evidence can leave a valid independent mass measurement while the required margin remains pending. Multiple criteria derived from one acquisition are still one physical weighing.

## Check the mathematics on published data

The [BDS force-plate replay](../examples/bds-forceplate/README.md) uses all 6,000 published frames of one quiet-standing trial. It obtains the pressure-center coordinates from vertical force and the horizontal-axis moments using the source axes and units. Reversing the reference axis or reading centimeters as millimeters is detected. That comparison checks the calculation against the publisher's derived columns. Calibrating a particular robot fixture requires its own independent measurements.
