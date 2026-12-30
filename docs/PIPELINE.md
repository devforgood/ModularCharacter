# Character Processing Pipeline

Policy: **Hybrid Skeleton + Same-Skeleton First + Rigged/Unrigged Pose Normalization**. Preserve source rigs by default; the first assembler accepts exact structural and bind-pose matches only.

Stages are listed in the order data flows. Matrices, coordinate system, pose labels, fingerprints and check results follow the shared conventions in [Architecture §7](ARCHITECTURE.md#7-metadata-and-provenance).

## Stage 0 — Ingestion
Accept FBX, OBJ, GLB/glTF, and BLEND through explicit entry points. The current inspector imports FBX/OBJ/GLB/glTF or inspects a supplied BLEND startup file. Never overwrite source assets.

Status: implemented in `modularcharacter.cli`. Each source file gets a job workspace named after an asset ID derived from its SHA-256, with a manifest of the settings used and a hash of every output ([Extraction](EXTRACTION.md#job-workspace)). The source is read in place rather than copied: an asset usually depends on texture files beside it, and copying the one file would break those references.

## Stage 1 — Inspection
Collect hierarchy, local/world transforms, mesh statistics, raw and position-welded topology, UVs, materials/textures, armatures, vertex groups, shape keys, actions, units, and Blender's coordinate frame. Output `inspection-report.json`, distinct from a character record.

Status: implemented in `scripts/blender_inspect.py`; Blender-independent topology, hashing, and report-to-record conversion live in `src/modularcharacter/core/inspection`. Blender 4.5.18 LTS generated fixtures run in CI. Real production character validation remains outstanding. Blender importers normalize source axes before inspection, so the report describes Blender's frame rather than recovering each file's original axis convention.

## Stage 2 — Classification
Canonical top-level categories: `head`, `hair`, `body`, `clothing`, `accessory`, `unknown`. Use `subcategory` for face, armor, footwear, gloves, facial hair, etc. Preserve unknown regions and record multi-label confidence/evidence.

Classification comes before pose normalization because it reads names, materials and hierarchy, which do not depend on the pose, and because pose estimation needs to know which meshes are the body. It labels the meshes of the whole asset; the labels are carried onto the parts cut later.

Status: only user-written name rules, applied to parts at extraction time ([Extraction](EXTRACTION.md#categories)). Everything unmatched is `unknown` and flagged for review.

## Stage 3 — Pose Normalization (Rigged + Unrigged)
Target pose for the first implementation is A-pose. See [Pose Normalization](POSE_NORMALIZATION.md).

This stage works on the whole asset, before it is cut into parts: estimating landmarks needs the complete body, and a rig is posed as one unit. Its output is a derived asset with its own asset ID, and the later stages run on that derived asset. Each part records the `pose_profile_id` of the asset it came from.

- **Rigged:** verify armature hierarchy and usable skin weights; estimate current pose; apply bone transforms to a derived copy. Preserve source rig/weights. If baking a new reference/bind pose, update bind data consistently and create a new skeleton profile/fingerprint.
- **Unrigged:** estimate body landmarks and regions using deterministic geometry first, then optional local AI; deform the mesh with joint-aware falloff. Auto-rigging and weight generation are separate optional downstream operations.
- **Partial/invalid/unknown:** diagnose and attempt only explicitly supported repairs; otherwise fail closed and create a review artifact.
- Record per-joint/overall confidence, coordinate frame, evidence, method, model/checkpoint/tool versions, attribute preservation, and validation results in `pose-profile.json`.
- Validate symmetry, joint placement, distortion, self-intersections, UV/material/shape-key preservation, weights, and representative-pose deformation.
- A-pose success is not skeleton compatibility. Source assets remain immutable; all normalized outputs are derived artifacts.

Status: implemented for rigged humanoids in A-pose or T-pose. `modularcharacter pose`, and `extract` before it cuts parts, derive the rig class, label the rest pose from the arms ([Pose Classification](POSE_CLASSIFICATION.md)), and write `pose-profile.json`. An asset already in A-pose gets a `passed` profile with `normalization_method: none`. A T-pose asset is converted in a derived copy with its own asset ID and workspace, and the later stages run on that copy ([Pose Conversion](POSE_CONVERSION.md)); its profile needs review unless `pose.accept_converted` is on. Other poses, unrigged and partly rigged assets get `needs_review` and are left as they are. No estimator for unrigged meshes, no mesh deformation without a rig, no auto-rig, and no validation of the deformation in other poses exist.

## Stage 4 — Segmentation
Evidence order: object/collection boundaries; material/texture clues; topology; armature/vertex groups; optional local AI; review. Each mask records source mesh, domain (object/face/vertex/point), coordinate frame, method, confidence, and model provenance. A semantic mask is not automatically a valid independent mesh.

Status: for a mesh object that holds body and clothing together, `modularcharacter segment` smooths face labels that are given to it and measures their boundary, and can take the labels from masks drawn over renders from several directions ([Segmentation](SEGMENTATION.md), in Korean; issue #13, Phases 1 to 4 of five). It can cut the faces along the boundary in a derived copy and write one part file per label, each checked against the source and described by a part record. Segmented inside a job workspace, the parts carry its pose profile and can be planned and assembled; a part whose segmentation needs review is rejected by the gate. A locally installed SAM 2 can draw the masks from point, box or seed-face prompts, or in boxes a local Grounding DINO finds for words given per label (optional adapters); which words mean clothing is still a person's decision. Nothing else of this stage exists.

## Stage 5 — Extraction
Create derived meshes and preserve transforms, UVs, material indices, normals/smoothing, shape keys where feasible, vertex groups/weights, and source correspondence. Report open boundaries, non-manifold edges, fragments, overlaps, and lost attributes. Begin with already-separated objects and material-assigned regions before AI-generated cuts.

Status: implemented for object boundaries and material assignments ([Extraction](EXTRACTION.md)). Part files keep the armature that deforms them; records report raw and welded topology, the boundary edges a material split opens, and weight coverage. Opened boundaries are reported, not repaired. Parts are written with `compatibility.class: unknown`.

## Stage 6 — Geometric Normalization
Normalize units, axes, pivot, naming, and material paths. Keep source transforms and original coordinate metadata in provenance. Do not confuse mesh transform changes with armature rest-pose changes.

## Stage 7 — Skeleton profiling (Hybrid)
Extract ordered deform-bone hierarchy and rest/bind transforms from the rig as it will be exported, that is after pose normalization if a bind pose was baked. Compute versioned structural and bind-pose fingerprints. Preserve source rig by default. Canonical conversion is opt-in and requires explicit bone mapping, transform conversion, weight transfer, and representative-pose deformation tests.

Status: source profiles and fingerprint algorithm v2 are implemented ([Skeleton Fingerprint](SKELETON_FINGERPRINT.md)). The inspection stage writes a profile for every armature and extraction copies its fingerprints into skinned parts. A bone mapping and conversion exist for garments, to another character's skeleton ([Converting a Garment](CONVERSION.md)). There are no canonical profiles, by decision.

## Stage 8 — Compatibility gate
Compare fingerprint algorithm version, structural fingerprint, bind-pose fingerprint, required deform bones, hierarchy, weights, coordinate system, unit scale, pose, and attachment anchors. MVP accepts `exact` only; reject `compatible`, `convertible`, `incompatible`, and `unknown` with machine-readable reasons.

Status: implemented as `modularcharacter plan` ([Compatibility Gate](COMPATIBILITY.md)). It compares fingerprint version, both fingerprints, weight coverage, category, coordinate system, unit scale, pose profile and part file hashes, and writes an assembly plan with a reason code for every rejection. It accepts `exact`, a garment whose conversion a person approved (`converted`) and a part with an anchor, and gives `convertible`, `incompatible` and `unknown` to what it rejects. Under the default policy a part needs a passed pose profile, which assets already in A-pose get, and converted ones once a person approved the pose; required deform bones beyond the fingerprint are not checked. A part without skin weights is accepted only with an anchor a person gave (`--anchors`).

## Stage 9 — Assembly
Create a plan from eligible parts only. Apply deterministic anchors/transforms and category ordering. Check missing/duplicate categories, alignment, coverage, seams, and intersections. Keep meshes separate; no destructive weld/Boolean in MVP.

Status: implemented for skinned parts on one skeleton, and rigid parts attached to a bone by an explicit anchor, as `modularcharacter assemble` ([Assembly](ASSEMBLY.md)). Parts are ordered by category, imported, re-bound to one copy of the skeleton and exported; each part file's armature is fingerprinted again before it is used. Missing and duplicate categories, and garments of different assets in one place, are reported for review. Alignment and coverage checks are not implemented; seams and intersections are checked by `validate`.

## Stage 10 — Validation
Validate geometry, UV/material refs, transforms, skeleton/weights, representative-pose deformation, seams/intersections, and export round trip. Structural and deformation validation are both required.

Status: implemented for assembled characters as `modularcharacter validate` ([Validation](VALIDATION.md)): structure against the plan, weight integrity, materials, a follow test and a per-bone bend test, intersections between parts at rest, and open edges. A plan becomes `validated` only when every check passed. Limits are uncalibrated; self-intersection, multi-bone poses, seam matching between parts and import into Unreal are not checked.

## Stage 11 — Export
Export FBX for Unreal skeletal mesh workflows, GLB for interchange/review, and BLEND as editable intermediate. Include source part IDs, skeleton profile/version, bind-pose fingerprint, compatibility policy version, pose profile, and validation status. UE 5.9 import/animation tests are a separate acceptance gate.

Status: implemented as `modularcharacter export` ([Export](EXPORT.md)) for validated plans: one FBX per part on the whole skeleton, a combined FBX, a review GLB and an export manifest. Every FBX is read back in Blender and compared with the target skeleton. Nothing has been imported into Unreal Engine; axis, scale and root-bone behaviour there are unverified.
