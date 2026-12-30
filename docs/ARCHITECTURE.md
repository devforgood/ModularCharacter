# Architecture

## 1. Objective
Convert heterogeneous source character assets into reusable modular parts, then assemble new characters with minimal manual intervention. Inputs may have joined/separated geometry, unknown naming, missing or incompatible armatures, different poses/scales/axes, and layered surfaces.

## 2. Product decisions
- **Hybrid skeleton policy:** preserve each source skeleton and skin weights by default. A versioned project canonical skeleton is an optional conversion target, never a mandatory import format.
- **Same-skeleton MVP:** first automated assembly accepts only parts whose structural and bind-pose fingerprints match exactly under the same fingerprint algorithm version. No implicit retargeting.
- **Fail closed:** missing/unknown rig, transform, pose, or extraction data makes a part ineligible for automated assembly.
- **Full automation goal:** AI predictions retain confidence and provenance; uncertain/destructive boundaries produce review artifacts.
- **Pose normalization:** support both rigged and unrigged assets. Rigged assets use preserve-first bone transforms; unrigged assets use landmark/region estimation, mesh deformation, and optional auto-rig/weight generation. Low-confidence or failed results require review. See [Pose Normalization](POSE_NORMALIZATION.md).

## 3. System boundaries and data flow
```text
Ingest -> Inspect -> Pose Normalization -> Classify -> Segment -> Extract
      -> Normalize -> Skeleton Profile -> Compatibility Gate
      -> Assemble -> Validate -> FBX/GLB/BLEND -> Unreal Engine 5.9
```
Pose normalization is an asset-level stage: it needs the whole body to estimate landmarks and poses a rig as one unit, so it runs before the character is cut into parts and produces a derived asset that the later stages consume. Skeleton profiling runs after it because baking a pose changes the bind pose and therefore the fingerprint.
Blender/Python owns inspection, geometry processing, pose normalization, skeleton profiling, compatibility decisions, and asset export. Unreal owns engine import, material/animation setup, runtime part swapping, and performance-specific assembly. The factory must remain usable without Unreal.

## 4. Module responsibilities
Implemented: `core.inspection` (topology diagnostics, file hashing, report-to-record conversion), `core.extraction` (material split planning, part IDs, part records, diagnostics), `core.rigging` (source skeleton profiles, fingerprint algorithm v1, asset-level rig class), `core.pose` (rig class, rest-pose classification, pose and conversion profiles; the conversion itself is `scripts/blender_pose_convert.py`), `core.compatibility` (same-skeleton gate and assembly plan), `core.approval` (the record of a person's approval of a pose profile or segmentation that needs review, valid for the hashes of the files reviewed), `core.assembly` (assembly order and category checks; the assembly itself is `scripts/blender_assemble.py`), `core.validation` (verdicts on measurements taken by `scripts/blender_validate.py`), `core.export` (export names; the export itself is `scripts/blender_export.py`), `core.customization` (parameter catalog, mapping of existing shape keys to it, bone-driven parameters from a humanoid rig, presets and the verdict on a preview, a character's parameters for export), `core.segmentation` (face graph with raw and welded topology, face labels, fusion of evidence from several views, label refinement, boundary measures, the plan of a cut along the boundary and of the separation into one part per label, for a mesh that holds body and clothing in one object; the mesh is read, drawn, cut and separated by `scripts/blender_segment.py`), `adapters/vision` (masks read from files; a SAM 2 adapter that runs `scripts/sam2_masks.py`, with Grounding DINO when words are given, in a separate Python environment holding PyTorch and the models, so the package itself imports none of them), `adapters/blender` (headless runner, scene setup), `config` (validated YAML settings), and `cli` (job workspace and manifest). Code that touches Blender data lives in `scripts/blender_inspect.py` and `scripts/blender_extract.py`. Other modules are planned.

`core` and `adapters/blender/scene.py` are also imported by the Blender scripts, so they use only the standard library.

### Core
- `inspection`: normalized reports, hashes, source asset records.
- `classification`: semantic object/region labels and subcategories.
- `segmentation`: face/vertex/point masks, confidence, coordinate frame, provenance.
- `extraction`: derived meshes and source correspondence.
- `normalization`: axes, units, pivots, transforms.
- `pose`: pose classification, landmark estimation, A-pose planning/application, mesh deformation, and pose validation.
- `rigging`: skeleton profiles, fingerprints, explicit bone mappings, weight transfer, optional auto-rig adapters.
- `compatibility`: deterministic compatibility classification and rejection reasons.
- `assembly`: plans, anchors, transforms, occlusion and seams.
- `validation`: geometry, rig, material, export, and round-trip checks.

### Adapters
- `adapters/blender`: Blender Python operations and headless batch execution.
- `adapters/ai`: replaceable local inference backends for segmentation, landmarks, and optional rigging.
- `adapters/unreal`: export conventions and optional UE-side validation.

## 5. Hybrid skeleton policy

