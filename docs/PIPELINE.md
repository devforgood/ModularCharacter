# Character Processing Pipeline

Policy: **Hybrid Skeleton + Same-Skeleton First**. Preserve source rigs by default; the first assembler accepts exact structural and bind-pose matches only.

## Stage 0 — Ingestion
Accept FBX, OBJ, GLB/glTF, and BLEND through explicit entry points. The current inspector imports FBX/OBJ/GLB/glTF or inspects a supplied BLEND startup file. Copy inputs to an immutable job workspace and compute SHA-256 in a future ingestion service; the current inspector reads source files in place. Never overwrite source assets.

## Stage 1 — Inspection
Collect hierarchy, local/world transforms, mesh statistics, raw and position-welded topology, UVs, materials/textures, armatures, vertex groups, shape keys, actions, units, and Blender's coordinate frame. Output `inspection-report.json`, distinct from a character record.

Status: implemented in `scripts/blender_inspect.py`; Blender-independent topology, hashing, and report-to-record conversion live in `src/modularcharacter/core/inspection`. Blender 4.5.18 LTS generated fixtures run in CI. Real production character validation remains outstanding. Blender importers normalize source axes before inspection, so the report describes Blender's frame rather than recovering each file's original axis convention.

## Stage 2 — Classification
Canonical top-level categories: `head`, `hair`, `body`, `clothing`, `accessory`, `unknown`. Use `subcategory` for face, armor, footwear, gloves, facial hair, etc. Preserve unknown regions and record multi-label confidence/evidence.

## Stage 3 — Segmentation
Evidence order: object/collection boundaries; material/texture clues; topology; armature/vertex groups; optional local AI; review. Each mask records source mesh, domain (object/face/vertex/point), coordinate frame, method, confidence, and model provenance. A semantic mask is not automatically a valid independent mesh.

## Stage 4 — Extraction
Create derived meshes and preserve transforms, UVs, material indices, normals/smoothing, shape keys where feasible, vertex groups/weights, and source correspondence. Report open boundaries, non-manifold edges, fragments, overlaps, and lost attributes. Begin with already-separated objects and material-assigned regions before AI-generated cuts.

## Stage 5 — Normalization
Normalize units, axes, pivot, naming, material paths, and target pose (initial target A-pose). Keep source transforms and original coordinate metadata in provenance. Do not confuse mesh transform changes with armature rest-pose changes.

## Stage 6 — Skeleton profiling (Hybrid)
Extract ordered deform-bone hierarchy and rest/bind transforms. Compute versioned structural and bind-pose fingerprints. Preserve source rig by default. Canonical conversion is opt-in and requires explicit bone mapping, transform conversion, weight transfer, and representative-pose deformation tests.

## Stage 7 — Compatibility gate
Compare fingerprint algorithm version, structural fingerprint, bind-pose fingerprint, required deform bones, hierarchy, weights, coordinate system, unit scale, pose, and attachment anchors. MVP accepts `exact` only; reject `compatible`, `convertible`, `incompatible`, and `unknown` with machine-readable reasons.

## Stage 8 — Assembly
Create a plan from eligible parts only. Apply deterministic anchors/transforms and category ordering. Check missing/duplicate categories, alignment, coverage, seams, and intersections. Keep meshes separate; no destructive weld/Boolean in MVP.

## Stage 9 — Validation
Validate geometry, UV/material refs, transforms, skeleton/weights, representative-pose deformation, seams/intersections, and export round trip. Structural and deformation validation are both required.

## Stage 10 — Export
Export FBX for Unreal skeletal mesh workflows, GLB for interchange/review, and BLEND as editable intermediate. Include source part IDs, skeleton profile/version, bind-pose fingerprint, compatibility policy version, and validation status. UE 5.9 import/animation tests are a separate acceptance gate.
