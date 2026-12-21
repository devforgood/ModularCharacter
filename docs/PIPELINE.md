# Character Processing Pipeline

This document is the target design. Only Stage 1 is implemented; see the status note in that stage and the [Roadmap](ROADMAP.md) for everything else.

## Stage 0 — Ingestion

Supported initial formats: FBX, OBJ, GLB/glTF. Format support is subject to Blender importer/exporter behavior.

Copy source assets into a job workspace. Compute a content hash and retain the original file unchanged.

## Stage 1 — Inspection

Collect:
- Object names, types, parent hierarchy, transforms.
- Mesh vertex/edge/polygon counts and connected components.
- Bounding boxes and dimensions.
- Material slots and texture references.
- UV layers and image dimensions.
- Armatures, bone names, hierarchy, and vertex groups.
- Existing shape keys and animation actions.
- Scene units, axis conventions, and transforms.

Output: an inspection report and warnings. No destructive edits.

Status: implemented by `scripts/blender_inspect.py` ([quickstart](ASSET_INSPECTOR.md)). The source file's own axis convention is not recorded, because Blender's importers convert it away; the report states the Blender frame its values are in. Stage 0's job workspace copy is not implemented; the inspector reads the source file in place and records its SHA-256.

## Stage 2 — Classification

Infer semantic categories at object and region level:
- head / face
- hair
- body
- clothing subcategories
- accessories
- unknown

Classification must support multiple labels and uncertainty. Unknown regions must not be silently discarded.

## Stage 3 — Segmentation

Use a layered strategy:
1. Existing object boundaries and hierarchy.
2. Material slots and texture/material clues.
3. Connected components and geometric heuristics.
4. Armature and vertex-group information.
5. Optional local AI image/point/mesh segmentation.
6. Multi-view review or correction when confidence is low.

AI predictions are hints, not unquestioned ground truth. A segmentation result must record its coordinate frame, source mesh, mask type, and confidence.

## Stage 4 — Extraction

Convert semantic masks into independent meshes. Preserve:
- transforms and source-space coordinates
- UV layers
- material indices
- normals and smoothing data where possible
- vertex groups and weights when meaningful
- provenance to the source mesh

Create boundary diagnostics for open edges, non-manifold geometry, tiny fragments, and unexpected holes.

## Stage 5 — Normalization

Normalize:
- forward/up axis and unit scale
- origin and pivot
- canonical pose (initial target: A-pose)
- naming and collection hierarchy
- material naming and texture paths

Do not automatically retarget skin weights until source and target skeleton compatibility has been evaluated.

## Stage 6 — Rigging

Rigging modes:
- preserve a compatible source armature
- map source bones to a canonical skeleton
- transfer weights to a target body
- generate a new rig only as a fallback

Record bone mapping confidence and deformation validation results.

## Stage 7 — Assembly

Assemble compatible parts using:
- canonical coordinate system and pose
- attachment anchors and relative transforms
- skeleton compatibility
- body/garment coverage and occlusion rules
- seam and intersection checks

The first milestone should support parts that already share a compatible skeleton and pose. Cross-skeleton retargeting is a later capability.

## Stage 8 — Validation

Validate:
- missing or duplicate parts
- scale and orientation
- seam gaps and intersections
- non-manifold boundaries
- UV and material references
- skeleton and weight integrity
- export/import round trip

Produce a machine-readable report and optional preview renders.

## Stage 9 — Export

Initial output targets:
- FBX for Unreal skeletal/static mesh workflows
- GLB for inspection and interchange
- Blender project file for editable intermediate results

Unreal-specific naming, skeleton assignment, material setup, and import validation should be configurable.