### 5.1 Preserve-first
Every imported armature receives a profile derived from its data, not its object name. Preserve source hierarchy, rest pose, and weights unless conversion is explicitly requested. Never mutate the source artifact.

### 5.2 Skeleton profile and fingerprints
Record ordered deform-bone names, parent relationships, deform flags, rest/bind matrices in a declared coordinate frame, pose label, coordinate system, unit scale, source asset hash, profile kind, and fingerprint algorithm version.

Compute two deterministic fingerprints:
1. **Structural fingerprint:** normalized deform-bone hierarchy and relevant attributes.
2. **Bind-pose fingerprint:** normalized rest/bind transforms in the declared coordinate frame.

Canonicalize serialization order and quantize floating-point values with a documented tolerance before hashing; algorithm v1 is specified in [Skeleton Fingerprint](SKELETON_FINGERPRINT.md) and implemented for source profiles. Names alone never establish compatibility. Fingerprint algorithm version is part of the profile and comparison key.

### 5.3 Compatibility classes
- `exact`: structural and bind-pose fingerprints match.
- `compatible`: approved profile equivalence with validated mapping/deformation tests.
- `convertible`: a mapping exists but retargeting or weight transfer is required. Given to a garment when `plan` gets a mapping file for its skeleton, and always rejected.
- `converted`: the skin weights were taken from a body on the target skeleton ([Converting a Garment](CONVERSION.md)). Accepted only with a person's approval, and never called `exact`.
- `incompatible`: hierarchy, pose, or required weights contradict the target.
- `unknown`: insufficient evidence.

The MVP accepts **exact only**. A rigid part has no skeleton to compare and is `anchored` when a person says which bone it hangs on; without that it is `unknown`. The gate that applies this is specified in [Compatibility Gate](COMPATIBILITY.md). Later versions may admit `compatible` after repeatable deformation fixtures pass.

### 5.4 Canonical skeleton conversion
A versioned canonical profile is an optional target. Conversion must record source/target profiles, mapping version, unmapped-bone policy, transform conversion, weight-transfer method, and deformation validation. No implicit name-based mapping or silent weight loss.

## 6. Same-skeleton assembly contract
A part is eligible only when category, extraction status, mesh/material references, rig/weight integrity, skeleton profile, both fingerprints, coordinate system, unit scale, pose, and attachment anchor are known. The planner rejects non-exact parts with machine-readable reasons.

Assemble body/base first, then head, hair, clothing, and accessories using explicit anchors/transforms. Keep meshes separate in the MVP; report seams/intersections instead of destructive Boolean unions by default.

## 7. Metadata and provenance
Every derived artifact records source asset ID/hash, source object IDs, schema/pipeline versions, operation parameters, tool/model/checkpoint versions, coordinate frame, skeleton profile, compatibility decision, warnings, confidence, and validation status. Portable paths are workspace-relative; absolute paths are opt-in.

Inspection reports are raw inspector output; character records are stable asset metadata; part, skeleton-profile, pose-profile, and assembly-plan documents are separate contracts.

### 7.1 Shared conventions
Every contract uses the same representation for the same thing. `tests/test_schemas.py` enforces these.

| Thing | Convention |
|---|---|
| Matrix | Row-major 4x4 as four arrays of four numbers, column-vector convention: translation is the last element of the first three rows. Never a flat list of 16. |
| Coordinate system | The identifier `blender_z_up_neg_y_forward` (right-handed, Z up, -Y forward) in a field named `coordinate_system`. It is the only value until another frame is produced. Inspection reports additionally spell the same frame out as `scene.coordinate_frame`. |
| Pose label | `a_pose`, `t_pose`, `other`, or `unknown`. Null means not yet classified. |
| Fingerprint | `sha256:` followed by 64 lowercase hex digits. The prefix marks a hash of a canonical serialization, compared only under the same `fingerprint_version`. |
| File hash | 64 lowercase hex digits of the file's SHA-256, without a prefix. |
| Check result | `not_run`, `passed`, `needs_review`, `failed`, plus `not_applicable` where a check can be irrelevant. |
| Asset ID | `asset-` plus the first 16 hex digits of the source file's SHA-256. |
| Part ID | `part-`, the asset's 16 digits, and 8 hex digits derived from extraction method, object name and material name. |
| Path | Relative to the job workspace, with forward slashes. Absolute paths are opt-in. |

