# Body template fitting: Phase 4 implementation contract

Issue: https://github.com/devforgood/ModularCharacter/issues/38

This contract is the next implementation boundary after the existing assessment, immutable template profile, rigid landmark registration, region residual diagnostics and hash-bound influence adapter. It is deliberately not a claim that geometry fitting or reconstruction exists today.

## Inputs

A fitting request must bind all inputs by identity and hash:

- Source mesh asset SHA-256 and topology SHA-256.
- Immutable body-template asset SHA-256 and template-profile ID.
- Source and template coordinate frames, unit scale and object transforms.
- Named landmark correspondences with confidence and provenance.
- Region membership and adjacency from a versioned anatomical profile.
- Protected vertex/edge sets for joints, seams, openings and preserved source-body surfaces.
- Algorithm/version, numeric parameters and deterministic seed where applicable.

Reject mismatched hashes, coordinate frames or topology before calculating a deformation.

## Preserve-first output

- Never mutate source mesh, template or source workspace.
- Write a derived mesh and a report that references the exact source/template hashes.
- Keep observed trustworthy source-body surfaces fixed unless an explicit reviewed operation authorizes movement.
- Fit only regions whose assessment is missing_geometry or partial; do not replace clothing_occluded, intentionally_internal or insufficient_evidence with guessed anatomy.
- A candidate displacement field is not an approved reconstruction. Human approval is required before it can enter assembly.

## Fitting stages

1. Validate hashes, frames, landmark IDs, confidence and region profile.
2. Apply rigid registration as initialization; preserve its transform and residuals.
3. Build region-local deformation constraints from approved landmarks and protected boundaries.
4. Solve a bounded, smooth deformation field with explicit regularization and maximum displacement.
5. Detect foldovers, inverted/degenerate faces, self-intersections, seam drift and boundary discontinuities.
6. Compare source and derived geometry per region; report moved/added/removed vertices and faces, surface/volume changes where meaningful, and attribute preservation.
7. Emit candidate, needs_review or failed; never auto-approve a candidate.
8. After approval, a separate completion stage may generate missing surfaces. It must not be conflated with fitting existing vertices.

## Required report

Each region records:

- Input assessment status and evidence IDs.
- Landmark count, confidence summary and registration residuals.
- Protected and affected vertex/face counts.
- Maximum, mean and percentile displacement.
- Surface-area change; volume change only for closed/watertight regions.
- Foldover, non-manifold, self-intersection and boundary-continuity findings.
- UV/material/normal/shape-key/vertex-group preservation results.
- Status and stable review reason codes.

The report must be schema-versioned and reproducible from the recorded inputs and algorithm parameters.

## Test layers

| Layer | Required tests |
|---|---|
| Pure Python | Hash/frame rejection, landmark pairing, deterministic parameters, region eligibility, bounded displacement and report schema |
| Geometry unit tests | Rigid transform invariance, planar and curved patches, boundary constraints, degenerate triangles, foldover detection |
| Blender headless | Derived-copy immutability, vertex/face attributes, UV/material preservation, normals, armature/weights and export round-trip |
| Real licensed assets | At least one partial-body case and one clothing-occluded case; human visual verdict and before/after metrics |

## Non-goals for this phase

- Do not infer hidden body surfaces from garment surfaces alone.
- Do not use symmetry as proof of missing anatomy.
- Do not apply a global scale fit to conceal proportion mismatch.
- Do not silently smooth across seams, joints or protected boundaries.
- Do not create a rig or transfer weights as a side effect of geometry fitting.

## Exit criteria

Phase 4 is complete only when deterministic geometry tests and Blender headless tests pass, the report is schema-valid, protected geometry remains within declared tolerances, and a human review confirms no visible anatomical collapse or boundary damage on licensed representative assets. Phase 5 surface completion remains separate.