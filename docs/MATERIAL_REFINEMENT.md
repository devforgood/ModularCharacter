# Material Refinement (Phases 1 and 2)

From [issue #11](https://github.com/devforgood/ModularCharacter/issues/11). Phase 1: a material inventory and profile-driven changes to the numbers of a Principled BSDF, written to a derived copy. Phase 2: optionally, the base colour texture of a refined material repainted by a ComfyUI server on this machine, inside a mask of the material's own texels ([Full mode](#full-mode)). It starts with the `worn_leather` profile.

**Full mode has only been run against a stand-in server that returns a flat colour.** No real ComfyUI and no image model has been used with it; whether the example workflow runs, and what the textures look like, is unverified.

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
| `ai/NN_*.png` | `refine --mode full` | per refined material: the base colour sent, its mask, what came back, the composite |
| `material-manifest.json` | both | what was run and with what result (`schemas/material-manifest.schema.json`, 1.2) |

Exit codes: `0` done, `1` the run failed, nothing was refined, or full mode was not done in full, `2` bad input (no such file, unsupported format, unknown or invalid profile, full mode without a usable workflow or with a server on another machine, Blender not found).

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

## Full mode

```powershell
python -m modularcharacter material refine "D:\Assets\character.fbx" --mode full `
    --material Jacket_MAT --workflow my_inpaint_workflow.json --seed 7
```

ComfyUI is not part of this package and is not started by it. Start it yourself; the default address is `http://127.0.0.1:8188` (`--comfyui-url`). A server on another machine is refused unless `--allow-remote-comfyui` is given, because the asset's textures are sent to it.

**The workflow is yours.** `--workflow` names a workflow exported from ComfyUI with "Save (API Format)". It is sent as it is, except that an input whose value is exactly one of these strings is replaced:

| Placeholder | Replaced by | Required |
| --- | --- | --- |
| `{{image}}` | the uploaded base colour texture, for a `LoadImage` node | yes |
| `{{mask}}` | the uploaded mask, white where the model may paint, for a `LoadImageMask` node reading the red channel | yes |
| `{{prompt}}`, `{{negative_prompt}}` | `--prompt` / `--negative-prompt`, else the profile's `ai` entry | no |
| `{{seed}}` | `--seed` (default 0) | no |

The workflow must save exactly one image. `config/comfyui/inpaint_base_color.example.json` shows the shape with ComfyUI's built-in nodes; put the name of an inpainting checkpoint you have into it. It has not been run on a real server.

What happens:

1. The server is asked for `/system_stats` before any work. If nothing answers, the run fails: status `failed`, `ai_stage: unavailable`, exit code `1`, no refined file. A full refinement without its AI stage is not reported as anything else; use `--mode parameters` for the numbers alone.
2. The numbers are refined as in parameters mode.
3. For each refined material whose Base Color is driven by exactly one readable image, Blender writes that image and a mask. The mask covers the UV triangles of the polygons that use the material, reaches `--mask-expand` texels (default 4) past them and fades over about twice `--mask-feather` texels (default 4). Texels under the UV triangles of another material that uses the same image are always zero in the mask.
4. Each pair is uploaded, the workflow queued, and its image downloaded.
5. Blender composites: `original * (1 - mask) + generated * mask` on the colour channels, alpha kept, the generated image resized to the texture if its size differs. The composite must equal the original wherever the mask is zero, or the run fails. The refined material's image nodes are pointed at the composite, packed into `refined.blend`; the source material keeps the original image.
6. The preservation check runs again over the refined file.

Only Base Color is repainted. Roughness, normal and height textures are not generated.

| `ai_stage` | Meaning | Status |
| --- | --- | --- |
| `completed` | every refined material was repainted | `completed` |
| `partial` | some were; the others are listed with the reason as warnings and under `materials[].ai.skipped` | `needs_review`, refined file kept |
| `not_applicable` | none could be (no single base colour image, no UVs) | `needs_review`, refined file kept with the numbers |
| `unavailable` | no server answered | `failed`, nothing kept |
| `failed` | the server refused the workflow, the job failed or saved no single image, or compositing failed | `failed`, nothing kept |

The manifest's `ai` entry records the server address and what it says about itself, the workflow file's name and SHA-256, the model files the workflow names, the prompts, the seed and the mask settings; each material's `ai` entry records the files, the job id, the share of texels changed and the largest difference outside the mask. **Checksums and licenses of the models are not recorded**: the server's API does not give them. They are yours to check ([AI model policy](AI_MODELS.md)).

## What is checked

- The source file has the same SHA-256 after the run as before.
- Geometry (vertex positions, polygons, object placement), UV layers, material slots and polygon assignments, vertex groups with their weights and armature modifiers, and armature bones are hashed three times: in the source as read, after refinement, and in `refined.blend` opened again. Slots compare equal when a refined material stands where its source material stood. Any difference makes the status `failed`, the refined file is deleted and the exit code is `1`.
- The manifest records the SHA-256 of every file the run kept.

## Scope and limitations

- Full mode is tested with a stand-in server only (`tests/fake_comfyui.py`): the calls, the mask, the composite and the failure paths. Nothing here shows that a generated texture is good, tiles across UV seams, or keeps the lighting out of the albedo.
- The mask is in UV space. An image model sees a flat texture, not the garment; islands that are neighbours on the mesh are not neighbours in the image.
- A base colour image with more than 8 bits per channel is sent and composited as 8-bit (`reduced_to_8_bit` in the manifest). UDIM tiles and UVs outside the unit square are not handled; such triangles are counted and left out of the mask.
- The texture is sent whole, at its own size. Nothing tiles or downsizes it for a model's working resolution.
- There is no `material validate` command, no baking and no check in Unreal Engine 5.9. An FBX or GLB with the refined materials is not written; `refined.blend` is the result.
- Height connections, UV islands and image file formats are not in the inventory.
- The material stage has its own output directory and manifest. It is not a stage of the job workspace that `extract` writes, and `export` does not read it.
- Custom split normals, shape keys and vertex colours are not part of the preservation check.
- Tried on generated assets and on two rigged FBX characters; Blender 4.5 LTS.