Rig state has two levels with different vocabularies. A part's `rig.status` (`skinned`, `rigid_attached`, `unrigged`, `invalid`, `unknown`) describes one mesh. An asset's `rig_status` in a pose profile (`rigged`, `unrigged`, `partial`, `invalid`, `unknown`) is derived from its parts; the mapping is in [Pose Normalization §2](POSE_NORMALIZATION.md#2-input-classes).

### 7.2 Schema versions
| Schema | Version | Written by |
|---|---|---|
| `inspection-report` | 1.3 (1.1 and 1.2 still accepted) | `scripts/blender_inspect.py` |
| `character` | 1.0 | `modularcharacter inspect` / `extract` |
| `part` | 1.4 (1.0 to 1.3 still accepted) | `modularcharacter extract` / `segment --separate` / `convert` |
| `manifest` | 1.4 (1.0 to 1.3 still accepted) | `modularcharacter inspect` / `extract` / `parameters` / `segment` / `convert` |
| `skeleton-profile` | 1.1 (1.0 still accepted) | `modularcharacter inspect` / `extract` (source profiles) / `convert` (converted ones) |
| `conversion-record` | 1.3 (1.0 to 1.2 still accepted) | `modularcharacter convert` |
| `bone-mapping` | 1.0 | a person, from a draft of `modularcharacter convert --propose-mapping`; read by `convert --mapping` |
| `pose-profile` | 1.0 | `modularcharacter pose` / `extract` |
| `attachment-anchors` | 1.0 | a person; read by `modularcharacter plan --anchors` and `run --anchors` |
| `assembly-plan` | 1.17 (1.0 to 1.16 still accepted) | `modularcharacter plan` / `assemble` / `validate` / `export` |
| `approvals` | 1.2 (1.0 and 1.1 still accepted) | `modularcharacter approve` |
| `validation-approvals` | 1.3 (1.0 to 1.2 still accepted) | `modularcharacter approve --subject validation` |
| `pair-baseline` | 1.0 | `modularcharacter approve --subject validation --check intersections --keep-pairs` / `decide --keep-pairs`; read by `validate` and `export` |
| `review-decisions` | 1.1 (1.0 still accepted) | `modularcharacter decide` (rejections and requests for changes; never an approval; [ComfyUI Extension](COMFYUI_EXTENSION.md)) |
| `intersection-baseline` | 1.3 (1.0 to 1.2 still accepted) | `modularcharacter extract` / `segment --separate` / `convert` |
| `run-report` | 1.13 (1.0 to 1.12 still accepted) | `modularcharacter run` / `resume` |
| `export-manifest` | 1.17 (1.0 to 1.16 still accepted) | `modularcharacter export` |
| `parameter-catalog` | 1.0 | the built-in catalog file; read by `modularcharacter parameters` |
| `deformation-profile` | 1.1 (1.0 still accepted) | `modularcharacter parameters` |
| `body-fit-request` | 1.0 | a person, from the draft of `modularcharacter body-template`; read by `modularcharacter body-fit` ([Body Fit](BODY_FIT.md)) |
| `body-fit-report` | 1.0 | `modularcharacter body-fit` |
| `body-reconstruction-report` | 1.1 (1.0 still accepted) | `core.body_reconstruction` assessment core (measurements supplied by an adapter) |
| `body-reconstruction-binding` | no version field | a person; read by `modularcharacter run --body-reconstruction` ([Run](RUN.md#body-reconstruction-review-in-a-run)) |
| `body-template-profile` | 1.0 | `modularcharacter body-template` or a person; read by `modularcharacter body-fit` ([Body Template](BODY_TEMPLATE.md), [Body Template Fitting](BODY_TEMPLATE_FITTING_CONTRACT.md)) |
| `body-region-approval` | 1.0 | one record of `body-region-approvals` |
| `body-region-approvals` | 1.0 | `modularcharacter decide --decision approve` on a body region ([Body Region Approval Store](BODY_REGION_APPROVAL_STORE.md)) |
| `body-region-decisions` | 1.0 | `modularcharacter decide` on a body region: rejections and requests for changes |
| `customization-preset` | 1.0 | `modularcharacter customize` |
| `customization-result` | 1.0 | `modularcharacter customize` |

A schema that code writes is versioned `MAJOR.MINOR`: adding an optional field raises the minor number, anything that can make an existing record invalid raises the major number, and the writer's version constant changes in the same commit. The schema's `schema_version` lists every version it still accepts. A contract-only schema may still change freely at 1.0, because no records of it exist; it comes under the rule when the first code writes it.

## 8. AI and geometry constraints
Do not assume object names are meaningful or one mesh object equals one semantic part. A semantic mask is not automatically a valid topological cut or watertight mesh. Prefer object/material/vertex-group evidence before AI inference. Preserve UVs, material indices, normals, transforms, shape keys, and weights where possible. Low-confidence or destructive cuts require review artifacts.

## 9. Unreal Engine 5.9
Export skeletal mesh parts plus metadata. Start with shared Skeleton + Leader Pose for parts using the same animation pose and not requiring independent simulation. Use Copy Pose only when independent animation/physics is required. Evaluate Skeletal Mesh Merge later. Blender validation does not imply UE import validation.

## 10. Implementation order
1. Harden inspection against real character assets.
2. Deterministic extraction of already-separated objects/material regions.
3. Classification and segmentation with confidence/review.
4. Rigged pose normalization and deformation/export fixtures.
5. Unrigged landmark estimation, mesh deformation, and optional auto-rig/weight generation.
6. Hybrid skeleton profiling and fingerprint fixtures.
7. Same-skeleton compatibility gate and assembly MVP.
8. Unreal Engine 5.9 import/animation validation.
9. Cross-skeleton conversion and retargeting.
