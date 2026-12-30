# Export

`export` writes an assembled, validated character as files for Unreal Engine and for review, with a manifest that says what they contain.

```powershell
python -m modularcharacter export data\output\assemblies\assembly-<id>\assembly-plan.json --name Hero
```

Exit codes: `0` exported, `1` the export failed, `2` bad input (no such plan, plan not validated, assembled file missing or changed, invalid name, Blender not found).

**The files import into Unreal Engine 5.9 at the right size and orientation, with some changes to names and weights** ([Unreal Import Verification](UNREAL_VERIFICATION.md#results)).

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
| List of bind poses | left out; the bind matrices beside the weights stay. Blender has no option for it, so the export makes the exporter leave it out, and is refused if the file holds one all the same. Unreal Engine throws the bind pose of some rigs away because of that list ([record](UNREAL_VERIFICATION.md#the-list-of-bind-poses)). `fbx_settings.bind_pose_list` is `false` since manifest schema 1.12 |
| Bones | deform bones only (`export.deform_bones_only`) |
| Smoothing | face (`export.mesh_smooth_type`) |
| Axes | forward `-Z`, up `Y`, with Blender's space transform and without baking it into the data |
| Scale, units | scale 1, unit scale applied, `FBX_SCALE_NONE` |
| Bone axes, armature node | primary `Y`, secondary `X`, node type `NULL` |
| Meshes | modifiers applied, no tangent space, not triangulated, no loose edges, vertex colours as sRGB |
| Textures | relative paths to the files beside the FBX, nothing embedded |

The options below are the Blender 4.5.18 values passed to the exporter. Values marked **project choice** are intentional overrides; the others match the 4.5.18 defaults read from the exporter RNA properties, and those of 5.3.0. Unreal makes the same of a file written with them named and left out ([tried](UNREAL_VERIFICATION.md#named-fbx-options-and-the-exporters-defaults)).

| Group | FBX option | Value |
|---|---|---|
| Selection | `use_selection` | `true` (**project choice**) |
| Selection | `use_visible` | `false` |
| Selection | `use_active_collection` | `false` |
| Selection | `object_types` | `[ARMATURE, MESH]` (**project choice**) |
| Selection | `batch_mode` | `OFF` |
| Scale | `global_scale` | `1.0` |
| Scale | `apply_unit_scale` | `true` |
| Scale | `apply_scale_options` | `FBX_SCALE_NONE` |
| Axis | `use_space_transform` | `true` |
| Axis | `bake_space_transform` | `false` |
| Axis | `axis_forward` / `axis_up` | `-Z` / `Y` |
| Skeleton | `add_leaf_bones` | `false` (**project choice**) |
| Skeleton | `primary_bone_axis` / `secondary_bone_axis` | `Y` / `X` |
| Skeleton | `armature_nodetype` | `NULL` |
| Mesh | `use_mesh_modifiers` / `use_mesh_modifiers_render` | `true` / `true` |
| Mesh | `use_subsurf` / `use_mesh_edges` | `false` / `false` |
| Mesh | `use_tspace` / `use_triangles` | `false` / `false` |
| Mesh | `colors_type` / `prioritize_active_color` | `SRGB` / `false` |
| Mesh | `use_custom_props` | `false` |
| Animation | `bake_anim` | `false` (**project choice**) |
| Textures | `path_mode` / `embed_textures` | `RELATIVE` (**project choice**) / `false` |
| Metadata | `use_metadata` | `true` |
| Config | `use_armature_deform_only` | value from export configuration |
| Config | `mesh_smooth_type` | value from export configuration |

All these values, including the two configuration values, are serialized under `fbx_settings.options`. The manifest schema validates every option since 1.7 and rejects missing or unknown option names. Older manifest versions remain accepted with their historical, less strict `fbx_settings` shape. If the Blender exporter does not expose any named option, export is refused rather than silently falling back to a different default. The values are the ones the Unreal Engine 5.9 import was checked with; changing one means checking again ([Unreal Verification](UNREAL_VERIFICATION.md)). Blender 5.3 defaults have not been independently compared with this table.

Every bone influence of a vertex is written; FBX has no limit of four.

The export manifest (since schema 1.8) records the weights read back from each exported FBX: `max_bone_influences`, `vertices_over_8_bone_influences`, `small_weight_count` (positive weights below `1/255`), and `bone_influence_counts` (the distribution of positive influence counts per vertex). These are measurements, not repairs: export never truncates, renormalizes or otherwise changes weights. A value above eight is a warning for Unreal's default import limit; a project using another limit must verify that setting separately.

`unreal_import` (since schema 1.14) says whether the character has to be imported with "Use High Precision Skin Weights", with the distance that decides it ([Weights in 8 bits](VALIDATION.md#weights-in-8-bits)). It is taken over from the validation of the plan; `high_precision_skin_weights` is `null` for a plan validated before this was measured, or not at all.

Textures are written as files, not embedded. Every image a material of an exported mesh uses is written to `textures/` once, with the bytes the assembled file held (no re-encoding), under the name `T_<image name>` with characters other than letters, digits and `_` replaced. Images that hold the same bytes are written as one file: parts cut from one mesh by `segment --separate` each bring their own copy of its materials and images, and without this every picture was exported once per part. The manifest lists the other image names under `same_content_images`, and the materials of all of them under `used_by`. The materials themselves stay apart, one per part. An image that exists only in memory is saved as PNG. Each FBX refers to the files by a path relative to itself, so `export/` must be moved as a whole.

Shape keys are written as they are, with their current values, into the FBX files and the review GLB. A test compares their shapes with the source asset; the export itself does not check them.

## Checks

Files are written to a staging directory. Each FBX is imported again into an empty scene, and the export is kept only when every file:

- holds exactly one armature named `Armature` and exactly the expected meshes;
- has weight on every vertex and no fewer vertices than were exported;
- has every [anchored](ASSEMBLY.md#anchors-for-rigid-parts) part bound to its one bone and within 0.0001 scene units of its place;
- can read every texture it names, from `textures/`;
- has the plan's target skeleton: the same structure exactly and a bind pose within the [file round-trip tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file).

If any check fails, or Blender fails, nothing is kept and an earlier export is not left in place. That includes a texture that is neither in the assembled file nor on disk.

FBX carries a texture only where Blender's exporter recognizes the connection: base colour and normal map in the samples tried, not a specular or glossiness map that reaches the shader through other nodes. Such a texture is still written to `textures/`, and the manifest's `warnings` name the file, the material and the shader input for every FBX that does not connect it. The export is kept. A link that is in the FBX can still be lost in Unreal, which does not read metallic, specular or emission strength maps from it ([Textures](UNREAL_VERIFICATION.md#textures)); the manifest does not say so.

What FBX does not carry is in the manifest's `materials` (since schema 1.13): for each material the texture, its channel and whether it is inverted for every linked input of the Principled BSDF, the strength of a normal map, and the value of the inputs without a link (base colour, metallic, roughness, specular, alpha, emission). Only a link a picture makes alone is described: straight, through Separate Color, Invert or a tangent-space Normal Map node, on the first UV map. With a mix, a curve, a mapping or another UV map in between, `file` is null: it is there, and it has to be made by hand. A material whose surface is not one Principled BSDF has `shader` null and nothing more. `unreal/Scripts/connect_materials.py` makes Unreal materials from it ([Materials from the manifest](UNREAL_VERIFICATION.md#materials-from-the-manifest)).

## Validation requirement

A plan with status `validated` is exported ([Validation](VALIDATION.md)). So is one whose validation needs review when a person approved every check that does ([approvals](VALIDATION.md#approving-a-check-that-needs-review)): the manifest then says `validated: false`, lists those approvals with what each accepted (`validation_approvals`, manifest schema 1.6) and warns that the checks alone did not validate the plan. The command prints `Validated with approvals` and names each of them; with one of the kind `development` it adds that this is not a production export. A plan whose validation failed or was never run, or needs a review nobody approved, is refused.

`--allow-unvalidated` (or `export.require_validated: false`) exports such a plan anyway. The command prints `NOT VALIDATED`, the manifest records `validated: false` with the validation result and a warning, and the plan records the same. Use it to look at a result in a viewer or an engine while its review is open, not to ship it.

## Customization parameters

If an asset whose parts are in the character has a deformation profile ([Customization Parameters](PARAMETERS.md)), the manifest's `customization` lists what the exported files support: each catalog parameter as supported or unsupported, and for a supported one the exported mesh name, part file, morph target name and direction of every binding. Shape keys no rule mapped are listed under their own names. A bone-driven parameter is listed with its bones and offsets, if it was made for the skeleton the character is assembled on.

- Profiles are looked for in the workspaces under `output_root` and in any given with `--workspace`. Run `parameters` before `export`.
- Bindings of parts that are not in the character are left out. Assets without a profile are listed in `assets_without_profile`; their parts follow no parameter.
- Every mesh in every FBX, read back, must be the mesh in the assembled file: the same vertex by vertex and triangle by triangle, or, where the order changed, with the same triangles and open and non-manifold edges after welding by position. Otherwise the export fails and keeps nothing.
- Every bound morph target must be found by name in its part FBX and in the combined FBX when they are read back, or the export fails and keeps nothing. Shapes are not compared here; a [test](DEVELOPMENT.md) does that on generated assets.
- A profile made for other part files than the assembled ones, or profiles using different catalogs, are refused before anything is written (exit `2`).
- When two assets on the same skeleton define the same bone-driven parameter, the bones are listed once; if their offsets differ the export is refused.
- A profile that needs review does not stop the export. `customization.status` is `needs_review` and the manifest carries a warning.
- `customization` is `null` when no asset has a profile.

This is data for the engine side. Nothing applies the parameters, and Unreal imports morph targets and bones under slightly different names when they contain characters such as `:`, `.` or spaces ([KI-21](KNOWN_ISSUES.md)).

## Manifest

`export.json` (schema 1.17; 1.0 manifests have no `customization`, 1.0 and 1.1 no `textures`, 1.0 to 1.2 no `approvals_used`, 1.0 to 1.3 no `kind` in it, 1.0 to 1.4 no `anchor`; since 1.7 the complete, typed `fbx_settings.options` table is required, 1.8 added the bone influence figures, 1.9 approvals of the check `bone_influences`, 1.10 `body_candidate`: the part that got the vertex positions of a [body candidate](ASSEMBLY.md#body-candidate), both meshes' hashes, how many vertices moved and how far, and the region approvals; null without one, 1.11 approvals of the check `engine_import`, 1.12 `fbx_settings.bind_pose_list`, 1.13 `materials`, 1.14 `unreal_import`, 1.15 `conversions` and per part `skinning`, which says whose skin weights the mesh has: [Converting a Garment](CONVERSION.md), 1.16 approvals of the check `garment_slots`, 1.17 `approved_pairs`: crossings of parts of different assets that needed no review because a person had [approved and kept](VALIDATION.md#keeping-an-approved-crossing) them, with whose approval each was) records the assembly ID and name, whether the plan was validated and with what result, the compatibility policy version and whether the experimental pose override was used, the approvals of reviewed poses or segmentations the plan rested on (`approvals_used`: approval ID, subject, reviewer, time and kind; an export resting on a `development` approval carries a warning that it is not a production export; empty when the checks alone accepted every part; `export` prints each), the skeleton profile ID with both fingerprints, the hash of the assembled file it was made from, the FBX settings, and for each part its part ID, source asset ID, category, pose profile ID, the bone and place of an anchored part (`anchor`, null for a skinned one), mesh name, file, SHA-256, vertex and polygon counts and material names, and for each texture its file, SHA-256, size and the materials and shader inputs that use it.

## Unreal Engine

`tools/verify_unreal.py` imports an export into Unreal and compares it with the assembled file ([Unreal Import Verification](UNREAL_VERIFICATION.md)).

Use with a shared skeleton and Leader Pose:

1. Import one part FBX, normally the body, as a Skeletal Mesh and let it create the Skeleton asset.
2. Import the other part FBX files choosing that Skeleton.
3. On the character, make the body the leader and set the other skeletal mesh components to follow it with Leader Pose.

`SK_<Name>.fbx` is there for cases where one combined skeletal mesh is wanted instead.

Tried in Unreal 5.9: size and orientation need no correction, no extra root bone appears, and part files are accepted on the Skeleton created from another. Turn on "Use High Precision Skin Weights" when `unreal_import.high_precision_skin_weights` of the manifest is `true`. A character with several root bones loses all but the first, and a mirrored mesh comes in inside out ([tried](UNREAL_VERIFICATION.md#several-root-bones-and-mirrored-meshes)); `validate` stops both. How materials with equal names in different part files are merged has not been looked at.

## Limits

- What was tried in Unreal Engine, animation clips and the look of one character among it, was done by hand ([record](UNREAL_VERIFICATION.md)); a running game was not.
- No animation, no LODs, no collision or physics assets, no material conversion.
- Parameters reach only the parts whose own shape keys were mapped. Clothing does not follow a body parameter unless it has a mapped key of its own.
- Materials are not converted. Only the texture links FBX carries are in the files; the rest are described in the manifest, from which a script makes them in Unreal ([Materials from the manifest](UNREAL_VERIFICATION.md#materials-from-the-manifest)). Texture files keep their format and size.
- A character whose parts have vertices weighted to more than four bones may have influences reduced by the engine on import, depending on its settings. For more than 8 bones, Unreal Engine's default, the manifest's `warnings` name the part and the number of vertices, and they say when 8-bit weights do not do ([What an engine will change](VALIDATION.md#what-an-engine-will-change)); a plan that was not validated has no such warning, because nothing was measured.
- Tested on generated fixtures with Blender 4.5.18 and 5.3.0.
