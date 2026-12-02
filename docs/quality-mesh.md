# Inspect a binary STL before physical inspection

Start with the exact file sent for review. This offline command records its SHA-256, triangle count, axis-aligned bounds and edge defects. It needs only Python's standard library. Keeping the original and its report lets a second reviewer reproduce the findings on the same bytes.

```sh
python -m simtrail.quality_mesh part.stl --out original.json
python -m simtrail.quality_mesh part.stl --remove-repeated-vertices-to candidate.stl --out changes.json
python -m simtrail.quality_mesh candidate.stl --out candidate.json
```

Omit `--out` to print JSON. Use new paths for each output. Only the optional second command produces a new mesh. Open that candidate in the design tool and review it before selecting any revision for fabrication.

## Reading the report

| Field | Interpretation |
| --- | --- |
| `sha256`, `triangle_count` | Hash of all source bytes and number of declared triangle records. An empty file, incomplete face, trailing data or nonfinite vertex coordinate stops the audit. |
| `bounds.min`, `bounds.max` | Minimum and maximum X, Y and Z across all exported vertices. STL coordinates carry no physical unit or orientation convention. |
| `repeated_vertex_faces`, `zero_area_faces` | A repeated vertex makes a zero-area face. Three distinct points on the same straight line also have zero area. Both counts use exact numerical values of the exported binary32 coordinates. |
| `edge_count`, `boundary_edges`, `nonmanifold_edges` | Unique undirected edges, edges incident to exactly one face and edges incident to more than two faces. `non_two_incident_edges` sums the latter two counts. |
| `orientation_imbalanced_edges` | Edges with unequal numbers of forward and reverse face traversals, including boundaries. `two_incident_orientation_imbalanced_edges` isolates shared edges traversed twice in the same direction. |
| `retained_records_sha256` | Hash of the original 50-byte triangle records with three distinct vertices, in original order. It includes stored normals and attribute words. |

The top-level edge counts exclude triangles with a repeated vertex and include collinear triangles whose three vertices are distinct. Vertices join only where all three exported coordinates are numerically equal. Positive and negative zero compare equal. No tolerance welds nearby coordinates. Edge directions come from face vertex order. Stored normal vectors do not enter the tests.

`raw_edges` repeats the edge counts over every traversal of every original triangle, including edges from a vertex back to itself (self-loops). For reproducibility, equal endpoints contribute −1 to the direction balance. `self_loop_edges` counts distinct such loops and `self_loop_traversals` counts their occurrences. A self-loop may account for a raw boundary or orientation anomaly without representing a physical hole. `raw_edges_without_self_loops` removes only those loops and retains the other traversals on repeated-vertex faces. Compare all three populations when inspecting a change.

## What changes in a candidate

The writer copies the 80-byte header, updates the face count, and removes only faces with a repeated vertex. The report lists the zero-based original face indexes removed. A second parse verifies the ordered digest of retained triangle records and every directed edge incidence before publishing the candidate to an unused path. An empty candidate is rejected. Bounds can change when a removed face included an isolated point. The source hash, candidate hash and change record belong together.

Use these metrics as digital design evidence. An edge count cannot establish global self-intersection, shell nesting, wall thickness, feature tolerance, printability or material performance. Physical dimensions and assembly quality need separate measurements.

## Repair a collinear seam and prove what changed

Sometimes all three vertices of a face are different, yet lie exactly on one straight line. Simply deleting that face can leave one long edge on one side of a seam and two shorter edges on the other. They cover the same line in space but do not join as edges of the triangle mesh.

```sh
simtrail mesh audit received.stl --out original-audit.json
simtrail mesh repair received.stl --out local-candidate
simtrail mesh verify received.stl local-candidate/candidate.stl \
  --edits local-candidate/edits.json --out second-check.json
```

The repair uses the source's existing interior vertex to split the neighboring positive-area triangle into two. Their union covers the same original triangle with the same winding. The exact collinearity and strictly interior position are checked on the coordinates stored in the binary STL. Unchanged triangle records keep their byte sequence and order. The repair also removes repeated-vertex faces. The input and all preexisting output paths are preserved.

A new bundle contains `candidate.stl`, `edits.json` and `verification.json`. Keep the original source alongside these files. A second reviewer can run the verification command independently. It reads both meshes and the edit map, checks which records survived, reconstructs eligible local replacements and checks the resulting topology. Altering an unrelated face or pairing a candidate with a different revision invalidates that evidence.

The candidate must have no zero-area faces or duplicate triangles, two oppositely oriented incidences at each edge, a connected ring at each vertex and the original bounds. Ambiguous neighbors, conflicting subdivisions or unsupported geometry stop candidate production. The command requires a defect it understands. Use `mesh audit` to inspect meshes that need no repair.

These checks establish properties of the exported triangle surface. They cannot establish wall thickness, freedom from global self-intersection, dimensional tolerances or printer behavior. For fabrication, keep the chosen candidate digest with the slicer configuration and supplier job. Compare cross-sections or toolpaths on the intended profile and retain the measured part when it arrives.

