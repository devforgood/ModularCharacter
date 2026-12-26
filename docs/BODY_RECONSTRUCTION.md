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

Each region records:
- `expected_area`: area expected by the selected template/profile, in the declared mesh coordinate units.
- `observed_area`: source-body surface area matched to that region.
- `coverage_ratio`: the arithmetic ratio `observed_area / expected_area`, clamped to [0, 1]. It is reported whenever those two numeric areas are supplied, even if confidence or evidence is too weak to classify the region; `status` remains `insufficient_evidence` in that case. Use null only in externally assembled reports where the comparison itself cannot be computed.
- `status`: one of the statuses below.
- `confidence`: confidence in the classification, not a claim about mesh quality.
- `evidence`: traceable evidence and its source.

### Region statuses

| Status | Meaning |
| --- | --- |
| `complete` | Sufficient source-body surface is matched to the expected region. |
| `partial` | Some source-body surface exists, but coverage is below the configured acceptance threshold. |
| `missing_geometry` | Expected surface is not present and there is evidence that the absence is not explained by garment occlusion or intentional internal geometry. |
| `clothing_occluded` | The region is hidden by clothing in the source. It is not treated as intentionally internal; it remains a completion candidate for a reusable body. |
| `intentionally_internal` | The surface is classified as internal/overlapping construction geometry and is not counted as missing external body surface. |
| `insufficient_evidence` | Available evidence cannot safely distinguish the cases. This must not be silently accepted. |

A region may be partly visible and partly occluded. The eventual analyzer must preserve those measurements separately; it must not force a single explanation from a single visibility sample.

### Implemented assessment core

`src/modularcharacter/core/body_reconstruction.py` provides a Blender-independent
first-pass decision layer:

- `assess_region` validates non-overlapping expected-area measurements and
  classifies a region using explicit observed, clothing-occluded and intentionally
  internal areas.
- A missing confidence value, confidence below the configured minimum, or absent
  evidence yields `insufficient_evidence`.
- `build_assessment_report` assembles assessed regions and sets the review flag
  whenever a region is incomplete, missing, occluded or uncertain.

The measurements are inputs supplied by a future template-registration/geometry
adapter. This core does not infer them from a mesh and does not claim to detect
missing anatomy automatically. Its thresholds are initial policy defaults, not
calibrated production limits.

## Evidence and safety rules

- A template/profile is the source of expected anatomy; a segmentation label alone is not.
- Garment occlusion and intentional internal geometry are different explanations and must remain distinct.
- Symmetry is only supporting evidence. It cannot establish that a missing region exists or determine its shape by itself.
- Area coverage alone cannot prove anatomical correctness. Later phases must add spatial correspondence, boundary/topology checks and deformation limits.
- Missing or ambiguous evidence produces `insufficient_evidence` / `needs_review`, not an invented surface.
- Region provenance for generated output will be added with the reconstruction-result contract: source-extracted, template-completed, AI/geometry-reconstructed or manually-corrected.
- Rig, weights, UVs and materials are validated independently; a geometrically complete mesh is not automatically exportable.

## Phase 2 — immutable template profile contract

`schemas/body-template-profile.schema.json` defines the versioned reference metadata
used by later registration work. A profile binds its anatomical metadata to an immutable
template asset SHA-256; changing the mesh requires a new hash and should produce a new
template version.

The contract records:
- stable `region_id` values with template face/vertex index membership and surface area;
- the shared Blender coordinate convention, positive unit scale, and canonical
  right-handed Z-up / -Y-forward orientation;
- at least three named, confidence-bearing landmarks in template coordinates, with
  explicit region associations;
- asset identity and hash so reports can identify exactly which reference was used.

Face and vertex indices are zero-based and meaningful only for the exact asset hash.
Landmark confidence describes the reliability of the authored/detected landmark
position; it is not a mesh-quality score. Three landmarks are a minimum metadata
requirement, not proof that they are non-collinear or sufficient for a stable fit.
The registration stage must check landmark geometry and fail closed when the
configuration is degenerate or evidence is insufficient.

This phase defines metadata only. It does not perform source-to-template alignment,
non-rigid fitting, alter source geometry, infer hidden anatomy from symmetry, or
generate missing surfaces. Those remain separate, testable phases.

## Planned phases

1. **Assessment:** define reference-region identity, correspondence evidence, coverage and conservative statuses; add synthetic tests.
2. **Template profile:** bind stable anatomical regions and confidence-bearing landmarks to a hash-identified immutable reference asset; validate metadata and conventions.
3. **Template registration:** fit a configurable body template without changing accepted source regions; report per-region deformation.
4. **Completion:** fill only approved missing regions; keep AI/geometry reconstruction pluggable and optional.
5. **Mesh and attributes:** stitch, validate topology/normals, extend UV/material data and preserve/reconcile rigging.
6. **Review and outputs:** integrate with #37 hash-bound approval; emit Complete Body and optional Clothing-Compatible Body variants with per-region provenance.

## Not claimed yet

This document and schema do not implement detection, template fitting, mesh reconstruction, UV generation or rig transfer. No region should be reported as complete until an analyzer has supplied the evidence required by the contract and tests cover the decision boundaries.
