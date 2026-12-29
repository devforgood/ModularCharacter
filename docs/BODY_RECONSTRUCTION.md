# Body Reconstruction

Issue: [#38](https://github.com/devforgood/ModularCharacter/issues/38)

## Purpose

Produce a reusable body from a body part extracted out of a joined body-and-clothing mesh. Segmentation (#13) can only preserve surfaces that exist in the source; it cannot create skin surfaces that were never modelled.

The reconstruction path is preserve-first:
1. Keep trustworthy source-body geometry unchanged.
2. Compare the extracted body against a declared body template or anatomical region profile.
3. Classify each expected region using explicit geometric and visibility evidence.
4. Fit a template only for regions shown to be absent or incomplete.
5. Keep uncertain cases unresolved and send them to human review.

The original source and extracted body are immutable inputs. Reconstruction writes a derived asset.

## Phase 1 — assessment contract

The first implementation slice defines the report contract in
`schemas/body-reconstruction-report.schema.json`. It is an assessment record, not
a reconstruction result. It deliberately requires a reference with an ID and SHA-256
so a region comparison can be reproduced.

Each region records expected, observed, clothing-occluded and intentionally internal
surface areas, a conservative status, confidence and traceable evidence. Missing
confidence or evidence yields `insufficient_evidence`; uncertain regions require review.

### Region statuses

`assess_region` in `src/modularcharacter/core/body_reconstruction.py` gives each region
one status. The four areas are supplied by the caller, do not overlap and add up to the
expected area; what is left over is `unexplained_missing_area`. `coverage_ratio` is
observed / expected area, at most 1. It is given also when confidence or evidence is too
weak to classify the region.

| Status | Meaning | Given when |
| --- | --- | --- |
| `complete` | The source body has the surface the region should have | Coverage is at least `min_coverage`, and nothing of the region is occluded or internal |
| `partial` | Some of the surface is there | Any surface was observed and the region is not `complete`, also when the rest is explained by clothing |
| `clothing_occluded` | Clothing hides the region in the source. It is not internal: a reusable body still needs it, so it stays a candidate for completion | Nothing was observed, and occlusion explains the whole region |
| `intentionally_internal` | Overlapping or inner construction surface that was never meant to be seen. It does not count as missing | Nothing was observed, and internal surface explains the whole region |
| `missing_geometry` | The surface is absent, and neither clothing nor internal geometry explains it | Nothing was observed, and at least `min_coverage` of the region is unexplained |
| `insufficient_evidence` | The cases cannot be told apart safely | No confidence, confidence below `min_confidence`, no evidence, or a mixture none of the others covers |

Every status but `complete` and `intentionally_internal` asks for review. Confidence is
that of the classification, not a statement about mesh quality. The defaults (0.95
coverage, 0.75 confidence) are initial policy, not calibrated on production characters.

## Phase 2 — immutable template profile contract

`schemas/body-template-profile.schema.json` binds anatomical region membership and
confidence-bearing landmarks to an immutable template asset SHA-256. Face and vertex
indices are valid only for that exact asset hash. At least three landmarks are required
by the schema, but this alone does not prove a stable spatial fit.

- **Identity.** A changed template mesh has another hash and should become a new
  `template_version`, so that a report says exactly which reference it was made with.
- **Coordinates.** Landmark positions are in the template's own coordinates, right-handed
  with Z up and the front toward -Y (`blender_z_up_neg_y_forward`), with a positive
  `unit_scale`. Face and vertex indices count from zero.
- **Regions.** A `region_id` is stable and has the face and vertex indices that belong to
  it and their surface area. A landmark names the regions it belongs to.
- **Landmark confidence** says how reliable the authored or detected position is. It is
  not a score of the mesh.
- **What the schema cannot tell.** Three landmarks may lie on a line. Phase 3 checks that
  and refuses landmarks that are collinear or below its confidence limit.

A profile is metadata: it aligns nothing, changes no source geometry, and infers no
hidden anatomy from symmetry.

## Phase 3 — rigid landmark registration initialization

`src/modularcharacter/core/body_registration.py` provides a Blender-independent,
weighted rigid least-squares initialization from paired named landmarks. It:
- pairs template/source landmarks by stable `landmark_id` and requires exact ID sets;
- rejects duplicate IDs, non-finite positions, invalid/low confidence and collinear sets;
- weights each pair by the lower of its template/source confidence;
- returns a row-major 4x4 source-to-template transform, per-landmark residuals and weighted RMS error;
- optionally marks a fit `needs_review` when its RMS error exceeds a caller-supplied limit;
- optionally lets only named landmarks decide the transform (`fit_landmark_ids`), and gives
  the others a residual only.

This is rigid alignment only: no scale fitting, non-rigid deformation, mesh edits,
missing-surface generation, UV/material work or rig transfer is performed. A rigid fit
cannot reconcile proportion differences; its residuals are diagnostic inputs for a
later region-aware fitting stage. Thresholds are caller-supplied and not production-calibrated.

## Phase 4 — region displacement diagnostics

`src/modularcharacter/core/body_region_fitting.py` summarizes rigid-fit residual vectors by anatomical region. It reports a weighted mean displacement, residual spread and evidence count. Regions with too few landmarks are `insufficient_evidence`; regions exceeding caller-supplied displacement or spread limits are `needs_review`. A coherent in-limit residual is only a `candidate`, never an approved deformation.

The report is diagnostic only. It does not move vertices, blend neighboring regions, change topology, generate missing surfaces, or modify source assets. Thresholds remain uncalibrated and must be evaluated on representative licensed characters.

## Phase 4b — explicit region influence normalization

`src/modularcharacter/core/body_region_blending.py` validates and normalizes caller-supplied per-sample region influences. It requires a complete, symmetric region-adjacency graph, rejects unknown regions and invalid weights, and only permits simultaneous influence from a connected set of adjacent regions. Samples marked as protected (for example, joint or seam boundaries) are held for review; zero-evidence and disconnected samples also fail closed.

This is a data contract only. The module does not infer adjacency or distances from a mesh, generate falloff weights, smooth across space, identify joints/seams, move vertices, or edit mesh attributes. A geometry adapter must supply trustworthy influences and protected-boundary IDs, and still requires independent validation and human approval.

## Phase 4c — hash-bound mesh influence adapter

`src/modularcharacter/core/body_mesh_adapter.py` binds caller-supplied per-vertex region influences to an explicit mesh asset SHA-256, topology SHA-256 and vertex count. It requires complete vertex-index coverage, rejects out-of-range indices and hash mismatches, and routes protected vertices and vertices without positive evidence to review. Valid influences are normalized by the Phase 4b contract.

This adapter is Blender-independent and data-only. It does not read mesh coordinates, infer anatomical regions, compute spatial falloff, alter vertices, or write mesh attributes. Matching hashes bind the supplied metadata to an identified input but do not prove semantic correctness; geometry integration and human approval remain separate gates.

## Phase 4d — bounded region displacement field

src/modularcharacter/core/body_region_displacement.py applies caller-supplied region displacement vectors to a hash-bound ordered vertex array using the normalized influences from Phase 4c. It creates a derived coordinate array, preserves the input coordinates, leaves needs_review vertices unchanged, validates normalized weights and rejects any region or blended displacement beyond the caller's maximum. The output is always an unapproved candidate, needs_review or no_change report.

This is the first coordinate-application step, not complete non-rigid reconstruction. It does not infer displacement vectors, generate missing surfaces, smooth from mesh adjacency, inspect faces for foldovers, detect self-intersections, or verify UV/material/rig/shape-key preservation. Those checks must occur in a Blender geometry adapter before approval.

## Phase 4e — Blender candidate geometry validation

`src/modularcharacter/adapters/blender/body_region_displacement.py` creates a
separate object and mesh datablock from those derived coordinates. It rejects
shape-key meshes, verifies topology identity, protected-boundary preservation,
face inversion, degenerate faces and optional edge displacement discontinuity.
A triangle BVH detects intersections between non-adjacent triangles; topological
neighbours, also across a seam where the vertices are split, are excluded to avoid treating
shared edges as collisions. Triangles that
cross in the source already are counted (`source_self_intersection_pair_count`) and not
held against the candidate; a pair that crosses only in the candidate fails it. Coplanar or
near-tangent intersections may require manual review. The focused Blender fixture
also checks that source geometry, UV coordinates and vertex-group weights remain
unchanged/preserved on the candidate.

This remains a geometry-validation gate, not an anatomical reconstruction solver.
It does not infer region influences or displacement vectors, create missing
surfaces, judge UV seam/material quality, validate rig animation, or approve output.
Every candidate requires human review and validation on representative licensed
characters before production use.

Automated regression coverage is in
`tests/blender/check_body_region_displacement.py` and
`tests/test_blender_body_region_displacement.py`; passing headless CI does not
replace visual review on real licensed characters.

## Phase 4f — mesh-geodesic region falloff

`src/modularcharacter/core/body_region_falloff.py` derives smooth per-vertex region
influences from caller-supplied seed labels and weighted mesh edges. A region's influence
on a vertex is the largest *seed strength × falloff* that any of its seeds gives there;
the falloff is a cubic smoothstep of the distance along the edges and reaches zero at the
configured radius. Influences that overlap are normalized through the Phase 4b adjacency
contract. Protected vertices are barriers and remain unresolved; vertices outside all
radii also require review.

Each vertex carries two things:

- `weights` add up to one and say which regions share the vertex.
- `influence_strength`, from 0 to 1, says how much of the displacement the vertex takes:
  the sum of its influences, at most 1. Weights alone would move a vertex just inside the
  radius in full and its neighbour outside not at all.

`bind_region_falloff` in `body_mesh_adapter.py` binds the result to a mesh by its hashes, and
Phase 4d multiplies each displacement by `influence_strength`. Influences bound with
`bind_mesh_region_weights` have none and move in full, as before. The hashes do not prove
that the edges given to the falloff are those of the mesh; only the vertex count is compared.

A held vertex does not move, so the surface can still step beside a protected vertex or one
whose regions are not connected. Phase 4e measures such steps on edges it is given.

This is not anatomical inference. Seed regions, seed strengths, edge lengths, topology,
region adjacency and protected boundaries must be supplied by a trusted adapter.
It does not edit meshes or attributes, infer body landmarks, calibrate radii, or
approve deformation. Production integration still requires Blender validation
and visual review on representative licensed characters.

## Phase 4g — displacements from landmarks

`solve_region_displacements` in `src/modularcharacter/core/body_region_solve.py` joins the
steps above, from landmarks to derived coordinates:

1. Source and template are laid over each other by the landmarks of regions assessed
   `complete`, at least three. A landmark shared with any other region does not count. With all landmarks
   in the fit, a region that is off the template tilts the whole body and hides its own
   error: in the test case 7 mm were left of an arm that is 63 mm off.
2. Each region gets the mean residual of its landmarks as one displacement (Phase 4),
   turned from template space back into the space of the source.
3. The displacement fades out from the source vertices the landmarks lie on (Phase 4f) and
   is applied with its limit (Phase 4d).
4. The report gives, for each region, the distance of its landmarks to the template before
   and after. A fitted region that came no nearer needs review.

Only `partial` and `missing_geometry` regions are fitted, as the
[fitting contract](BODY_TEMPLATE_FITTING_CONTRACT.md) says. Every other region is an anchor
that does not move. So is a region whose landmarks are too few, disagree or are over the
limit, and every region when the registration is over its limit; these need review.

Not done: a rotation or scale of a region, for which one displacement cannot stand; finding
landmarks, their vertices or the regions. Generated meshes only so far.
Between landmarks the displacement has faded a little, so a region with few landmarks
gets dents: midway between two that are a quarter of the radius apart it is 4 % short, at half the
radius 16 %. The limits are the caller's and are not calibrated. The result is an unapproved
candidate and still goes through the checks of Phase 4e.

## Phase 4h — the command and its report

`python -m modularcharacter body-fit` runs Phase 4g and the checks of Phase 4e on a mesh file
and writes a candidate mesh with a report ([Body Fit](BODY_FIT.md)).

## Evidence and safety rules

- A template/profile is the source of expected anatomy; a segmentation label alone is not.
- Garment occlusion and intentional internal geometry are different explanations.
- Symmetry is only supporting evidence and cannot establish missing geometry.
- Area coverage alone cannot prove anatomical correctness.
- Missing or ambiguous evidence produces review, not invented surfaces.
- Rig, weights, UVs and materials are validated independently.

## Planned phases

1. Assessment contract and synthetic tests — implemented.
2. Immutable hash-bound template profile — implemented.
3. Rigid landmark registration initialization and residual report — implemented; CI and real Blender geometry integration pending.
4. Region-aware non-rigid fitting and deformation confidence.
5. Completion of approved missing regions; pluggable AI/geometry reconstruction.
6. Mesh/attribute validation, UV/material extension, rig preservation and review outputs.

## Not claimed yet

No mesh is fitted or changed by Phase 3. No missing anatomy is reconstructed. No
registration threshold is calibrated on licensed production characters. Blender
visual verification remains owner-local.


## Input validation hardening

The landmark registration API validates both landmark collections and every entry
before fitting. Coordinate containers must be three-component sequences; boolean,
malformed and non-finite coordinates are rejected with ValueError. Confidence
and RMS thresholds reject booleans, malformed values and non-finite numbers.
These checks preserve the rigid fitting algorithm and its no-scale policy.
