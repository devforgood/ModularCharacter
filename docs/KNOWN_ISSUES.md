# Known Issues

Defects, inconsistencies, and open decisions. Each entry states what is wrong, why it matters, and the suggested fix. Remove an entry when the fix is merged; numbers are not reused, so gaps are entries that were fixed.

## Inspector limitations

### KI-4 — Inspection fields still missing

- The source file's own axis convention and unit are not recorded. Blender's importers convert every file into Blender's frame (Z up, -Y forward) before the inspector sees it, so `scene.coordinate_frame` describes the report, not the source. Recovering the original convention needs format-specific parsing outside Blender (for example the FBX `GlobalSettings` block).
- Bounds are reported only for mesh objects.
- Actions are listed by name and frame range only. Which bones or properties an action animates is not recorded.
- Only image textures wired into a material's node tree are found. Texture files that sit next to the asset but are not referenced by a material are not listed.

### KI-14 — Not validated on real character assets

Every test uses a generated asset: a cube, a plane, and a two-bone armature. It exercises each code path but says little about real exports, which bring multiple UV sets, many materials, deep bone hierarchies, namespaces, non-uniform scale, and importer quirks. On a generated 328k-triangle mesh the inspector ran in under 10 seconds including Blender startup; real character performance has not been measured.

Suggested fix: obtain a small set of characters with clear redistribution rights (see the evaluation protocol in [AI model policy](AI_MODELS.md)), run the [first validation checklist](ASSET_INSPECTOR.md#first-validation-checklist), and record the results.

## Testing and CI gaps

### KI-7 — Only one Blender version is tested

The Blender tests run on Blender 4.5.18 LTS, on Windows locally and on Linux in CI. Other 4.x releases and Blender 5.x are untested, and the script uses operators and properties that change between releases (`use_nodes`, the OBJ importer, glTF import options).

Suggested fix: decide the supported range, then add those versions to the `blender` CI job as a matrix.

### KI-8 — Declared runtime dependencies are not used

`pydantic` and `PyYAML` are runtime dependencies, but no code imports them yet. The inspection package is deliberately standard-library only so that Blender's Python can import it. Remove the two dependencies or start using them when the first configuration lands in Phase 2.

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
