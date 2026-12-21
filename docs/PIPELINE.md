# Character Processing Pipeline

Policy: **Hybrid Skeleton + Same-Skeleton First**. Preserve source rigs by default; first-generation assembly accepts exact skeleton and bind-pose matches only.

## Stage 0 — Ingestion
Accept FBX, OBJ, GLB/glTF, and BLEND through explicit entry points. Copy into an immutable job workspace, compute SHA-256, record format/license/tool versions, and never overwrite the source.

## Stage 1 — Inspection
Collect hierarchy, local/world transforms, mesh statistics, UVs, materials/textures, armatures, bone hierarchy, vertex groups, modifiers, shape keys, actions, units, and axis conventions. Output `inspection-report.json`, distinct from a character record.

Status: Blender headless inspector and generated fixture tests exist. Real character validation and several fields remain incomplete; see Known Issues.

## Stage 2 — Classification
Canonical top-level categories: `head`, `hair`, `body`, `clothing`, `accessory`, `unknown`. Use subcategories such as face, armor, footwear, gloves, and facial hair. Preserve unknown regions and record multi-label confidence/evidence.

## Stage 3 — Segmentation
Evidence order: object/collection boundaries; material/texture clues; topology; armature/vertex groups; optional local AI; review. Each mask records source mesh, domain (object/face/vertex/point), coordinate frame, method, confidence, and model provenance. A semantic mask is not automatically a valid independent mesh.

## Stage 4 — Extraction
Create derived meshes and preserve transforms, UVs, material indices, normals/smoothing, vertex groups/weights, and source correspondence where possible. Report open boundaries, non-manifold edges, fragments, overlaps, and lost attributes.

## Stage 5 — Normalization
Normalize units, axes, pivot, naming, material paths, and initial canonical pose (A-pose). Keep source transforms in provenance. Do not confuse mesh transform changes with armature rest-pose changes.

## Stage 6 — Skeleton profiling (Hybrid)
Extract ordered deform-bone hierarchy and rest/bind transforms. Compute versioned structural and bind-pose fingerprints. Preserve source rig by default. Canonical conversion is opt-in and requires explicit bone mapping, transform conversion, weight transfer, and representative-pose deformation tests.

## Stage 7 — Compatibility gate
Compare structural fingerprint, bind-pose fingerprint, required deform bones, hierarchy, weights, coordinate system, unit scale, pose, and attachment anchors. MVP policy accepts `exact` only; reject `compatible`, `convertible`, `incompatible`, and `unknown` with reasons.

## Stage 8 — Assembly
Create a plan from eligible parts only. Apply deterministic anchors/transforms and category ordering. Check missing/duplicate categories, alignment, coverage, seams, and intersections. Keep meshes separate; no automatic destructive weld/Boolean in MVP.

## Stage 9 — Validation
Validate geometry, UV/material refs, transforms, skeleton/weights, representative-pose deformation, seams/intersections, and export round trip. Both structural and deformation validation are required.

## Stage 10 — Export
Export FBX for Unreal skeletal mesh workflow, GLB for interchange/review, and BLEND as editable intermediate. Include skeleton profile/version, bind-pose fingerprint, source part IDs, compatibility policy version, and validation status. UE 5.9 import/animation tests are a separate acceptance gate.
