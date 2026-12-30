# Pose Normalization

## 1. Goal and policy

Pose normalization converts imported character assets to a project-defined target pose (initially A-pose) before modular assembly. Both rigged and unrigged inputs are supported as a product goal. The pipeline is confidence-aware and fail-closed: uncertain or destructive operations produce review artifacts instead of silently entering automated assembly.

**Selected policy: Hybrid Rigged + Unrigged.**
- Preserve-first: never overwrite source assets; every result is a derived artifact.
- Rigged assets: preserve the source skeleton hierarchy and skin weights. Prefer controlled bone-transform operations. If the target pose must become the exported reference/bind pose, bake the pose only in a derived copy and update bind data consistently.
- Unrigged assets: estimate joints and body regions, deform the mesh toward the target pose, then optionally generate a rig and skin weights.
- Partial/invalid rigs: attempt a separately diagnosed repair path only when evidence is sufficient; otherwise require manual review.
- Asset-level: normalization works on the whole character before it is cut into parts. Landmark estimation needs the complete body and a rig is posed as one unit, so the stage sits directly after inspection. Its output is a derived asset with its own asset ID; classification, segmentation and extraction then run on that asset, and each part records the `pose_profile_id` it came from.
- A-pose normalization does **not** imply skeleton compatibility. The existing Same-Skeleton gate remains independent and accepts exact, versioned structural and bind-pose fingerprints only.

## 2. Input classes

| Class | Detection | Planned route |
|---|---|---|
| `rigged` | Armature plus usable deform weights | Preserve rig; estimate current pose; transform to target |
| `unrigged` | Mesh without usable armature/weights | Joint/region estimation; mesh deformation; optional auto-rig |
| `partial` | Armature exists but weights or hierarchy are incomplete | Diagnose; repair only with sufficient evidence |
| `invalid` | Corrupt or contradictory rig data | Reject or manual review |
| `unknown` | Insufficient evidence | Fail closed; manual review |

A mesh object, an armature object, and vertex groups alone are not proof of a valid skinned character. Inspection must verify actual deform-bone assignments and usable weights.

These classes describe a whole asset. Part records describe single meshes with a different vocabulary (`rig.status` and `rig.weight_status` in `part.schema.json`). Each mesh maps to a class:

| Part `rig.status` | Part `rig.weight_status` | Counts as |
|---|---|---|
| `skinned` | `valid` | `rigged` |
| `skinned` | `partial` | `partial` |
| `rigid_attached` | any | `rigged` (it follows the bone it is parented to) |
| `unrigged` | any | `unrigged` |
| `invalid` | any | `invalid` |
| `unknown` | any | `unknown` |

The asset's class is then: `invalid` if any mesh is invalid; otherwise `unknown` if any is unknown; `rigged` if all are rigged; `unrigged` if all are unrigged; `partial` for every other mix. Extraction measures weight coverage per part and records the aggregated class in the manifest (`stages.extraction.rig_status`). Hierarchy checks are not implemented, so the class reflects weight coverage only.

## 3. Processing stages

1. **Inspect** — record mesh bounds, transforms, coordinate frame, armatures, deform-bone hierarchy, vertex groups, weights, shape keys, materials, UVs, and source hash.
2. **Classify** — assign rig class and current-pose hypothesis with evidence and confidence.
3. **Estimate pose** — use deterministic geometry/rig evidence first; invoke an optional local inference adapter for ambiguous unrigged inputs. Store joint positions in an explicit coordinate frame.
4. **Plan normalization** — compute a non-destructive transform/deformation plan toward the target pose. Target proportions and joint-angle tolerances are profile data, not universal hard-coded angles.
5. **Apply** — rigged route adjusts bone transforms; unrigged route deforms mesh regions with joint-aware falloff. Preserve UVs, material indices, normals, shape keys where supported, and source correspondence.
6. **Rig if requested/required** — generate a target-compatible skeleton and weights only after geometry normalization. Rig generation and weight generation are distinct operations.
7. **Validate** — inspect symmetry, joint placement, mesh distortion, self-intersections, attribute preservation, weight integrity, and representative-pose deformation.
8. **Review or publish** — emit a derived A-pose asset only when required checks pass. Low-confidence, unsupported, or destructive cases create a review package.

## 4. Rigged route

