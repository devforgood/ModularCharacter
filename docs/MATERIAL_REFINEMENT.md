# Material Refinement (Phase 1)

Phase 1 of [issue #11](https://github.com/devforgood/ModularCharacter/issues/11): a material inventory and profile-driven changes to the numbers of a Principled BSDF, written to a derived copy. It starts with the `worn_leather` profile. No texture is generated or changed.

## Commands

```powershell
python -m modularcharacter material inspect "D:\Assets\character.fbx"
python -m modularcharacter material refine "D:\Assets\character.fbx" --profile worn_leather
python -m modularcharacter material refine "D:\Assets\character.fbx" --material Jacket_MAT --material Belt_MAT
```

Blender is found from `--blender`, then `BLENDER_BIN`, then `PATH`. Results are written to `<output-root>/asset-<first 16 hex digits of the source hash>/materials/`; `--output-root` defaults to `data/output/materials`.

| File | Written by | Holds |
| --- | --- | --- |
| `inventory.json` | `inspect` | every material of the asset |
| `refined.blend` | `refine` | the asset with the refined materials in place |
| `refined.json` | `refine` | the inventory, what was changed and the preservation check |
| `material-manifest.json` | both | what was run and with what result (`schemas/material-manifest.schema.json`, 1.1) |

Exit codes: `0` done, `1` the run failed or nothing was refined, `2` bad input (no such file, unsupported format, unknown or invalid profile, `--mode full`, Blender not found).

## Inventory

For each material: the mesh objects and slots that use it and how many polygons each assigns to it, whether those meshes have a UV map, its image textures (size, colour space, packed or not, which inputs they reach), the numbers of its Principled BSDF, and for Base Color, Roughness, Metallic and Normal what drives the input (`connections`: linked or a number, the images and node types behind it). `problems` lists what stands in the way of refining or baking: no Principled BSDF, an image node without an image, an image that cannot be read, textures without a UV map.

## Which materials are refined

A profile is for one material type. A material's type comes from its name only: `Leather_Belt` is leather, `IronArmor` and `Material.001` are unknown. That is the fallback the issue ranks second; nothing looks at the texture or the mesh.

- By default the first material of the profile's type is refined.
- `--all-materials` refines every material of the profile's type. It never applies the profile to another type or to an unknown material.
- `--material NAME` refines exactly the named materials and ignores what their names suggest. The manifest records `classification_method: user` for them. Real characters rarely name a material after what it is made of, so this is the usual way. A name the asset does not have fails the run and lists the names it has.

If no material qualifies, nothing is written but the report and the manifest, the status is `needs_review` and the exit code is `1`.

## What a profile changes

`config/material-profiles/<id>.json` (`schemas/material-profile.schema.json`). `worn_leather` sets:

| Profile value | Where it is set |
| --- | --- |
| `roughness` 0.68, `metallic` 0.0, `ior` 1.45, `coat_weight` 0.0 | the input of that name on the Principled BSDF |
| `normal_strength` 0.25 | Strength of every Normal Map node behind the shader's Normal input |
| `bump_strength` 0.12 | Strength of every Bump node behind the shader's Normal input |

These are starting points for art direction, not physical constants. A profile may give a `ranges` entry for a value; a profile whose own value lies outside it is refused.

An input that a texture or node drives is not changed, because its number has no effect: it is listed under `skipped` with the reason and as a warning, not as a change. The same holds when the material has no Normal Map or Bump node. A material in which nothing can be set is left alone and listed under `unchanged`.

The source material is never edited. The refined material is a copy named `<material>_refined_<profile>`, put into the slots the source material had; the source material stays in `refined.blend`, unused, for comparison. Textures are packed into `refined.blend`.

## What is checked

- The source file has the same SHA-256 after the run as before.
- Geometry (vertex positions, polygons, object placement), UV layers, material slots and polygon assignments, vertex groups with their weights and armature modifiers, and armature bones are hashed three times: in the source as read, after refinement, and in `refined.blend` opened again. Slots compare equal when a refined material stands where its source material stood. Any difference makes the status `failed`, the refined file is deleted and the exit code is `1`.
- The manifest records the SHA-256 of every file the run kept.

## Scope and limitations

- `--mode full` fails with a message: the ComfyUI adapter of Phase 2 does not exist. `ai_stage` is always `not_requested`.
- There is no `material validate` command, no UV mask, no texture inpainting, no baking and no check in Unreal Engine 5.9. An FBX or GLB with the refined materials is not written; `refined.blend` is the result.
- Height connections, UV islands and image file formats are not in the inventory.
- The material stage has its own output directory and manifest. It is not a stage of the job workspace that `extract` writes, and `export` does not read it.
- Custom split normals, shape keys and vertex colours are not part of the preservation check.
- Tried on generated assets and on two rigged FBX characters; Blender 4.5 LTS.
