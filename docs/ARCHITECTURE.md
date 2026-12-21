# Architecture

## 1. Objective

Build a local-first factory that extracts reusable semantic parts from heterogeneous character assets and assembles new characters. Inputs may have unknown object organization, topology, materials, skeletons, poses, scales, and coordinate conventions.

The selected product policy is:

- **Skeleton policy: Hybrid.** Preserve a source skeleton by default. Convert a part to a project canonical skeleton only when an explicit mapping and deformation validation pass.
- **First assembly target: Same-skeleton only.** The first automated assembler accepts parts whose skeleton profile and bind-pose compatibility are verified. It does not silently retarget or mix unrelated rigs.
- **Automation: Full as a product goal.** Confidence, diagnostics, and review artifacts remain mandatory; uncertain results are not silently accepted.

## 2. System boundaries

```text
Source assets
    |
    v
Ingestion + immutable job workspace
    |
    v
Blender inspection (implemented baseline)
    |
    v
Classification + segmentation
    |
    v
Extraction + provenance
    |
    v
Normalization
    |---- preserve source rig (default)
    |---- canonical conversion (explicit opt-in)
    v
Skeleton / pose compatibility gate
    |
    v
Same-skeleton part assembly
    |
    v
Geometry + deformation validation
    |
    v
FBX / GLB / Blender deliverables
    |
    v
Unreal Engine 5.9 import and runtime modular assembly
```

The Blender/Python factory owns asset preparation and compatibility decisions. Unreal Engine owns engine-side import, materials, animation setup, runtime part swapping, and performance-specific assembly. Do not make Unreal a dependency of the core factory.

## 3. Package boundaries

Planned package layout (create modules when their first implementation lands):

- `core/inspection`: Blender-independent report models, hashes, normalization of inspection data.
- `core/classification`: semantic labels for objects and mesh regions.
- `core/segmentation`: masks, confidence, coordinate frames, provenance.
- `core/extraction`: mesh extraction and source-to-derived mappings.
- `core/normalization`: units, axes, transforms, pivots, canonical pose.
- `core/rigging`: skeleton fingerprinting, mapping, weight transfer, deformation checks.
- `core/compatibility`: deterministic compatibility rules and reports.
- `core/assembly`: assembly plans, anchors, transforms, occlusion and seam checks.
- `core/validation`: geometry, rig, material, export and round-trip validation.
- `adapters/blender`: bpy operations and headless execution.
- `adapters/ai`: optional local inference adapters; never import a specific model directly from core.
- `adapters/unreal`: export presets and optional UE-side validation helpers.

Keep policy and data contracts in core. Keep Blender, AI model, and Unreal-specific calls behind adapters.

## 4. Hybrid skeleton policy

### 4.1 Preserve-first rule

Every imported armature receives a stable skeleton profile. The profile is derived from data, not the armature object name. Preserve the source skeleton and weights unless a conversion has been explicitly requested and validated.

### 4.2 Skeleton profile

A profile records:
- ordered deform-bone names and parent relationships;
- rest/bind transforms in a declared coordinate frame;
- deform flags and relevant bone roll/orientation data;
- source armature identity and source asset hash;
- canonicalization version and fingerprint algorithm version;
- pose label and pose fingerprint;
- coordinate system and unit scale.

The fingerprint must be deterministic: sort/serialize the same normalized data in a documented order, quantize floating-point values using a documented tolerance, then hash the canonical serialization. Keep both a structural fingerprint and a bind-pose fingerprint. Do not use display names as identity.

### 4.3 Rig compatibility classes

- `exact`: same structural and bind-pose fingerprints; direct assembly candidate.
- `compatible`: explicit approved alias/profile equivalence with validated bone mapping and deformation tests; direct assembly candidate only when the compatibility rule says so.
- `convertible`: mapping exists but requires retargeting or weight transfer; not accepted by the first assembler.
- `incompatible`: missing or contradictory hierarchy, pose, or required deformation data.
- `unknown`: insufficient evidence; fail closed.

The initial same-skeleton assembler accepts `exact` only. A later release may allow `compatible` after fixture-based deformation validation.

### 4.4 Canonical skeleton

Maintain a versioned project canonical profile as a conversion target, not as a mandatory import target. Conversion must:
1. define source-to-target bone mapping and unmapped-bone policy;
2. transform rest pose and bind matrices consistently;
3. transfer or regenerate weights with recorded method and parameters;
4. run pose/deformation tests at representative animation poses;
5. store source profile, target profile, mapping version, and validation report.

Never label a part as canonical merely because its bone names resemble the canonical names.

## 5. Same-skeleton assembly contract

A part is eligible only when:
- semantic category and extraction status are known;
- mesh and material references resolve;
- rig status is valid;
- skeleton profile is present and accepted by the selected compatibility policy;
- bind-pose fingerprint matches the assembly target;
- coordinate system, unit scale, and canonical pose are known;
- required attachment anchors are present or deterministically derivable.

The assembly planner must reject mixed skeletons by default. It emits a machine-readable reason for every rejected part. No implicit retargeting is allowed in this stage.

Assembly order is data-driven (body/base first, then head, hair, clothing and accessories). Each part carries an attachment anchor, local transform, coverage/occlusion hints, and optional exclusion rules. Geometry intersections are diagnostics; do not destructively Boolean-union parts by default.

## 6. Metadata and provenance

Every source asset, skeleton profile, extracted part, assembly plan, and output has a stable ID. Every derived artifact records:
- source asset ID and SHA-256;
- source object/mesh identifiers;
- pipeline and schema versions;
- operation parameters and tool versions;
- segmentation model/checkpoint/license metadata when used;
- coordinate system, unit scale, transforms and pose;
- skeleton profile and compatibility decision;
- warnings, confidence, validation results and output paths.

Use workspace-relative paths in portable reports. Absolute paths are opt-in diagnostics only. Preserve source assets and write derived outputs to a separate job workspace.

## 7. AI and geometry policy

Use deterministic geometry and Blender data wherever possible. AI is optional evidence for ambiguous semantic classification/segmentation, not a substitute for topology validation. A semantic mask is not automatically a clean independent mesh. Record mask type, coordinate frame, confidence, model/checkpoint checksum, and review status.

Low-confidence face/hair/skin boundaries, destructive cuts, and uncertain rig mappings must produce review artifacts. Local inference is the default; code, weights, and dataset licenses are reviewed independently.

## 8. Runtime target: Unreal Engine 5.9

The factory exports standardized skeletal mesh parts plus metadata. UE-side assembly should initially use a shared Skeleton and Leader Pose Component for parts that share the same animation pose and do not require independent simulation. Use Copy Pose From Mesh only when a child needs independent animation/physics behavior. Evaluate Skeletal Mesh Merge later for large numbers of characters or draw-call reduction; it has different runtime cost and feature constraints.

The factory must not assume that a successful Blender assembly guarantees a successful UE import. Keep an Unreal import/animation smoke test in the export phase.

## 9. Implementation status

The repository currently has a Blender headless inspector and schema/CI foundations. Classification, semantic segmentation, extraction, skeleton profiling, compatibility, assembly, and Unreal integration remain planned. Do not describe these stages as implemented until code and tests exist.
