# Architecture

## Product decisions
- **Skeleton policy: Hybrid.** Preserve each source skeleton by default. Convert to a versioned project canonical skeleton only through explicit bone mapping, rest/bind transform conversion, weight transfer, and deformation validation.
- **First assembly target: Same-skeleton only.** The MVP accepts only parts with verified matching structural and bind-pose fingerprints. No implicit retargeting.
- **Automation: Full as a goal.** Confidence, provenance, diagnostics, and review artifacts remain mandatory.

## System boundaries
```text
Ingest -> Inspect -> Classify -> Segment -> Extract -> Normalize
      -> Skeleton Profile -> Compatibility Gate -> Assemble
      -> Validate -> FBX/GLB/BLEND -> Unreal Engine 5.9
```
Blender/Python owns asset preparation and compatibility decisions. Unreal owns engine import, materials, animation setup, runtime part swapping, and performance-specific assembly. The factory must not depend on Unreal.

## Modules
- `core/inspection`: normalized reports, hashes, inspection data.
- `core/classification`: semantic object/region labels.
- `core/segmentation`: masks, confidence, coordinate frames, provenance.
- `core/extraction`: derived meshes and source correspondence.
- `core/normalization`: axes, units, pivots, transforms, pose.
- `core/rigging`: skeleton fingerprints, mappings, weight transfer.
- `core/compatibility`: deterministic compatibility policy and reports.
- `core/assembly`: plans, anchors, transforms, occlusion and seams.
- `core/validation`: geometry, rig, material, export and round-trip checks.
- `adapters/blender`, `adapters/ai`, `adapters/unreal`: external runtime/model boundaries.
Only inspection currently has a working entry point; the remaining modules are planned.

## Hybrid skeleton policy

### Preserve-first
Every source armature receives a profile derived from its data, not its object name. Preserve source skeleton and weights unless conversion is explicitly requested and validated.

### Skeleton profile and fingerprints
Record ordered deform-bone names, parent relationships, rest/bind transforms, deform flags, pose label, coordinate system, unit scale, source asset hash, and fingerprint algorithm version.

Compute two deterministic fingerprints:
1. **Structural fingerprint**: normalized deform-bone hierarchy and relevant bone attributes.
2. **Bind-pose fingerprint**: normalized rest/bind transforms in a declared coordinate frame.

Canonicalize serialization order and quantize floating-point values using a documented tolerance before hashing. Keep algorithm version with every profile. Names alone never establish identity.

### Compatibility classes
- `exact`: structural and bind-pose fingerprints match.
- `compatible`: approved profile equivalence with validated mapping/deformation tests.
- `convertible`: mapping exists but retargeting or weight transfer is required.
- `incompatible`: required hierarchy/pose/weight data contradicts the target.
- `unknown`: insufficient evidence.

The first assembler accepts **exact only**. Later versions may admit `compatible` after fixture-based deformation tests.

### Canonical skeleton
A versioned canonical profile is a conversion target, not a mandatory import target. Conversion records source/target profiles, mapping version, unmapped-bone policy, transform conversion, weight-transfer method, and deformation validation. Never infer canonical status from similar bone names.

## Same-skeleton assembly contract
A part is eligible only if semantic category, extraction status, mesh/material references, rig/weight integrity, skeleton profile, bind-pose fingerprint, coordinate system, unit scale, pose, and attachment anchor are known. Unknown data fails closed.

The planner rejects non-exact parts with machine-readable reasons. It must not silently retarget. Assemble body/base first, then head, hair, clothing, and accessories using explicit anchors and transforms. Preserve separate meshes; report seams/intersections rather than performing destructive Boolean unions by default.

## Provenance and AI
Every derived artifact records source asset ID/hash, source object IDs, pipeline/schema versions, operation parameters, tool/model/checkpoint versions, coordinate frame, skeleton profile, compatibility decision, warnings, confidence, and validation status. Portable paths are workspace-relative; absolute paths are opt-in.

Use deterministic geometry first. AI predictions are evidence, not ground truth. Semantic masks are not equivalent to clean topological cuts. Low-confidence face/hair/skin boundaries and destructive cuts produce review artifacts.

## Unreal Engine 5.9
Export skeletal mesh parts plus metadata. Start with shared Skeleton + Leader Pose for parts sharing the same animation pose and not requiring independent simulation. Use Copy Pose only when independent animation/physics is required. Evaluate Skeletal Mesh Merge later for performance. Blender success does not imply UE import success; keep UE import/animation smoke tests as a separate gate.
