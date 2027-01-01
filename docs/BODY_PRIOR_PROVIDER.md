# Body Prior Provider Contract

Issue: [#89](https://github.com/devforgood/ModularCharacter/issues/89)

## Purpose

Define a model-agnostic boundary for learned human-body priors without importing a model framework into Core. A provider fits an optional prior to hash-bound observations and returns parameters, joints, landmarks, residuals and uncertainty. It does not modify the source mesh, generate an approved asset, or bypass human review.

## Core API

- `BodyPriorModelInfo`: provider/model identity, exact artifact SHA-256, license status and references, runtime requirements, and supported devices.
- `BodyPriorFitRequest`: source and template-profile hashes, coordinate convention, unit scale, observed landmarks, optional sampled surface points from reliable source regions, device and serializable options.
- `BodyPriorMeshArtifact`: reference to a separately stored, unapproved candidate mesh, bound to its file SHA-256, topology SHA-256, coordinate convention, unit, vertex count, triangle count and format. The reference does not imply approval.
- `BodyPriorFitResult`: model identity, matching input hashes, fit status, confidence, parameters, joints/landmarks, residual RMS, review reasons and an optional `BodyPriorMeshArtifact`.
- `BodyPriorProvider`: a protocol exposing `model_info` and `fit(request)`.

Core uses only the Python standard library for this contract. Concrete adapters may add optional dependencies outside Core.

## Status semantics

| Status | Meaning |
|---|---|
| `fitted` | A fit was produced with an explicit confidence value. Still requires downstream geometric validation and review. |
| `needs_review` | A result exists but uncertainty or fit diagnostics require review; at least one reason is mandatory. |
| `unavailable` | The provider or model artifact cannot be used in the current environment; a message is mandatory. |
| `failed` | The fit operation failed; a message is mandatory. |

A missing model must not be silently substituted with another artifact. An artifact hash identifies the exact weights; license status defaults to `unknown` and is not inferred from the repository's code license. Training-data terms are tracked separately.

## Safety and integration rules

1. Keep source mesh and source workspace immutable.
2. Build surface samples only from reliable, observed source regions; do not sample missing or low-confidence regions as fitting targets. Verify request hashes and coordinate conventions before inference.
3. Record exact model artifact hash and all available code, weight and training-data license references.
4. CPU is the default; CUDA is an explicit request and must be supported by the provider.
5. Never treat model confidence as geometric validity or approval.
6. Route low confidence, missing provenance, poor residuals and unsupported anatomy to review.
7. Convert provider output into existing body-template/region assessment contracts; do not create a parallel approval state.
8. Store generated geometry as a separate candidate artifact; never overwrite the source mesh during fitting.
9. Bind the candidate to its file and topology hashes, coordinate convention, unit, vertex/triangle counts and format.
10. Surface generation and mesh integration require independent topology, intersection, seam and attribute-preservation checks before approval.

## Current scope

The provider contract, optional reliable-surface observation input, mesh-candidate provenance record and deterministic contract tests are implemented. The optional MHR adapter and candidate validation, landmark registration, and explicit region-limited transfer stages are described below. No MHR inference with real weights, automatic anatomical face labelling, boundary stitching, or real-character validation has yet been performed.


## Optional MHR adapter

The first optional adapter lives in `modularcharacter.providers.mhr_body_prior`.
Install it in an isolated Python 3.12+ environment with
`pip install -e ".[body-prior-mhr]"`; the base package remains free of PyTorch/MHR imports.

The adapter currently:
- loads converted MHR LOD1 assets through the pure-PyTorch `from mhr import MHR` API, explicitly on CPU;
- optimizes only the 20 body identity coefficients; pose, head, hands and expression stay neutral;
- fits reliable observed surface samples using a robust symmetric nearest-vertex objective with deterministic 2,048-point sampling to bound CPU pairwise-distance memory;
- writes a separate ASCII PLY candidate and records file/topology hashes and geometry counts;
- always returns `needs_review`, because candidate generation is not source-region preservation or approval.

The adapter requires an explicit proper-rotation 4x4 `mhr_to_project` transform, rejects unsafe candidate paths and refuses to overwrite existing candidate files. Its translation is in MHR centimetres; the resulting geometry is converted to metres. Do not use an identity or guessed transform in production. Establish the axis mapping and origin with a known-pose fixture first. Request surface samples are scaled by `unit_scale` into metres.

No MHR inference, GPU benchmark, Blender integration test or real-character test has yet been run by CI. The optional adapter tests cover import isolation, transform validation and PLY/provenance helpers only.


## Candidate handoff and validation gate

A successful MHR fit writes two separate files in the configured output directory:
- the PLY candidate mesh;
- a hash-bound `*-fit-result.json` sidecar containing source/profile hashes, model provenance, fit metrics and mesh artifact metadata.

Before any manual geometry review, run:

```bash
modularcharacter body-prior-candidate \
  --fit-result <fit-result.json> \
  --source <original-source-mesh> \
  --template <template-profile.json> \
  --artifact-root <mhr-output-directory> \
  --output <body-prior-review-report.json>
```

This gate verifies source and template bindings, candidate file hash, ASCII PLY structure, vertex/triangle counts and topology hash. Its report is always `needs_review` and `approval_ready: false`. It does not create an approval record and cannot be passed directly to the existing `body-review` command: that workflow requires per-region candidate coverage assessments and Blender geometry validation against the actual source/candidate pair.

The MHR mesh still has a different topology from the source. The next integration stage must register the candidate to the source, transfer only approved missing-region surfaces, preserve reliable source regions, and then produce the existing schema 1.1 per-region report plus topology and geometry-validation artifacts. Only that downstream report can enter the existing hash-bound body-region approval workflow.


## Landmark-based candidate registration

The `body-prior-register` command aligns the MHR PLY candidate into the source mesh's
landmark coordinate space. Supply matching landmark IDs and positions in two JSON arrays:
trusted source-space landmarks and the corresponding MHR candidate-space landmarks.
Each record has `landmark_id`, `position` (three coordinates), and `confidence`.

```bash
modularcharacter body-prior-register \
  --source <original-source-mesh> \
  --candidate <mhr-candidate.ply> \
  --source-landmarks <source-landmarks.json> \
  --candidate-landmarks <mhr-landmarks.json> \
  --output <aligned-candidate.ply> \
  --max-rms-error <maximum-in-source-units>
```

The implementation reuses Core's weighted rigid landmark registration and applies its
inverse to every candidate vertex. At least three non-collinear, sufficiently confident
paired landmarks are required. An RMS error above the caller's limit fails closed and
does not write an aligned candidate. The source mesh is read-only; the aligned candidate
and its registration sidecar are separate outputs. The aligned result is still
`needs_review` and `approval_ready: false`.

This is coordinate registration only. It does not scale, non-rigidly deform, infer region
labels, cut candidate triangles at anatomical boundaries, transfer surfaces to source
topology, or prove source-region preservation. The next stage must define and validate
anatomical region masks and build a separate composite candidate, followed by the existing
geometry, topology, vertex-link, per-region coverage and human-review checks.


## Region-limited candidate transfer

After registration, `body-prior-transfer` can append candidate faces selected by an
explicit, hash-bound region mask to a source mesh exported as ASCII PLY:

```bash
modularcharacter body-prior-transfer \
  --source <source.ply> \
  --aligned-candidate <aligned-candidate.ply> \
  --region-mask <region-mask.json> \
  --output <composite-candidate.ply>
```

The mask schema is:

```json
{
  "schema_version": "1.0",
  "candidate_sha256": "<sha256 of aligned-candidate.ply>",
  "source_sha256": "<sha256 of source.ply>",
  "region_statuses": {
    "torso": "partial",
    "head": "complete"
  },
  "face_region_ids": ["torso", "head"]
}
```

The mask is bound to both the exact source PLY and aligned candidate PLY by SHA-256.
There must be exactly one region ID per candidate triangle, and every ID must exist
in `region_statuses`. Only faces assigned to `partial` or `missing_geometry`
regions are appended. Faces from `complete`, `clothing_occluded`,
`intentionally_internal` and `insufficient_evidence` regions are excluded.
Candidate vertices are compacted and remapped; original source vertices and faces
are copied unchanged.

This is deliberately an explicit-mask first version: it does not infer anatomical
labels, clip triangles at region boundaries, weld candidate boundaries to the source,
or run geometric intersection checks. The mask producer must provide face labels
whose triangles are already appropriately clipped to the intended anatomical region.
The output and transfer manifest are always `needs_review`; they cannot be treated
as a stitched or approved character mesh.

## Composite topology audit

The Blender-independent `validate_body_prior_mesh_topology` audit reports edge
incidence, open boundary edges, edges shared by more than two faces, duplicate
triangles, zero-area triangles, connected components and unused vertices. It
binds the report to the exact PLY file SHA-256 and never edits the candidate.

An open boundary is not automatically an error: the current region-transfer
stage deliberately appends unstitched patches. The audit therefore reports
boundary edges separately from non-manifold edges. A candidate with no
non-manifold edges, duplicate faces or zero-area faces can still be an open,
disconnected surface and remains `needs_review`.

This audit does not establish anatomical correctness, stitch seams, preserve
UV/material/skin-weight attributes, or grant approval. Its initial version did
not test geometric self-intersections; the current version adds a conservative
triangle-intersection screen, with limitations documented below. Blender-based
geometric validation and an explicit seam-connection stage are still required.

Run the audit with:

```bash
modularcharacter body-prior-validate --mesh <composite-candidate.ply>
```

The command exits with code 0 when the edge-incidence audit finds no duplicate
faces, zero-area triangles or non-manifold edges, code 1 when those topology
defects are found, and code 2 for invalid input. Open boundaries alone do not
cause failure because the transfer output is expected to contain unstitched
patches at this stage. A zero exit code is not an approval or a self-intersection
clearance.

## Explicit boundary-loop seam construction

`body-prior-seam` bridges two explicitly supplied boundary loops, including loops with different vertex counts.
The JSON specification binds to the exact input PLY:

```json
{
  "schema_version": "1.0",
  "mesh_sha256": "<sha256 of composite-candidate.ply>",
  "boundary_loops": {
    "loop_a": [10, 11, 12, 13],
    "loop_b": [40, 41, 42, 43]
  },
  "max_gap": 0.02
}
```

Each loop is an ordered list of unique vertex indices following its existing
directed boundary edges. Reversed order is normalized; the second loop is
reversed for bridging and cyclic offsets are searched for minimum squared
correspondence distance. The aligned loops are compared at uniform normalized arc-length samples;
each sampled gap must be within `max_gap` in mesh units. Unequal loops are connected with a deterministic arc-length zipper triangulation. Every original boundary segment is retained; no vertex is discarded. No implicit vertex insertion, welding, loop discovery or deformation is performed.

```bash
modularcharacter body-prior-seam \
  --mesh <composite-candidate.ply> \
  --seam-spec <seam-spec.json> \
  --output <stitched-candidate.ply>
```

The command writes a separate PLY and hash-bound `.seam.json` report. It
rejects non-boundary edges, shared vertices, excessive gaps, duplicate or
zero-area seam triangles, non-manifold edges and existing output paths. It
does not detect self-intersections or validate fairing, normals, UVs, materials,
skin weights or anatomy. Output remains `needs_review` and is never auto-approved.


## Seam geometry quality and self-intersection audit

The seam report now includes minimum, maximum, mean and standard deviation of paired boundary gaps, plus mean and maximum angle between generated seam-face normals and the original faces bordering the two loops. These values are diagnostic only; no universal angle or variance threshold is assumed because acceptable values depend on mesh scale and local curvature.

The body-prior-validate command now performs a sweep-and-prune AABB broad phase followed by a triangle separating-axis test. It reports non-adjacent intersecting face pairs and includes them in the topology-validity result. Face pairs sharing a vertex are excluded to avoid treating ordinary mesh adjacency as an intersection. The test uses a small numeric tolerance and is a candidate-level geometric screen, not a substitute for Blender's robust BVH/intersection and normal validation. A zero count is not proof of anatomical correctness or approval.


## Blender BVH seam validation

After stitching, run the Blender-specific audit against the exact stitched PLY
and its `.seam.json` manifest:

```bash
blender --background --python scripts/body_prior_blender_validate.py -- \
  --mesh stitched-candidate.ply \
  --seam-manifest stitched-candidate.ply.seam.json \
  --result blender-validation.json
```

The script imports the PLY into a temporary Blender scene, verifies the manifest's
output SHA-256 and seam face range, builds a `BVHTree`, and reports non-adjacent
triangle overlap pairs. It also measures normal-angle differences across edges
between original and generated seam faces. The source PLY is not saved or modified;
the JSON result is diagnostic and remains unapproved.

The pure-Python SAT audit now includes in-plane axes for coplanar triangles. This
prevents disjoint coplanar triangles from being classified as intersecting merely
because all edge-cross-edge axes collapse to the shared plane normal. Dedicated
coplanar-overlap and coplanar-separation tests cover this case.

The Blender BVH audit is still a geometric screen, not a proof of watertightness,
anatomical correctness, attribute preservation, or production readiness. It
requires Blender 4.5 with the PLY import operator available.


## Automatic boundary-loop discovery (diagnostic only)

`body_prior_boundary.discover_body_prior_boundary_loops(mesh_path)` extracts
connected components of manifold boundary edges from an ASCII PLY mesh. Closed
components whose vertices all have boundary degree two are returned as ordered
loops with perimeter, centroid and bounds. Open or branched components are
reported with their invalid vertex degrees rather than guessed into loops.
Loop ordering is deterministic for a fixed mesh topology.

This first stage does not pair loops, infer anatomy, resample vertices, modify
the mesh, or construct a seam. Its report is always `needs_review` and
`approval_ready: false`. A caller must review the proposed loop pair and
coordinate system before passing explicit indices to `body-prior-seam`.


Command-line discovery writes the same diagnostic report to stdout and can
optionally persist it to a new JSON file:

```bash
modularcharacter body-prior-boundary \
  --mesh <composite-candidate.ply> \
  --output <boundary-loops.json>
```

The output path must not exist and must be distinct from the input mesh. The
report contains the input SHA-256 so loop indices can be checked against the
exact mesh revision before any seam specification is authored.


## Boundary-loop resampling and correspondence

The diagnostic API `resample_and_correspond_body_prior_loops` accepts two
explicit closed 3D polylines, even when their vertex counts differ. It samples
both uniformly by arc length (default sample count is the larger input vertex
count), evaluates both winding directions and all cyclic offsets for loop B,
and selects the lowest-RMS geometric correspondence. The report includes
sample positions, source edge indices and interpolation fractions, per-sample
gaps, RMS/max/mean gap and gap standard deviation.

Example input JSON:

```json
{
  "loop_a": [[0, 0, 0], [1, 0, 0], [1, 1, 0]],
  "loop_b": [[0, 0, 0.02], [0.5, 0, 0.02], [1, 0, 0.02], [1, 1, 0.02]]
}
```

Run:

```bash
modularcharacter body-prior-correspond \
  --input loops.json \
  --output correspondence.json
```

The result remains `needs_review`. It does not split source mesh edges,
change vertex counts, create faces, infer anatomical region pairing, or modify
either input. A later seam builder must explicitly consume the edge/fraction
references and split edges consistently before triangulation.


## Boundary edge splitting

The next geometry stage is exposed as the Core API
`split_body_prior_boundary_edges(mesh_path=..., split_spec_path=..., output_path=...)`.
Its JSON specification binds to the exact input PLY and supplies ordered boundary
loops plus per-sample `edge_index` / `edge_fraction` locations from the loop
correspondence stage. Every loop must follow the directed manifold boundary winding
of its incident faces.

The splitter inserts the requested sample vertices on boundary edges and
retriangulates only incident source triangles as centroid fans. Since each centroid
lies in its original triangle plane, this subdivides the existing piecewise-planar
surface rather than intentionally smoothing or displacing it. The output report
maps each correspondence sample to its new vertex index, so the seam stage can
consume equal-sized loops without guessing or re-sampling.

The source PLY remains immutable. The separate output and hash-bound
`.split.json` report remain `needs_review` and `approval_ready: false`.
This stage does not create seam faces, weld vertices, fair the seam, infer anatomy,
or validate UV/material/skin-weight preservation. Run the topology and Blender
geometry audits after seam construction; manual review remains mandatory.


## Correspondence-driven seam reconstruction

After `body-prior-correspond` has produced equal-count sample locations and
`body-prior-edge-split` has inserted those samples into the composite mesh, the
`body-prior-reconstruct` command can consume the split manifest and create the
bridge in one hash-checked operation:

```bash
modularcharacter body-prior-reconstruct \
  --split-mesh <split-candidate.ply> \
  --split-manifest <split-candidate.ply.split.json> \
  --output <reconstructed-candidate.ply> \
  --max-gap <maximum-gap-in-mesh-units>
```

The command verifies the exact split-mesh hash and uses the complete directed
boundary rings recorded by edge splitting, including original corner vertices
and inserted correspondence samples. It delegates seam generation to the
explicit seam builder, which uses an arc-length zipper when ring cardinalities
differ. It never bridges only the sample points, which would leave original
boundary segments open. It writes a separate reconstructed PLY, seam report and
`.reconstruction.json` manifest. Unequal sample counts, stale manifests,
invalid indices/fractions, excessive gaps and output collisions fail closed.

This is a linear bridge only. It does not perform Laplacian fairing, anatomical
shape inference, self-intersection clearance, UV/material/vertex-group/shape-key
or skin-weight preservation. The ASCII PLY interchange path contains positions
and triangle indices only; do not treat it as a full character asset round trip.
Run `body-prior-validate` and the Blender BVH/normal audit, then review the
result manually. Output remains `needs_review` and `approval_ready: false`.


**Boundary ring note:** edge-split manifests retain both correspondence sample indices
and the complete directed boundary ring, including original corner vertices and
inserted samples. Seam reconstruction stitches the complete ring, not just the
correspondence samples; otherwise original boundary segments would remain open.
The bridge supports different complete-ring cardinalities with a deterministic
arc-length zipper. It emits one triangle per boundary-edge advance (n+m total),
preserves all original boundary vertices and validates every generated cross-edge
against `max_gap`. It still fails closed on excessive gaps, degenerate triangles,
non-manifold topology or invalid boundary winding.


The CLI equivalent is:

```bash
modularcharacter body-prior-edge-split \
  --mesh <composite-candidate.ply> \
  --split-spec <edge-split-spec.json> \
  --output <split-candidate.ply>
```

The split specification is bound to the exact input mesh and contains the ordered
boundary loops plus correspondence locations:

```json
{
  "schema_version": "1.0",
  "mesh_sha256": "<sha256 of composite-candidate.ply>",
  "boundary_loops": {
    "loop_a": [10, 11, 12, 13],
    "loop_b": [40, 41, 42, 43]
  },
  "split_locations": {
    "loop_a": [
      {"edge_index": 0, "edge_fraction": 0.25},
      {"edge_index": 1, "edge_fraction": 0.50},
      {"edge_index": 2, "edge_fraction": 0.75}
    ],
    "loop_b": [
      {"edge_index": 0, "edge_fraction": 0.25},
      {"edge_index": 1, "edge_fraction": 0.50},
      {"edge_index": 2, "edge_fraction": 0.75}
    ]
  }
}
```

Each sample is a fraction along the named loop's directed edge. A fraction of zero
reuses the existing edge-start vertex. The report retains both correspondence sample
indices and the complete directed boundary ring after subdivision.
