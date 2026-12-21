# Asset Inspector Quickstart

## Requirements

- Blender 4.x. The script uses Blender's bundled Python API and requires no extra packages inside Blender. Blender 4.5.18 LTS is the tested version; other releases are untested.
- `blender` must be on `PATH`, or replace `blender` in the commands below with the full path to `blender.exe`.
- Python 3.10+ is used for the repository's separate tests and developer tools.

## Inspect FBX, OBJ, GLB or glTF

Run from the repository root in PowerShell:

```powershell
blender --background --python-exit-code 1 --python scripts/blender_inspect.py -- --input "D:\Assets\character.fbx" --output "data\output\reports\character.json"
```

`--python-exit-code 1` makes Blender exit with a non-zero code if the script fails; without it Blender can report success after an error.

Supported imported formats: `.fbx`, `.obj`, `.glb`, `.gltf`.

With `--input`, the script first resets Blender to an empty factory-settings scene, so the report contains only what the file imports. For glTF it also turns off the importer's bone-shape helper mesh (`Icosphere`). Your startup file and preferences are not used, and a `.blend` passed on the same command line is discarded.

For a Blender project, pass it as Blender's startup file:

```powershell
blender --background "D:\Assets\character.blend" --python-exit-code 1 --python scripts/blender_inspect.py -- --output "data\output\reports\character.json"
```

Write reports under `data\output\`, which git ignores. Other paths under `data\` are not ignored, and a report contains the absolute path of the source file.

## Report contents

- Source filename, format and SHA-256 for imported source files.
- Blender version and scene object, mesh, armature and material counts. The material count covers materials assigned to scene objects only.
- Per-object hierarchy, transforms, dimensions and world-space bounds.
- Mesh vertex/edge/polygon counts and connected polygon-island count.
- UV layers, color attributes, vertex groups and armature modifiers.
- Boundary and non-manifold edge diagnostics.
- Material name, viewport color and Principled BSDF base color, roughness and metallic defaults; modifiers, constraints and armature bone hierarchy.
- Warnings for missing UVs, materials or armature binding.

The source asset is not saved or overwritten. The JSON report is written to the requested output path.

Top-level report keys: `schema_version`, `generated_at`, `source`, `blender`, `scene`, `objects`, `warnings`. The layout is defined by `schemas/inspection-report.schema.json`. It is a raw inspection result, not a character record (`schemas/character.schema.json`); the conversion between the two does not exist yet ([Known Issues](KNOWN_ISSUES.md), KI-2).

## Current limitations

Defects, with details and suggested fixes in [Known Issues](KNOWN_ISSUES.md):

- For glTF, `connected_component_count` and `boundary_edge_count` reflect the format's split vertices, not the surface: a closed cube is reported as 6 islands (KI-13).
- `rotation_euler` is not meaningful for objects that use quaternion rotation, which is what Blender's glTF importer produces (KI-3).
- Texture references, image dimensions, shape keys, animation actions and axis conventions are not reported (KI-4).
- `source.path` is an absolute local path (KI-5).

By design:

- The inspector does not semantically identify face, hair, body or clothing.
- Connected components are polygon islands, not semantic body-part labels.
- Boundary/non-manifold edge counts are diagnostic hints, not a quality verdict.
- OBJ generally does not contain skeleton or skin-weight information.
- Blender importer operators may vary by release; OBJ import has a compatibility fallback.
- A `.blend` file must be opened as Blender's startup file, not supplied with `--input`.

## First validation checklist

1. Run against one representative rigged FBX.
2. Confirm mesh and armature counts against Blender's Outliner, and that no startup-scene objects (`Cube`, `Camera`, `Light`) appear in the report.
3. Check UV, material and vertex-group data for each mesh.
4. Review warnings and the JSON report.
5. Keep the source file unchanged and retain its SHA-256 with the report.
