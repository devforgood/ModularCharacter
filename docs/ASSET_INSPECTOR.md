# Asset Inspector Quickstart

## Requirements

- Blender 4.x. The script uses Blender's bundled Python API and requires no extra packages inside Blender.
- Python 3.10+ is used for the repository's separate tests and developer tools.

## Inspect FBX, OBJ, GLB or glTF

Run from the repository root in PowerShell:

```powershell
blender --background --python scripts/blender_inspect.py -- --input "D:\Assets\character.fbx" --output "data\reports\character.json"
```

Supported imported formats: `.fbx`, `.obj`, `.glb`, `.gltf`.

For a Blender project, pass it as Blender's startup file:

```powershell
blender --background "D:\Assets\character.blend" --python scripts/blender_inspect.py -- --output "data\reports\character.json"
```

## Report contents

- Source filename, format and SHA-256 for imported source files.
- Blender version and scene object, mesh, armature and material counts.
- Per-object hierarchy, transforms, dimensions and world-space bounds.
- Mesh vertex/edge/polygon counts and connected polygon-island count.
- UV layers, color attributes, vertex groups and armature modifiers.
- Boundary and non-manifold edge diagnostics.
- Material properties, modifiers, constraints and armature bone hierarchy.
- Warnings for missing UVs, materials or armature binding.

The source asset is not saved or overwritten. The JSON report is written to the requested output path.

## Current limitations

- The inspector does not semantically identify face, hair, body or clothing.
- Connected components are polygon islands, not semantic body-part labels.
- Boundary/non-manifold edge counts are diagnostic hints, not a quality verdict.
- OBJ generally does not contain skeleton or skin-weight information.
- Blender importer operators may vary by release; OBJ import has a compatibility fallback.
- A `.blend` file must be opened as Blender's startup file, not supplied with `--input`.

## First validation checklist

1. Run against one representative rigged FBX.
2. Confirm mesh and armature counts against Blender's Outliner.
3. Check UV, material and vertex-group data for each mesh.
4. Review warnings and the JSON report.
5. Keep the source file unchanged and retain its SHA-256 with the report.
