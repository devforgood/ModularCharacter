# Export

`export` writes an assembled, validated character as files for Unreal Engine and for review, with a manifest that says what they contain.

```powershell
python -m modularcharacter export data\output\assemblies\assembly-<id>\assembly-plan.json --name Hero
```

Exit codes: `0` exported, `1` the export failed, `2` bad input (no such plan, plan not validated, assembled file missing or changed, invalid name, Blender not found).

**Import into Unreal Engine has not been tested.** The files are written with the settings below and read back in Blender; nothing here has been opened in Unreal. The Unreal notes at the end are the intended workflow, not a verified one.

## Output

Written to `export/` beside the plan:

```text
assemblies/assembly-<id>/
  assembly-plan.json
  assembly-<id>.blend          the assembled file
  export/
    SK_Hero.fbx                every part on the skeleton
    SK_Hero_Body01.fbx         one part on the whole skeleton
    SK_Hero_Clothing01.fbx
    Hero_review.glb            every part, for viewing
    textures/                  images the materials use, if any
      T_hero_diffuse.png
    export.json                export manifest (schemas/export-manifest.schema.json)
```

Running `export` again replaces the directory. Assembling the plan again deletes it. Both delete `customized/`, the previews made from an earlier export.

## Names

- `--name` is the character name: letters, digits and underscores, starting with a letter, at most 48 characters. Without it the name is `Character_<last 8 characters of the assembly ID>`.
- Skeletal meshes are `SK_<Name>_<Category><NN>`, numbered per category in [assembly order](ASSEMBLY.md#what-it-does), so the names depend only on the plan. The file and the mesh object inside it have the same name.
- The armature object is named `Armature` in every file.
- Material names are not changed.

## FBX settings

| Setting | Value |
|---|---|
| Objects | the armature and meshes only |
| Animation | none |
| Leaf bones | not added |
| Bones | deform bones only (`export.deform_bones_only`) |
| Smoothing | face (`export.mesh_smooth_type`) |
| Axes, scale, units | Blender's FBX exporter defaults |

Every bone influence of a vertex is written; FBX has no limit of four.

Textures are written as files, not embedded. Every image a material of an exported mesh uses is written to `textures/` once, with the bytes the assembled file held (no re-encoding), under the name `T_<image name>` with characters other than letters, digits and `_` replaced. An image that exists only in memory is saved as PNG. Each FBX refers to the files by a path relative to itself, so `export/` must be moved as a whole.

Shape keys are written as they are, with their current values, into the FBX files and the review GLB. A test compares their shapes with the source asset; the export itself does not check them.

## Checks

Files are written to a staging directory. Each FBX is imported again into an empty scene, and the export is kept only when every file:

- holds exactly one armature named `Armature` and exactly the expected meshes;
- has weight on every vertex and no fewer vertices than were exported;
- can read every texture it names, from `textures/`;
- has the plan's target skeleton: the same structure exactly and a bind pose within the [file round-trip tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file).

If any check fails, or Blender fails, nothing is kept and an earlier export is not left in place. That includes a texture that is neither in the assembled file nor on disk.

FBX carries a texture only where Blender's exporter recognizes the connection: base colour and normal map in the samples tried, not a specular or glossiness map that reaches the shader through other nodes. Such a texture is still written to `textures/`, and the manifest's `warnings` name the file, the material and the shader input for every FBX that does not connect it. The export is kept.

## Validation requirement

Only a plan with status `validated` is exported ([Validation](VALIDATION.md)). A plan whose validation needs review, failed or was never run is refused.

`--allow-unvalidated` (or `export.require_validated: false`) exports such a plan anyway. The command prints `NOT VALIDATED`, the manifest records `validated: false` with the validation result and a warning, and the plan records the same. Use it to look at a result in a viewer or an engine while its review is open, not to ship it.

## Customization parameters

If an asset whose parts are in the character has a deformation profile ([Customization Parameters](PARAMETERS.md)), the manifest's `customization` lists what the exported files support: each catalog parameter as supported or unsupported, and for a supported one the exported mesh name, part file, morph target name and direction of every binding. Shape keys no rule mapped are listed under their own names. A bone-driven parameter is listed with its bones and offsets, if it was made for the skeleton the character is assembled on.

- Profiles are looked for in the workspaces under `output_root` and in any given with `--workspace`. Run `parameters` before `export`.
- Bindings of parts that are not in the character are left out. Assets without a profile are listed in `assets_without_profile`; their parts follow no parameter.
- Every mesh in every FBX, read back, must have the triangles and the open and non-manifold edges (after welding by position) of the mesh in the assembled file, or the export fails and keeps nothing.
- Every bound morph target must be found by name in its part FBX and in the combined FBX when they are read back, or the export fails and keeps nothing. Shapes are not compared here; a [test](DEVELOPMENT.md) does that on generated assets.
- A profile made for other part files than the assembled ones, or profiles using different catalogs, are refused before anything is written (exit `2`).
- When two assets on the same skeleton define the same bone-driven parameter, the bones are listed once; if their offsets differ the export is refused.
- A profile that needs review does not stop the export. `customization.status` is `needs_review` and the manifest carries a warning.
- `customization` is `null` when no asset has a profile.

This is data for the engine side. Nothing applies the parameters, and whether Unreal imports the morph targets under these names is untested.

## Manifest

`export.json` (schema 1.2; 1.0 manifests have no `customization`, 1.0 and 1.1 no `textures`) records the assembly ID and name, whether the plan was validated and with what result, the compatibility policy version and whether the experimental pose override was used, the skeleton profile ID with both fingerprints, the hash of the assembled file it was made from, the FBX settings, and for each part its part ID, source asset ID, category, pose profile ID, mesh name, file, SHA-256, vertex and polygon counts and material names, and for each texture its file, SHA-256, size and the materials and shader inputs that use it.

## Unreal Engine (untested)

A procedure for checking all of this by hand, with a generated sample and the numbers to compare, is in [Unreal Import Verification](UNREAL_VERIFICATION.md). It has not been run.

Intended use with a shared skeleton and Leader Pose:

1. Import one part FBX, normally the body, as a Skeletal Mesh and let it create the Skeleton asset.
2. Import the other part FBX files choosing that Skeleton.
3. On the character, make the body the leader and set the other skeletal mesh components to follow it with Leader Pose.

`SK_<Name>.fbx` is there for cases where one combined skeletal mesh is wanted instead.

What is not known until this is tried in Unreal 5.9:

- whether size and orientation come out right with Blender's default FBX axis and scale settings, and whether the root needs correcting;
- whether the `Armature` name keeps an extra root bone from appearing, which is the reason for the name;
- whether each part FBX is accepted against the Skeleton created from another;
- how materials with equal names in different part files are merged.

## Limits

- Not tested in Unreal Engine.
- No animation, no LODs, no collision or physics assets, no material conversion.
- Parameters reach only the parts whose own shape keys were mapped. Clothing does not follow a body parameter unless it has a mapped key of its own.
- Materials are not converted. Only the texture links FBX carries are in the files; the rest are listed in the manifest to be connected by hand. Texture files keep their format and size.
- A character whose parts have vertices weighted to more than four bones may have influences reduced by the engine on import, depending on its settings.
- Tested on generated fixtures and Blender 4.5.18 only.