[Try the self-contained synthetic example](../examples/mesh-repair/README.md)

## Keep the other components tied to their original versions

Given a baseline directory with two STL files, the following example freezes an unchanged cover and a repaired body. The edit map contains byte-level evidence specific to the repaired part. Use each path relative to its directory, and list every STL in the reference set.

```sh
simtrail mesh-delivery manifest --baseline original-parts \
  --unchanged cover.stl --repair body.stl local-candidate/edits.json --out parts.json
simtrail mesh-delivery verify parts.json --baseline original-parts --candidate proposed-parts \
  --mode complete --expect-manifest-sha256 "$APPROVED_MANIFEST_SHA256" --out receipt.json
```

In **complete** mode the candidate directory must supply every registered file. In **overlay** mode it supplies the declared repaired files at their registered paths and the report identifies the unchanged files as inherited from the verified baseline. Keep the independently recorded manifest digest with the engineering decision. This lets a reviewer recognize a different manifest even if it and the replacement files are internally consistent. Document the source release, approval, actual dispatched bytes and supplier job separately.

## Compare what the slicer actually wrote

Slice the original and candidate with the same software, orientation, printer, material and profile. For ordinary text G-code, run:

```sh
simtrail mesh compare-slices original.gcode candidate.gcode --out commands.json
```

The comparator hashes the full files and compares the ordered non-comment commands, preserving motion, extrusion, temperature, speed and other recognized settings. The first differing command and its input line numbers help locate discrepancies. Prusa-style layer markers can delimit per-layer summaries. A different command spelling, print order or progress-display setting can change the result without changing printed geometry. An identical non-comment sequence says nothing about machine calibration, material or actual print quality. This command reads files locally.

## Recompute an inspection criterion from the original STL

A station can freeze a numerical mesh criterion against a particular digital revision. For example, a candidate expected to contain no zero-area faces can use this entry in the quality plan's `checks` array. Replace `<approved STL SHA-256>` with the independently recorded, lowercase 64-character digest of the original binary STL.

```json
{
  "id": "surface.zero_area",
  "kind": "numeric",
  "label": "Zero-area triangles",
  "basis": "Approved candidate geometry review",
  "source": "digital-design",
  "unit": "count",
  "stat": "all",
  "min_samples": 1,
  "upper": {"value": 0, "inclusive": true},
  "evidence_schema": "simtrail.quality-mesh/1",
  "evidence_pointer": "/zero_area_faces",
  "mesh_sha256": "<approved STL SHA-256>"
}
```

In the corresponding capture observation, record `values: [0]` only if zero was actually observed. Set `evidence.ref` to the binary file, such as `parts/left-foot.stl`, relative to the station's evidence root. Set `evidence.sha256` to that same approved digest. Evaluation and archive recheck safely open that STL, recompute the audit, compare the exact single integer observation and then apply the quality plan's limit. A truthful nonzero count can therefore yield `FAIL`. A missing file, different revision, JSON summary substituted for the STL, or disagreement with the original count yields `INCONCLUSIVE`.

Allowed pointers select top-level `triangle_count`, `repeated_vertex_faces` or `zero_area_faces`; edge counts can also be selected at the top level, under `/raw_edges`, or under `/raw_edges_without_self_loops`. Examples include `/boundary_edges`, `/raw_edges/non_two_incident_edges`, and `/raw_edges/self_loop_edges`. Bounds, arbitrary metadata and whole arrays cannot act as count criteria. Multiple checks on the same relative file share one audit during an evaluation. The local station accepts up to one million binary STL triangle records per file. Successful evidence is labeled `reaudited_original_stl` and remains digital-design evidence.

A previous plan that selected a field in a saved JSON report still has its original JSON-field semantics. Freeze a separately versioned station plan and acquire a new baseline to upgrade a checked part to original-STL replay.

## Measure a section boundary in assembly coordinates

Two components can meet at their attachment and have a gap lower down. Measure a specified Z plane through the two original parts to see the boundary distance at that height. Both meshes must already be in the same assembly frame and scale. An STL has no built-in length unit; `--unit mm` labels coordinates whose unit you have independently confirmed.

```sh
simtrail mesh section body.stl moving-part.stl --z 12.5 --unit mm \
  --expect-left-sha256 "$BODY_SHA" --expect-right-sha256 "$PART_SHA" \
  --left-label Body --right-label Arm --format html --out section-z12-5.html
```

JSON output retains the cut height, squared distance, nearest point coordinates and zero-based original face indices. Use `--include-segments` to also export approximate display coordinates for the computed intersections. The calculation uses the stored binary32 vertices and decimal cut height for exact predicates. The displayed distance is rounded. Coincident faces in the plane or an empty intersection set can prevent a reliable boundary measurement; inspect the reason and the selected height. An inconclusive report exits 3, invalid inputs exit 2.

Positive boundary distance can occur even when one closed contour encloses another. A zero result identifies a meeting of the boundaries on that plane. A whole-part minimum may also occur between points at two different heights. To assess motion, establish the actual pivot, axis, moving parts and allowed travel independently. [Worked two-height example](../examples/mesh-section/README.md)
