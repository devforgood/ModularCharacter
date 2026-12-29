# Baseline Extraction

Baseline extraction turns a source asset into separate part files using only structure the asset already has: its mesh objects and its material assignments. It does not recognise what a mesh is, and it does not cut a mesh that has a single material. Those need the AI-assisted segmentation planned for Phase 3.

## Requirements

- A checkout of this repository with the package installed: `python -m pip install -e ".[dev]"`.
- Blender 4.5 LTS (the tested version). The pipeline finds it through `blender.executable` in the configuration, then the `BLENDER_BIN` environment variable, then `PATH`.

## Run

From the repository root in PowerShell:

```powershell
python -m modularcharacter extract "D:\Assets\character.fbx"
```

Supported inputs: `.fbx`, `.obj`, `.glb`, `.gltf`, `.blend`. The source file is read in place and never modified.

| Option | Meaning |
|---|---|
| `--mode objects` | Every mesh object becomes one part. This is the default. |
| `--mode materials` | A mesh object that uses several materials becomes one part per material. Objects with one material stay whole. |
| `--config FILE` | YAML configuration; see below. |
| `--output-root DIR` | Where job workspaces are created. Default `data/output`, which git ignores. |
| `--blender FILE` | Blender executable to use. |

`python -m modularcharacter inspect FILE` runs only the inspection stage into the same workspace.

Exit codes: `0` success, `1` the run failed (Blender error, lost geometry, missing part file, source file changed), `2` bad input, configuration, or Blender not found.

## Job workspace

Each source file gets one directory, named after an asset ID derived from the file's SHA-256. The same file always maps to the same workspace, whatever it is called and wherever it lies.

```text
data/output/asset-<16 hex digits>/
  manifest.json      what was run, with which settings, and a SHA-256 of every file here
  inspection.json    inspection report (schemas/inspection-report.schema.json)
  pose-profile.json  pose profile of the asset (schemas/pose-profile.schema.json)
  skeletons/         one skeleton profile per distinct armature (schemas/skeleton-profile.schema.json)
  character.json     character record, listing the parts (schemas/character.schema.json)
  intersection-baseline.json   where the parts cut into each other (schemas/intersection-baseline.schema.json)
  deformation-profile.json   only after `parameters` (schemas/deformation-profile.schema.json)
  parts/
    part-<asset>-<8 hex digits>.blend  the part
    part-<asset>-<8 hex digits>.json   its part record (schemas/part.schema.json)
```

Part IDs are derived from the asset ID, the extraction method, and the object and material names, so extracting the same file the same way gives the same IDs. Names are hashed into the ID rather than embedded, which keeps IDs short and safe as file names for any object name.

Running `extract` again replaces the parts of the previous run in that workspace. Only files the previous run recorded in the manifest are deleted.

## What a part keeps

