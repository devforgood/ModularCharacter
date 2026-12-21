# Known Issues

Defects, inconsistencies, and open decisions found by reviewing the repository on 2026-12-21. Each entry states what is wrong, why it matters, and the suggested fix. Remove an entry when the fix is merged.

KI-3 comes from reading the code and has not been reproduced in Blender yet. Reproduce it before and after fixing it.

## Inspector defects

### KI-2 — No defined path from an inspection report to a character record

The report now has its own schema, `schemas/inspection-report.schema.json`, and the Blender tests validate real reports against it. What is still missing is the step that turns a report into a character record (`schemas/character.schema.json`): nothing assigns `asset_id`, and the mapping from the report's `scene` and `objects` into the record's `inspection` object is not defined or implemented. Both documents also use the version string `"1.0"` although they are versioned independently.

Suggested fix: define the mapping in `src/modularcharacter/core/inspection`, decide how `asset_id` is derived (for example from the source SHA-256), and test it with a report produced by the Blender tests.

### KI-3 — Rotation is wrong for objects not in Euler mode

The report writes `rotation_euler` regardless of the object's `rotation_mode`. Blender's glTF importer sets objects to quaternion rotation, in which case `rotation_euler` does not describe the object's orientation. The report also has no world transform, only local location, rotation, and scale.

Suggested fix: record `rotation_mode` and `matrix_world` (or a decomposed world transform), and treat the Euler value as informational.

### KI-4 — Stage 1 fields that are not collected

[Pipeline Stage 1](PIPELINE.md#stage-1--inspection) lists these, and the script does not collect them:

- texture references and image dimensions
- shape keys
- animation actions
- axis conventions (only unit system and scale length are recorded)

Bounds are reported only for mesh objects.

### KI-5 — Reports contain absolute local paths

`source.path` is the resolved absolute path of the input, which usually includes the local user name. Reports are meant to be kept with provenance records and may be shared.

Suggested fix: store the path relative to the job workspace, or make the absolute path opt-in.

### KI-6 — Minor

- Every unrigged mesh gets its own "has no armature modifier" warning in addition to the scene-level one, which is noisy for static assets.
- `_edge_polygon_counts` runs twice per mesh; on large meshes this doubles the cost of the topology diagnostics.

### KI-13 — Topology counts are misleading for glTF

glTF stores a separate vertex wherever UVs or normals are discontinuous, and Blender imports those vertices unmerged. A closed cube exported to GLB comes back as six unconnected quads: the inspector reports `connected_component_count` 6 instead of 1 and counts every edge as a boundary edge. The same asset as FBX or OBJ reports 1 component and no boundary edges. The numbers are a correct description of the imported mesh but not of the surface, so they cannot be compared across formats or used as-is for the Stage 3 connected-component heuristics.

Suggested fix: report a second set of counts computed after welding vertices by position (with a tolerance), next to the raw counts.

## Testing and CI gaps

### KI-7 — Inspection logic cannot be unit-tested without Blender

`tests/test_blender_inspector.py` now runs the inspector in a real Blender against a generated rigged asset in FBX, GLB, OBJ and `.blend` form, locally and in the `blender` CI job. All logic still lives in the Blender script, so every test needs Blender, and only one Blender version (4.5.18 LTS) is exercised. The `blender` CI job was written without being run on GitHub; confirm its first run.

Suggested fix: move logic that does not need `bpy` (hashing, component counting over plain index data, report assembly) into `src/modularcharacter/core/inspection`, and add a second Blender version to the CI matrix once the supported range is decided.

### KI-8 — Declared runtime dependencies are not used

`pydantic` and `PyYAML` are runtime dependencies, but no code imports them yet. Remove them or start using them when the first models and configuration land.

## Documentation and schema inconsistencies

### KI-9 — Part taxonomy differs between documents

| Source | Categories |
|---|---|
| `README.md` | Head/Face, Hair, Body, Clothing (armor, shoes, and accessories folded into Clothing) |
| `docs/PIPELINE.md` Stage 2 | head/face, hair, body, clothing subcategories, accessories, unknown |
| `schemas/part.schema.json` | head, face, hair, body, clothing, armor, footwear, accessory, unknown |

The README also requires nested parts, but the schema has a flat `category` enum and no parent or subcategory field.

This is an open decision. Recommendation: make the schema enum canonical, describe the README table as top-level groups, and add an optional `parent_part_id` (or `subcategory`) field before Phase 2 writes the first part records.

### KI-10 — Part schema is missing fields the architecture requires

[Architecture §5](ARCHITECTURE.md#5-metadata) lists fields a part record should include. These have no definition in `schemas/part.schema.json`: source file hash, bounding box, coordinate system and unit scale, material and texture references, export status. They are accepted only because the schema allows additional properties, so they are neither typed nor validated.

### KI-11 — Data directories are documented but not created

`.gitignore` keeps `.gitkeep` files for `data/input`, `data/processed`, `data/output`, and `models`, but none of those directories or files exist. `config/` is also described in the README and absent. The directories should be created when the first code that uses them lands; until then the README marks them as planned.

`.gitignore` ignores `*.png`, `*.jpg`, and other image types repository-wide. Documentation images and small test textures will need an explicit exception.

### KI-12 — No license file

The README states that a license will be chosen before public distribution. The GitHub remote exists, so if the repository is public it is currently "all rights reserved" by default, and outside contributions have no defined terms. Decide before accepting contributions or publishing fixtures.
