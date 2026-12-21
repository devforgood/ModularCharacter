# Known Issues

Defects, inconsistencies, and open decisions found by reviewing the repository on 2026-12-21. Each entry states what is wrong, why it matters, and the suggested fix. Remove an entry when the fix is merged.

Blender was not available where this review was done, so the Blender-behavior entries (KI-1, KI-3) come from reading the code and are not yet reproduced. Reproduce KI-3 before and after fixing it; KI-1 has a fix that still needs to be confirmed in Blender.

## Inspector defects

### KI-1 — Startup scene objects leak into the report (fix applied, not yet verified)

`scripts/blender_inspect.py` used to import the asset into whatever scene Blender started with. With `blender --background --python ...` that is the default startup scene, which normally contains a cube, a camera, a light, and a default material. The report counted and listed these as if they belonged to the asset.

Fix: when `--input` is given, the script now resets Blender to an empty factory-settings scene before importing, and `material_count` counts only materials assigned to scene objects instead of every entry in `bpy.data.materials`.

Remaining work: the fix has not been run in Blender. Inspect a file with a known object count, confirm the report lists no `Cube`, `Camera`, or `Light`, and confirm FBX and glTF import still work after the factory reset. Then remove this entry.

### KI-2 — The report does not match any schema

The report declares `"schema_version": "1.0"`, the same version string as `schemas/character.schema.json`, but it is a different shape. The character schema requires `asset_id` and an `inspection` object; the report has neither and puts its counts under `scene`. Nothing in the repository validates a report.

Suggested fix: add `schemas/inspection-report.schema.json` describing what the script actually writes, validate a sample report in tests, and document how a report becomes a character record (who assigns `asset_id`, which report fields map into `inspection`).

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

## Testing and CI gaps

### KI-7 — The inspector is never executed by tests or CI

The only test asserts the package version. CI byte-compiles the Blender script, which catches syntax errors only. KI-1 and KI-3 are the kind of defect this leaves undetected.

Suggested fix: add a CI job that downloads a pinned Blender release and runs the inspector on a generated primitive scene, then asserts on the report. Move logic that does not need `bpy` (hashing, component counting over plain index data, report assembly) into `src/modularcharacter/core/inspection` so it can be unit-tested without Blender.

### KI-8 — Dependencies are declared twice and not used

`pyproject.toml` and `requirements.txt` both list the same packages and can drift apart. `pydantic` and `PyYAML` are runtime dependencies, but no code imports them yet.

Suggested fix: keep `pyproject.toml` as the source of truth and either delete `requirements.txt` or reduce it to `-e .[dev]`.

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
