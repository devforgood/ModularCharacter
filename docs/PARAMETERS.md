# Customization Parameters

`parameters` maps the shape keys an extracted asset already has to a shared catalog of customization parameters and writes the asset's deformation profile. It is the first implemented part of [Numeric Customization](CUSTOMIZATION.md).

```powershell
python -m modularcharacter parameters data\output\asset-<id> --config config\pipeline.yaml
```

It reads the part records of a job workspace, so `extract` must have run. It changes no mesh. Blender is needed only with `--bone-parameters`. Exit codes: `0` profile written, `2` bad input (not a workspace, no completed extraction, a part file missing or changed, an unreadable catalog, a rule naming a parameter the catalog does not have).

**What this is not.** No morph target is created or transferred, and no bake exists. Parameters are applied only in Blender, by [`customize`](#presets-and-preview), to make a preview; no engine has run them. `export` copies the profile's bindings into the export manifest by exported mesh name ([Export](EXPORT.md#customization-parameters)); nothing on the Unreal side reads them yet. The mapping is by rules a person writes; shape key names are never guessed at.

## The catalog

The catalog fixes what a parameter means. It requires no mesh structure, shape key or bone.

- Built in: `src/modularcharacter/core/customization/parameter-catalog.json`, catalog `modularcharacter-humanoid` version 1.0, for humanoid characters. Schema: `schemas/parameter-catalog.schema.json`.
- Face: `face_width`, `jaw_width`, `jaw_length`, `cheekbone_height`, `nose_height`, `nose_width`, `eye_spacing`, `eye_size`. Body: `height`, `shoulder_width`, `hip_width`, `muscle`, `body_fat`.
- Every value is **normalized**: `0` is the asset as authored, `1` and `-1` are the full extent the asset supports in each direction. The catalog says what each direction means (`positive: wider`). It does not define centimetres; two assets at `0.5` are not the same size.
- The list is a starting set and has not been tried on real characters.
- `customization.catalog` points at another catalog file, for example for a different body structure. A profile records the catalog's ID, version and a fingerprint of its IDs, groups, ranges and defaults; rewording a label does not change the fingerprint.

## Rules

```yaml
customization:
  shape_key_rules:
    - {match: "jaw_long*",  parameter: jaw_length, direction: positive}
    - {match: "jaw_short*", parameter: jaw_length, direction: negative}
    - {match: "shoulders_wide", parameter: shoulder_width}
```

`match` is a case-insensitive glob on the shape key name; the first matching rule wins; `direction` defaults to `positive`. A rule applies to every part of the asset, so a key with the same name on the body and on a shirt binds both to the parameter.

## The profile

`deformation-profile.json` in the workspace (`schemas/deformation-profile.schema.json`), also recorded in the manifest as stage `deformation`.

- `parameters` lists **every** catalog parameter as `supported` or `unsupported`. A supported one has `bindings`. A `morph_target` binding gives part, shape key, direction, the rule that mapped it, and what the key does (vertices moved, longest offset, value in the source); a `bone_translation` binding is described [below](#bone-driven-body-parameters-experimental). Its `range` is the part of the catalog range the asset can reach: `[0, 1]` with only a positive key, `[-1, 1]` with both. An unsupported parameter has no bindings and is never forced.
- `asset_parameters` lists shape keys no rule matched, under their own names, range `[0, 1]`.
- `ignored` lists keys that move no vertex of a part (`no_effect`). After a split by material a region keeps every key of its mesh, including ones that only move other regions.
- The first shape key of a mesh is taken to be its basis and is not listed.
- `parts` records each part's file hash; `deformation_profile_id` (`deform-<16 hex>`) follows the asset, catalog, rules and shape keys, so the same inputs give the same ID.

Extracting the asset again deletes the profile, because it describes parts that no longer exist.

### Status

| Status | Meaning |
|---|---|
| `passed` | the mapping is unambiguous |
| `needs_review` | a parameter has more than one shape key for the same part and direction (all are listed and a person must choose), or generated parameters have not been accepted |
| `not_applicable` | the asset has no shape keys and no generated parameters |

`passed` says nothing about how the shapes look, whether clothing follows the body, or whether a key really means what its rule says.

Warnings, which do not change the status: a rule that matched nothing, and a key that is not at `0` in the source (the asset as authored then already shows part of it, so `0` on the parameter is not the neutral shape).

## Bone-driven body parameters (experimental)

```powershell
python -m modularcharacter parameters data\output\asset-<id> --bone-parameters
```

With `--bone-parameters` (or `customization.bone_parameters.enabled`), two body parameters are generated from a humanoid rig, without shape keys:

| Parameter | Moves |
|---|---|
| `shoulder_width` | the bones that start at the left and right shoulder, apart or together |
| `hip_width` | the bones that start at the left and right hip |

**Definition.** A binding of kind `bone_translation` names a bone and an `offset`. At parameter value `v`, the head of the bone is `v × offset` away from its rest position, in the skeleton's rest frame (`coordinate_system`, Blender's Z up). The bone's children follow; its parent stays where it is. The rest pose and the skeleton fingerprints do not change, and every part skinned to the skeleton follows through its weights, with no data per part.

**How the bones are found.** By position: the pose profile's shoulder and hip landmarks are matched to the deform bones that start there. Bone names are not used. The asset must be a rigged humanoid whose limbs the pose classifier found, with one skeleton; otherwise nothing is generated and the profile says so.

**How far.** At value 1 each joint moves by a fraction of its distance from the centre line: `customization.bone_parameters.shoulder_width` and `hip_width`, 0.15 by default. `0` leaves a parameter out. These amounts are not calibrated.

**Measured in Blender.** Each parameter is applied at 1 and at -1 to every skinned part file. A parameter is rejected, listed under `rejected` and not bound, when a joint does not land where the definition says, a mesh gets non-finite positions, or an edge changes length by more than `max_edge_stretch` (2.0 by default). A kept parameter records the measurements in `generated_check`, including which parts it moved.

**Review.** A profile with generated parameters is `needs_review` until a person has looked at the result and set `customization.bone_parameters.accept_generated: true`. The measurements cannot tell whether a character looks right.

Limits of this version:

- A translation moves the joint but does not scale anything. Mesh weighted to the parent (the chest, the pelvis) stays, so the area between stretches or compresses; that is what the edge check measures.
- Unreal 5.9 can apply this definition to a mesh in its rest pose and gets Blender's shape ([results](UNREAL_VERIFICATION.md#results)); on top of an animation it is **untested**. The axes differ from Blender's and must be converted by whatever reads the manifest.
- `height`, `muscle`, `body_fat` and limb lengths are not generated.
- Intersections between parts at the changed shape are not checked.
- Tested on generated rigs only.

## Presets and preview

```powershell
python -m modularcharacter customize data\output\assemblies\assembly-<id>\assembly-plan.json --set shoulder_width=0.5 --set Blink=1
python -m modularcharacter customize <plan> --preset my-preset.json --set height=0.2
```

`customize` applies parameter values to an exported character in Blender and writes, under `customized/<preset id>/` beside the plan:

```text
preset.json    the values (schemas/customization-preset.schema.json)
preview.glb    the changed shape as plain meshes
result.json    what was set, measured and found (schemas/customization-result.schema.json)
```

The plan must have been exported with customization parameters (`parameters`, then `export`). The exported files are not changed. Exit codes: `0` the preview passed its checks, `1` it needs review (files are kept) or failed (nothing is kept), `2` bad input.

**Values.** `--set NAME=NUMBER` names a catalog parameter or one of the character's own parameters. `--preset` reads the values of a preset file, such as a `preset.json` written earlier; `--set` then overrides single values. A parameter that is not named is at its default, 0.

- A value for a parameter the character does not support is left out and reported as `ignored` (`unsupported`, or `unknown` for a name that is neither kind). It is never forced, so one preset can be given to different characters.
- A value outside the character's range is clamped and reported.
- The preset ID follows the assembly, the catalog and the applied values; the same values give the same ID and replace the earlier preview.

**How values are applied.** For a morph target, a `positive` binding gets weight `max(v, 0)` and a `negative` one `max(-v, 0)`. Every morph target that any parameter drives is set, to 0 when its parameter is at rest, so a key that was not at 0 in the source goes to 0 too. For a bone, its head moves by `v × offset`. The character is in its rest pose.

**Checks**, against the character as exported:

| Check | Needs review when |
|---|---|
| `edge_stretch` | an edge changes length by more than `customization.preview_max_edge_stretch` (2.0) |
| `intersections` | two parts intersect in more face pairs than before the preset |
| `source` | the character's parameters need review, or it was exported from a plan that is not validated |
| `finite` | fails when a vertex position is not a number; nothing is kept |

**The preview is for looking at.** It has no skeleton and no morph targets and is not an engine asset. A skinned bake as a derived copy is not implemented.

Exporting or assembling the plan again deletes `customized/`. A `result.json` also records the hash of the export manifest it was made from.

Limits: rest pose only, no animation; the checks are uncalibrated and say nothing about looks; tested on generated assets.

## Part records

Since part schema 1.1, a part record lists what each shape key does in `attributes.shape_key_details`: `name`, `value`, `moved_vertices`, `max_offset` (world units), measured on the mesh before it is written. Part records from before 1.1 have names only; their keys are mapped with unknown effect and never ignored.

## Limits

- No morph target is generated. Assets without shape keys get `not_applicable` unless bone-driven parameters are generated.
- Tested on small generated assets.
- Converted T-pose assets: run it on the derived asset's workspace, where the parts are.
- Combination, corrective and driver-controlled keys are treated like any other key.
- A parameter that should drive several keys on one part at different rates cannot be expressed.
