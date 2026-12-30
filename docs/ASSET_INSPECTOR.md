# Asset Inspector Quickstart

## Requirements

- Blender 4.x. The script uses Blender's bundled Python API and requires no extra packages inside Blender. Blender 4.5.18 LTS is the tested version; other releases are untested.
- `blender` must be on `PATH`, or replace `blender` in the commands below with the full path to `blender.exe`.
- Run the script from a checkout of this repository. It imports helper modules from `src/`.
- Python 3.10+ is used for the repository's separate tests and developer tools.

## Inspect FBX, OBJ, GLB or glTF

`python -m modularcharacter inspect FILE` runs the inspector for you and files the report in a job workspace; see [Extraction](EXTRACTION.md). The rest of this page describes running the script directly, which needs nothing but Blender.

Run from the repository root in PowerShell:

```powershell
blender --background --python-exit-code 1 --python scripts/blender_inspect.py -- --input "D:\Assets\character.fbx" --output "data\output\reports\character.json"
```

`--python-exit-code 1` makes Blender exit with a non-zero code if the script fails; without it Blender can report success after an error. `python -m modularcharacter inspect` adds `--factory-startup --offline-mode --disable-autoexec`, so that your preferences and add-ons, the network and scripts stored in a `.blend` have no part in the report; add them here for the same result.

Supported imported formats: `.fbx`, `.obj`, `.glb`, `.gltf`.

Blender's standard FBX importer reads binary FBX 7.1 (2011) and newer. An older or ASCII FBX file is read with the newer importer that Blender 4.5 added, and the report's first warning says so: `Read with Blender's newer FBX importer because it is FBX version 6.1 (6100).` With a Blender that has only the standard importer, such a file fails with that reason. The standard importer stays the default for the files it can read, because skeleton fingerprints depend on the bone orientations an importer produces.

With `--input`, the script first resets Blender to an empty factory-settings scene, so the report contains only what the file imports. For glTF it also turns off the importer's bone-shape helper mesh (`Icosphere`). Your startup file and preferences are not used, and a `.blend` passed on the same command line is discarded.

For a Blender project, pass it as Blender's startup file:

```powershell
blender --background "D:\Assets\character.blend" --python-exit-code 1 --python scripts/blender_inspect.py -- --output "data\output\reports\character.json"
```

