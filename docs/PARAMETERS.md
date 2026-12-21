# Customization Parameters

`parameters` maps the shape keys an extracted asset already has to a shared catalog of customization parameters and writes the asset's deformation profile. It is the first implemented part of [Numeric Customization](CUSTOMIZATION.md).

```powershell
python -m modularcharacter parameters data\output\asset-<id> --config config\pipeline.yaml
```

It reads the part records of a job workspace, so `extract` must have run. It does not need Blender and changes no mesh. Exit codes: `0` profile written, `2` bad input (not a workspace, no completed extraction, a part file missing or changed, an unreadable catalog, a rule naming a parameter the catalog does not have).

**What this is not.** Nothing is generated, transferred or applied: no morph target is created, no bone-driven parameter exists, and no preset or bake record exists. `export` copies the profile's bindings into the export manifest by exported mesh name ([Export](EXPORT.md#customization-parameters)); nothing on the Unreal side reads them yet. The mapping is by rules a person writes; shape key names are never guessed at.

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

- `parameters` lists **every** catalog parameter as `supported` or `unsupported`. A supported one has `bindings`: part, shape key, direction, the rule that mapped it, and what the key does (vertices moved, longest offset, value in the source). Its `range` is the part of the catalog range the asset can reach: `[0, 1]` with only a positive key, `[-1, 1]` with both. An unsupported parameter has no bindings and is never forced.
- `asset_parameters` lists shape keys no rule matched, under their own names, range `[0, 1]`.
- `ignored` lists keys that move no vertex of a part (`no_effect`). After a split by material a region keeps every key of its mesh, including ones that only move other regions.
- The first shape key of a mesh is taken to be its basis and is not listed.
- `parts` records each part's file hash; `deformation_profile_id` (`deform-<16 hex>`) follows the asset, catalog, rules and shape keys, so the same inputs give the same ID.

Extracting the asset again deletes the profile, because it describes parts that no longer exist.

### Status

| Status | Meaning |
|---|---|
| `passed` | the mapping is unambiguous |
| `needs_review` | a parameter has more than one shape key for the same part and direction; all are listed and a person must choose |
| `not_applicable` | the asset has no shape keys |

`passed` says nothing about how the shapes look, whether clothing follows the body, or whether a key really means what its rule says.

Warnings, which do not change the status: a rule that matched nothing, and a key that is not at `0` in the source (the asset as authored then already shows part of it, so `0` on the parameter is not the neutral shape).

## Part records

Since part schema 1.1, a part record lists what each shape key does in `attributes.shape_key_details`: `name`, `value`, `moved_vertices`, `max_offset` (world units), measured on the mesh before it is written. Part records from before 1.1 have names only; their keys are mapped with unknown effect and never ignored.

## Limits

- Existing shape keys only. Assets without them get `not_applicable`.
- Tested on small generated assets.
- Converted T-pose assets: run it on the derived asset's workspace, where the parts are.
- Combination, corrective and driver-controlled keys are treated like any other key.
- A parameter that should drive several keys on one part at different rates cannot be expressed.