- Geometry in its source position and pose: parts are not moved, rescaled or re-posed. A rigged T-pose asset is the exception: it is converted first and its parts are cut from the converted copy (see [Pose](#pose)). Bounds and `matrix_world` in the record are in Blender's frame (Z up, -Y forward).
- UV layers, material assignment, vertex groups and shape keys. The record lists what each shape key does (`attributes.shape_key_details`: vertices moved, longest offset, value in the source).
- The armature that deforms it, written into the same part file, so skin weights stay usable.
- The names of its materials and the textures wired into them. The textures are inside the part file in every format: packed into a `.blend`, stored in a GLB, embedded in an FBX (also a texture the source held in itself, which is written out for that), so a part can be read after the source and its texture files are gone. Checked on generated assets; in FBX only textures the exporter connects to the material are carried, as before.

What a part does not keep:

- Animation. Actions belong to the source asset and are not written into part files.

## Part file format

`extraction.export_format` is `blend` (the default), `fbx` or `glb`.

A `.blend` part stores the mesh as Blender holds it: the same vertices, the same polygons. FBX also keeps polygons. GLB stores triangles only and splits vertices at seams, and Blender's glTF importer removes triangles that use the same three vertices as another one. A real character had faces lying on part of another face, which as triangles are the same triangle twice, and its GLB part came back two triangles short, with four more open edges ([Real character results](REAL_CHARACTER_RESULTS.md)).

So every part file is read again before the run is accepted. The part must hold as many triangles as the extracted mesh makes, and the triangles must have as many open and non-manifold edges after welding vertices by position. These three numbers do not depend on how a format stores the mesh. If one differs the run fails and names the part and the numbers; with `glb` the message says to use `blend`.

The three numbers are written to the part record as `geometry.triangulated` (part schema 1.2). `assemble` holds the assembled file to them, and `export` holds every FBX to the assembled meshes, so a part that changes at a later stage stops that stage too.

## Part records

Each part record states where the part came from (`source_asset_id`, `source_file_sha256`, `source_objects`, `extraction`), where its file is and its hash (`file`), where it sits (`transform`), and what it contains (`geometry`, `attributes`, `rig`).

### Categories

Baseline extraction does not guess. Every part gets the category `unknown` and `segmentation.review_required: true`, unless a rule in the configuration names it:

```yaml
extraction:
  category_rules:
    - match: "*hair*"          # case-insensitive glob
      category: hair
    - match: "*boot*"
      category: clothing
      subcategory: footwear
      applies_to: material     # object, material or any (default)
```

The first matching rule wins, and the record's `category_source` says which rule assigned the category. Object and material names are often meaningless, so treat rules as a manual labelling aid for assets you know, not as recognition.

The canonical categories are `head`, `hair`, `body`, `clothing`, `accessory` and `unknown`. Refinements such as face, armor, footwear or gloves go into the free-form `subcategory`, which a rule can set. Assembly tells by it which garments take the same place on the body ([slots](ASSEMBLY.md#garment-slots)). A part can be nested under another with `parent_part_id`; baseline extraction leaves it empty.

### Topology diagnostics

`geometry` reports islands both as extracted (`connected_component_count_raw`) and after merging vertices that share a position (`connected_component_count_welded`); see [Asset Inspector](ASSET_INSPECTOR.md#raw-and-welded-topology). `boundary_edge_count` and `non_manifold_edge_count` are the welded counts, so vertices a format duplicated at UV seams do not read as holes; the as-extracted counts are kept as `boundary_edge_count_raw` and `non_manifold_edge_count_raw`. `is_manifold` is true when the welded part has no boundary and no non-manifold edges.

Splitting by material cuts the mesh open along the border between materials. `cut_boundary_edge_count` is the number of edges that became open this way, so that damage done by the extraction can be told apart from holes the source already had. The cut is not repaired.

Warnings are written for cut edges, open edges from the source, non-manifold edges, islands smaller than `tiny_island_polygons`, missing UVs, missing materials, and vertices without bone weights.

### Rig and assembly eligibility

`rig.status` is `skinned` when an armature deforms the part and at least one vertex is weighted to one of its bones, `rigid_attached` when the object is parented to a bone, `unrigged` otherwise, and `invalid` when an armature modifier exists but no vertex is weighted. `rig.weight_status` is `valid` when every vertex has a non-zero bone weight, `partial` when some do, `missing` when none do. This measures that weights exist, not that they deform well.

Every armature in the asset gets a skeleton profile with a structural and a bind-pose fingerprint ([Skeleton Fingerprint](SKELETON_FINGERPRINT.md)). A skinned part records the profile ID and both fingerprints of its armature under `rig`. Parts from different assets that show the same `rig.skeleton_profile_id` are on the same skeleton.

The project's assembly policy accepts only parts whose fingerprints match a target skeleton exactly. That comparison needs a target, so it is made later by `modularcharacter plan` ([Compatibility Gate](COMPATIBILITY.md)) and recorded in an assembly plan. Part records themselves always say `compatibility.class: unknown` and `accepted_for_same_skeleton_mvp: false`. Extraction never marks a part as eligible.

The manifest records the asset-level rig class under `stages.extraction.rig_status` (`rigged`, `unrigged`, `partial`, `invalid` or `unknown`), derived from the parts as described in [Pose Normalization](POSE_NORMALIZATION.md#2-input-classes).

### Nothing is dropped silently

The manifest records the polygon count of the source meshes and of the parts. If they differ the run fails. Mesh objects that could not be extracted, such as those outside the active view layer or without polygons, are listed under `stages.extraction.skipped` with the reason.

### A failed run publishes nothing

Blender writes into a staging directory. The parts are moved into `parts/` only after every check has passed:

- Blender finished without an error
- the parts hold exactly as many polygons as the source meshes
- every part file, read again, holds the triangles of the mesh that was extracted ([Part file format](#part-file-format))
- every part file exists and is not empty
- no two parts were given the same ID
- the source file still has the hash it had when the run started

If any check fails, the staging directory is deleted, the parts of earlier runs are removed, `character.json` lists no parts, and the manifest records `stages.extraction.status: failed` with the reason under `error` and an empty `files` list. The command prints the reason and exits with `1`. Run it again once the cause is fixed.

A stage's `status` is `completed`, `failed` or `not_run`.

### Pose

Before cutting parts, `extract` classifies the asset's pose and writes `pose-profile.json` ([Pose Classification](POSE_CLASSIFICATION.md)). Each part records that profile's ID (`pose_profile_id`), its status (`pose_status`) and the pose label. The source file is not changed.

A rigged T-pose asset is converted first ([Pose Conversion](POSE_CONVERSION.md)). Its parts are then cut from the derived asset and written to that asset's workspace; the command prints both asset IDs, and the source asset's workspace holds the pose profile and the derived file but no parts. Set `pose.convert: false` to extract the source as it is.

## Configuration

Copy `config/pipeline.example.yaml` and pass it with `--config`. Every setting is optional and the example lists the defaults. Unknown settings and invalid values are rejected with the name of the offending setting before Blender starts.

The manifest stores the settings each run used. Machine-specific paths (the Blender executable, an absolute output root) are left out unless `inspection.include_absolute_paths` is set.

## Limitations

- A mesh that joins several things under one material, such as a body and its clothes in a single skin, is extracted as one part.
- Splitting by material is not semantic segmentation. It follows material assignments and knows nothing about faces, hair or clothing; two materials on one garment become two parts.
- Cut edges from a material split are reported, not closed or capped.
- GLB parts keep every bone influence of a vertex, not only the four strongest. A consumer limited to four will drop the rest itself.
- A material split keeps faces. Loose vertices and edges that belong to no face are dropped, and the polygon count check does not see them.
- The read-back check of each run compares triangles and edges, not positions, weights, UVs or normals. Those are compared in tests: `tests/test_blender_mesh_preservation.py` measures them at every stage on generated assets and, when a folder is given, on real ones.
- Re-importing the parts is tested for polygon counts, UV layers, material assignment, bounds, open edges, skin groups and shape keys. Shape-key shapes are compared with the source for object parts and for material regions (`tests/test_blender_shape_keys.py`): each region keeps every key of its mesh, including keys that move none of its vertices. Custom split normals are not compared with the source.
- Parts that share an armature each carry their own copy of it.
- `.blend` part files hold the part in a scene named `Part`, so the file can be opened as it is. Images are packed into the file; an image Blender cannot pack is reported in the run's output and stays a path.
- Verified only on a generated test asset and Blender 4.5.18.

See [Known Issues](KNOWN_ISSUES.md): KI-19 for extraction, KI-14 and KI-7 for validation coverage, KI-20 for skeleton fingerprints, KI-16 for the compatibility gate, KI-18 for pose normalization.

## Textures that the asset names wrongly

An FBX file can name its textures by an absolute path. That path may be gone or, worse, may hold another character's textures by now: generators that write every run into the same folder do this, and the result looks shredded. Put a file `<asset name>.textures.json` beside the asset:

```json
{
 "images": {"Image_0.png": "textures/BaseColor.png", "Image_1.png": "textures/Normal.png"},
 "occlusion_roughness_metallic": "textures/OcclusionRoughnessMetallic.png"
}
```

`images` goes from the file name the asset asks for to a file beside it. `occlusion_roughness_metallic` is optional: one image with these three in red, green and blue, as glTF stores them, which FBX does not carry; it is connected to roughness and metallic. Every command that reads the asset uses the list, and the inspection report says so in its warnings. An entry that names no image of the asset, or a file that is missing, stops the run.

The asset itself is not changed, and neither is its ID, which comes from its own bytes. Run `extract` again after changing the list.

To find the right textures again, compare UVs: a texture belongs to a mesh when the file it came from has the same UV coordinates.