Write reports under `data\output\`, which git ignores. Other paths under `data\` are not ignored.

### Options

| Option | Default | Meaning |
|---|---|---|
| `--input PATH` | none | File to import. Omit it to inspect the scene Blender already has open. |
| `--output PATH` | required | Where to write the JSON report. |
| `--weld-tolerance N` | `1e-5` | Distance in scene units below which vertices count as one for the welded topology counts. `0` merges only exactly equal positions. |
| `--include-absolute-paths` | off | Record absolute paths of the source file and its textures. Off by default because reports are meant to be shared and absolute paths usually contain a user name. |

## Report contents

The layout is defined by `schemas/inspection-report.schema.json` (report schema version 1.4, which adds `source.conventions`, `other_images`, what each action animates and the bounds of objects other than meshes).

| Key | Contents |
|---|---|
| `source` | File name, format, SHA-256, the [axes and unit of the file itself](#axes-and-unit-of-the-source), and optionally the absolute path |
| `blender` | Blender version that produced the report |
| `scene` | Unit system and scale, coordinate frame, and object, mesh, armature and material counts |
| `objects` | One entry per scene object; see below |
| `images` | Image textures used by the materials: name, file name, pixel size, whether packed, color space |
| `other_images` | Images Blender has that no material of an object holds in its own node tree, in the same form, with the `materials` that have them in a node group or that no object uses. An empty list means that nothing has the image |
| `actions` | Animation actions: name, frame range and [what they animate](#what-an-action-animates) |
| `warnings` | Missing UVs, materials or armature binding, images that failed to load |

Each object has its name, type, parent, transform, world-space bounds, materials, modifiers, constraints and assigned action. The transform is given as local location and scale, `rotation_mode`, local rotation as both XYZ Euler angles and a quaternion derived from the transform, and `matrix_world`.

Mesh objects add vertex, edge and polygon counts, UV layers, color attributes, vertex groups, shape keys, armature modifiers, and topology counts. Armature objects add the bone hierarchy, with each bone's deform flag and its rest transform in armature space (`matrix_local`), from which [skeleton fingerprints](SKELETON_FINGERPRINT.md) are computed. Materials list their viewport color, Principled BSDF base color, roughness and metallic defaults, and the image textures wired into them with the input each one feeds.

`material_count` counts materials assigned to scene objects only.

`bounds_world` is null for objects without a shape, such as empties, lights and cameras. For an armature it is the box around the heads of its bones at rest. Bone ends are left out: glTF does not store them, and the importer makes them up.

### Axes and unit of the source

`source.conventions` says what the file states about itself, before the importer converted it. It is recorded and nothing in the pipeline converts by it: Blender's importers have done that already.

| Field | Meaning |
|---|---|
| `status` | `stated`: read from the file. `fixed_by_format`: the format leaves no choice. `not_stated`: the file does not say, or its settings could not be read; `reason` says which |
| `up_axis`, `front_axis` | Such as `+Y` and `+Z`; the front is where a character faces |
| `handedness` | `right` or `left`; null when the three axes are not all given |
| `unit_in_metres` | How long one unit is: 0.01 for centimetres |
| `original` | What an FBX file says it had before the program that wrote it converted it; null where it does not say |

- FBX: read from the global settings of binary and ASCII files, FBX 6 and 7. What is stated need not be true: a program can write "centimetres" over a model made in metres.
- glTF: Y up, Z to the front, metres, by its specification.
- OBJ: names neither.
- `.blend`: Blender's own axes, and the unit scale of the scene; no unit when the scene's unit system is off.

### What an action animates

`actions[].animates` lists `bones` (with the `channels` that have keys), `shape_keys`, `object_transforms` and `other_properties`. Exporters often write keys for every bone, so each entry has `keys_differ`: false means that all its keys hold one value and the action leaves it where it is. A quaternion that only changes its sign turns nothing and still counts as differing.

### Raw and welded topology

Topology is reported twice:

- `connected_component_count`, `boundary_edge_count` and `non_manifold_edge_count` describe the mesh exactly as imported.
- `welded` holds the same counts after merging vertices that share a position.

They differ when a format duplicates vertices. glTF stores a separate vertex wherever UVs or normals are discontinuous, so a closed cube arrives from a GLB as 6 islands with 24 boundary edges, while its welded counts are 1 island and 0 boundary edges, the same as from FBX or OBJ. Use the welded counts to compare assets across formats.

### Coordinates

All positions and transforms are in Blender's frame: Z up, -Y forward, right-handed, as recorded in `scene.coordinate_frame`. Importers convert the source file into this frame, each in its own way. The OBJ importer, for example, puts a 90° X rotation on every object. Compare `matrix_world` and `bounds_world` across formats, not the local rotation values.

## Convert a report into a character record

The report is a raw inspection result. The stable metadata entry for a source asset is a character record (`schemas/character.schema.json`):

```powershell
python -m modularcharacter.core.inspection.record "data\output\reports\character.json" --output "data\output\characters\character.json" --license "CC0-1.0"
```

The record's `asset_id` is derived from the source SHA-256, so the same file always gets the same ID. Pass `--asset-id` to choose one yourself; this is required for a scene that was never saved to a file. `--license` records the license of the source asset.

The source asset is never saved or overwritten.

## Current limitations

Tracked in [Known Issues](KNOWN_ISSUES.md):

- An image that is in the source file but that Blender's importer does not bring in is not reported (KI-4).
- Automated tests inspect generated assets only. Eight real characters were inspected by hand, all of one rig family (KI-14).
- Blender 4.5.18 and 5.3.0 are tested (KI-7).

By design:

- The inspector does not semantically identify face, hair, body or clothing.
- Connected components are polygon islands, not semantic body-part labels.
- Boundary/non-manifold edge counts are diagnostic hints, not a quality verdict.
- Welding snaps positions to a grid of the tolerance size. It merges duplicated vertices; it does not close gaps, and two vertices closer than the tolerance can stay separate if a grid line falls between them.
- OBJ generally does not contain skeleton, skin-weight, shape-key or animation information.
- Blender importer operators may vary by release; OBJ import has a compatibility fallback.
- A `.blend` file must be opened as Blender's startup file, not supplied with `--input`.

## First validation checklist

1. Run against one representative rigged FBX.
2. Confirm mesh and armature counts against Blender's Outliner, and that no startup-scene objects (`Cube`, `Camera`, `Light`) appear in the report.
3. Check UV, material, texture and vertex-group data for each mesh.
4. Compare raw and welded topology counts, and check that the welded counts match what you expect from the model.
5. Review warnings and the JSON report.
6. Keep the source file unchanged and retain its SHA-256 with the report.