- Preserve source hierarchy, bone identity, and weights by default.
- Identify semantic joints using hierarchy plus geometric evidence; do not rely on bone names alone.
- Compute a target pose in the armature's declared coordinate frame.
- Apply transforms to a duplicate/derived scene. Do not mutate the source file.
- Distinguish a temporary posed state from a baked reference/rest-pose change. Baking must update mesh bind matrices/armature data consistently and pass deformation tests.
- Keep the source skeleton profile and fingerprints. If the exported bind pose changes, generate a new profile/fingerprint; do not claim it is the original exact profile.

## 5. Unrigged route

- Estimate body landmarks and semantic regions using deterministic geometry first and optional local AI inference second.
- Record per-joint confidence, model/checkpoint version, coordinate frame, and provenance.
- Build a deformation field with joint-aware falloff; avoid simple rigid rotation of disconnected vertex selections where it creates gaps or pinching.
- Preserve topology and attributes where possible. Record topology changes and unsupported attributes explicitly.
- Auto-rig and weight generation are optional downstream operations, not prerequisites for producing a static A-pose mesh.
- A generated rig is a new rig profile. It must not be treated as matching an existing source skeleton without the independent compatibility gate.

## 6. Confidence and review policy

Confidence is recorded per joint and for the overall operation. Thresholds are configurable by algorithm/profile version and must be calibrated on a licensed validation set; this document does not prescribe unvalidated universal numeric thresholds.

Require manual review when:
- required shoulder, elbow, wrist, hip, or knee landmarks are missing or below configured confidence;
- left/right assignment is ambiguous;
- the estimated body regions overlap or omit significant geometry;
- deformation exceeds configured distortion/intersection limits;
- UV/material/shape-key/weight preservation cannot be verified;
- a rig is partial, invalid, or has unsupported constraints/modifiers;
- validation fixtures fail.

The default behavior for unknown status is rejection from automatic assembly, not best-effort acceptance.

## 7. Output contract

Each result records:
- source asset ID and SHA-256;
- derived asset ID and output hash;
- source and target pose labels;
- rig status and normalization method (`bone_transform`, `mesh_deformation`, `manual`, or `none` when the asset is already in the target pose);
- joint landmarks, their `coordinate_system`, per-joint confidence, and evidence;
- model/checkpoint/tool versions and parameters;
- whether rigging and weight generation were performed;
- attribute-preservation and geometry-validation results;
- run status (`planned`, `processing`, `passed`, `needs_review`, `failed`), per-check results, warnings, and algorithm/schema versions.

Pose labels, check results, the coordinate system identifier and matrices follow the shared conventions in [Architecture §7.1](ARCHITECTURE.md#71-shared-conventions).

See [pose-profile.schema.json](../schemas/pose-profile.schema.json).

## 8. Relationship to skeleton compatibility

Pose normalization is an asset-preparation operation, not a retargeting or compatibility operation. After normalization:
- compute or refresh the skeleton profile from the actual exported rig/bind data;
- compare fingerprint algorithm version, structural fingerprint, and bind-pose fingerprint;
- keep the MVP acceptance rule at `exact` only;
- reject `compatible`, `convertible`, `incompatible`, and `unknown` until their separate policies are implemented and validated.

## 9. Initial implementation order

1. Rigged pose inspection/classification and non-destructive A-pose conversion.
2. Rigged deformation fixtures and export/bind-pose validation.
3. Unrigged landmark/region estimation adapter interface and review artifacts.
4. Mesh deformation with attribute-preservation tests.
5. Optional auto-rig and weight-generation adapters, evaluated separately.
6. Manual review workflow and end-to-end licensed character fixtures.

## 10. Current implementation status

Implemented:
- the asset-level rig class, from weighted-vertex counts in the inspection report;
- rest-pose classification of fully rigged humanoids (`a_pose`, `t_pose`, `other`, `unknown`) from bone hierarchy and positions, without bone names ([Pose Classification](POSE_CLASSIFICATION.md));
- conversion of a rigged T-pose asset to A-pose in a derived copy, by turning the upper arms, baking the shape and the rest pose, with attribute and edge-distortion checks ([Pose Conversion](POSE_CONVERSION.md));
- pose-profile records and the link from parts to their asset's profile.

An asset already in A-pose gets a `passed` profile. A converted asset gets `needs_review` unless `pose.accept_converted` is on. Everything else gets `needs_review`.

Not implemented: conversion of poses other than T-pose and those between it and A-pose, the unrigged route, auto-rigging, weight generation, and self-intersection and representative-pose deformation validation of a conversion. The angle thresholds are not calibrated. What was run on real characters is in [Results on Real Characters](REAL_CHARACTER_RESULTS.md#pose).
