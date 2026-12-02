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
