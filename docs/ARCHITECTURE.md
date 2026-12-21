# Architecture

## 1. Objective

Convert heterogeneous source character assets into a library of interoperable character parts, then assemble and export new characters with minimal manual intervention.

Inputs may contain:
- One or many mesh objects.
- Joined or separated body and clothing geometry.
- Unknown naming conventions and hierarchy.
- Missing, partial, or incompatible armatures.
- Different poses, scales, axes, and material layouts.
- Overlapping geometry and hidden/internal surfaces.

The system must inspect and report these conditions rather than assume a clean source.

## 2. High-level components

```text
                  ┌──────────────────────┐
                  │ Asset Ingestion      │
                  │ FBX / OBJ / GLB      │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Asset Inspector       │
                  │ meshes / UV / rig     │
                  │ materials / bounds    │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Semantic Analysis     │
                  │ classification       │
                  │ confidence + review   │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Segmentation          │
                  │ geometry + AI hints   │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Part Extraction       │
                  │ mesh / material / UV  │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Normalization         │
                  │ pose / scale / axes   │
                  │ topology / skeleton   │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Part Compatibility    │
                  │ sockets / bounds      │
                  │ skeleton / seams      │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Character Assembly    │
                  │ fit / hide / merge    │
                  └──────────┬───────────┘
                             v
                  ┌──────────────────────┐
                  │ Validation + Export   │
                  │ FBX / GLB / UE        │
                  └──────────────────────┘
```

## 3. Module responsibilities

These are the intended modules. Today only `core.inspection` is implemented: topology diagnostics, file hashing and report-to-record conversion, used by the Blender entry point `scripts/blender_inspect.py`. The other core modules and the adapter packages have not been created.

### Core
- `inspection`: inspect scene, object, mesh, material, UV, armature, and bounds.
- `classification`: assign semantic labels to objects and mesh regions.
- `segmentation`: produce face/vertex/point masks with confidence and provenance.
- `extraction`: create independent part meshes while retaining source references.
- `normalization`: normalize axis, scale, pose, origin, and naming.
- `rigging`: inspect, map, transfer, or generate skeleton and skin weights.
- `assembly`: select compatible parts, align them, resolve seams, and build a character.

### Adapters
- `ai`: optional local inference adapters. Core code must not depend directly on one model vendor.
- `blender`: Blender Python operations and headless batch execution.
- `unreal`: export conventions and optional Unreal-side validation tooling.

## 4. Processing contract

Each pipeline stage:
1. Accepts explicit input artifacts and configuration.
2. Produces deterministic outputs where possible.
3. Emits structured diagnostics and confidence values.
4. Never overwrites original input files.
5. Can be rerun independently using a manifest.

## 5. Metadata

Every source asset and extracted part must have a stable ID and provenance record.

A part record should include:
- part ID and category
- source asset ID and source object names
- source file hash
- mesh statistics and bounding box
- coordinate system and unit scale
- pose and skeleton identifiers, if known
- material and texture references
- segmentation method and model version, if applicable
- confidence and validation warnings
- compatibility profile and export status

See the JSON schemas in `/schemas`. The inspection report schema describes what the inspector writes today. The character and part schemas are drafts: several fields in the list above are not defined in `part.schema.json` yet ([Known Issues](KNOWN_ISSUES.md), KI-10).

## 6. Important engineering constraints

- Do not assume object names are meaningful.
- Do not assume one mesh object equals one semantic body part.
- Do not assume visible surface regions map cleanly to independent closed meshes.
- Preserve UVs and material assignments during extraction where possible.
- Treat face/skin, hair, and clothing as potentially intersecting or layered geometry.
- Separate semantic segmentation from topological separation: a label mask does not automatically create a clean, watertight part.
- Make manual correction possible at every stage even when the target workflow is fully automated.

## 7. Initial implementation order

1. Blender headless runner and import/export smoke tests.
2. Asset inspection report in JSON.
3. Stable asset and part metadata schemas.
4. Deterministic extraction for already-separated objects/material regions.
5. AI-assisted segmentation adapter.
6. Mesh cutting, boundary repair, and part validation.
7. Skeleton and pose normalization.
8. Cross-source assembly and Unreal export validation.
