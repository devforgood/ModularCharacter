# Character Processing Pipeline

The selected policy is **Hybrid Skeleton + Same-Skeleton First**. The pipeline preserves original rigs by default and gates first-generation assembly on verified skeleton and bind-pose compatibility.

## Stage 0 — Ingestion

- Accept FBX, OBJ, GLB/glTF, and Blender project files through explicit entry points.
- Copy input into an immutable job workspace; calculate SHA-256.
- Record source format, license/provenance if known, tool version, and job configuration.
- Never write derived files over the source.

Output: job manifest and immutable source reference.

## Stage 1 — Inspection

Collect object hierarchy, local and world transforms, mesh statistics, UVs, material slots, texture references, armatures, bone hierarchy, vertex groups, modifiers, shape keys, actions, scene units, and axis conventions.

Output: `inspection-report.json`. It is a raw report, not a character or part record.

Status: Blender background inspector exists and has fixture-based tests. Real production character assets and several inspector fields still require validation; see Known Issues.

## Stage 2 — Classification

Classify object and region candidates into canonical top-level groups:
- `head`
- `hair`
- `body`
- `clothing`
- `accessory`
- `unknown`

Use `subcategory` for face, armor, footwear, gloves, facial hair, and similar refinements. Classification may be multi-label with confidence and evidence. Unknown geometry is retained, not discarded.

## Stage 3 — Segmentation

Evidence order:
1. object and collection boundaries;
2. material slots and texture/material clues;
3. topology and connected surface analysis;
4. armature, vertex groups and weights;
5. local AI inference on rendered views or 3D data;
6. review/correction for uncertain boundaries.

Keep semantic segmentation masks distinct from mesh topology. A mask must identify its source mesh, mask domain (object/face/vertex/point), coordinate frame, method, confidence, and model provenance.

## Stage 4 — Extraction

Create derived meshes from accepted masks. Preserve source-space transforms, UV layers, material indices, normals/smoothing where possible, vertex groups and skin weights. Record source vertex/face correspondence when available.

Report open boundaries, non-manifold edges, tiny fragments, overlapping surfaces, and lost attributes. Do not claim a semantic part is watertight merely because extraction succeeded.

## Stage 5 — Normalization

Normalize and record units, axes, origin/pivot, naming, material paths, and canonical pose (initial target: A-pose). Keep original source coordinates and transforms in provenance.

Do not apply rig conversion during generic geometry normalization. Pose normalization must distinguish a mesh transform from a change to the armature rest pose.

## Stage 6 — Skeleton profiling and rigging (Hybrid)

For each armature:
1. extract ordered deform-bone hierarchy and rest/bind transforms;
2. compute structural and bind-pose fingerprints using a versioned deterministic algorithm;
3. classify rig state and weight integrity;
4. preserve the source rig by default;
5. optionally map to the project canonical skeleton only through a versioned, explicit mapping.

Conversion path: source profile → bone mapping → rest/bind transform conversion → weight transfer → deformation tests → target profile record. Failed or low-confidence conversions remain `convertible` or `unknown`, never silently promoted.

## Stage 7 — Compatibility gate

Compare candidate parts against the assembly target:
- skeleton structural fingerprint;
- bind-pose fingerprint and pose label;
- required deform bones and parent chains;
- coordinate system and unit scale;
- skin-weight integrity and armature binding;
- attachment anchors and body proportion constraints.

Initial policy: accept `exact` only. Reject `compatible`, `convertible`, `incompatible`, and `unknown` with explicit reasons. The policy can be widened after automated deformation fixtures pass.

Output: compatibility report for each candidate pair/assembly.

## Stage 8 — Assembly

Build an assembly plan from eligible parts only. Apply deterministic attachment transforms and category ordering. Preserve each part as a separate mesh/object in the intermediate Blender result.

Check missing required categories, duplicate categories, anchor alignment, body/clothing coverage, seam gaps, and intersections. Do not automatically weld or Boolean-union parts in the first implementation.

Output: assembly plan, assembled Blender scene, and diagnostics.

## Stage 9 — Validation

Validate geometry, UV/material references, transforms, skeleton profile, weight integrity, representative-pose deformation, seams/intersections, and export round trip.

A successful assembly requires both structural validation and deformation validation. Produce machine-readable results and optional preview renders.

## Stage 10 — Export

Initial targets:
- FBX: Unreal skeletal mesh workflow;
- GLB: interchange and visual review;
- BLEND: editable intermediate.

Export metadata must include skeleton profile ID/version, bind-pose fingerprint, source part IDs, compatibility policy version, and validation status. UE 5.9 import and animation smoke tests are a separate acceptance gate.
