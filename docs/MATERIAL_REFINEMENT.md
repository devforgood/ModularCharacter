# Material Refinement (Phases 1 to 4)

From [issue #11](https://github.com/devforgood/ModularCharacter/issues/11). Phase 1: a material inventory and profile-driven changes to the numbers of a Principled BSDF, written to a derived copy. Phase 2: optionally, the base colour texture of a refined material repainted by a ComfyUI server on this machine, inside a mask of the material's own texels ([Full mode](#full-mode)). Phase 3: the refined material baked to textures ([Baking](#baking)) and a command that checks a finished refinement ([Validation](#validation)); its Unreal Engine 5.9 check is not done. Phase 4: profiles for leather, fabric, metal, wood and skin, several in one run; its optional segmentation adapter is not done.

**Full mode has been run once against a real local ComfyUI with a real image model** (2026-12-22, [below](#a-run-against-a-real-comfyui)). It ran end to end and kept everything outside the mask, and it damaged small details of the texture. A repaint is therefore always sent to review: nothing judges what an image model painted.

## Commands

```powershell
python -m modularcharacter material inspect "D:\Assets\character.fbx"
python -m modularcharacter material refine "D:\Assets\character.fbx" --profile worn_leather
python -m modularcharacter material refine "D:\Assets\character.fbx" --material Jacket_MAT --material Belt_MAT
python -m modularcharacter material refine "D:\Assets\character.fbx" --material Jacket_MAT --bake
python -m modularcharacter material refine "D:\Assets\character.fbx" --material Jacket_MAT=worn_leather --material Buckle_MAT=worn_metal
python -m modularcharacter material refine "D:\Assets\character.fbx" --profile worn_leather --profile woven_fabric --all-materials
python -m modularcharacter material validate "D:\Assets\character.fbx"
```

Blender is found from `--blender`, then `BLENDER_BIN`, then `PATH`. Results are written to `<output-root>/asset-<first 16 hex digits of the source hash>/materials/`; `--output-root` defaults to `data/output/materials`.

| File | Written by | Holds |
| --- | --- | --- |
| `inventory.json` | `inspect` | every material of the asset |
| `refined.blend` | `refine` | the asset with the refined materials in place |
| `refined.json` | `refine` | the inventory, what was changed and the preservation check |
| `ai/NN_*.png` | `refine --mode full` | per refined material: the base colour sent, its mask, what came back, the composite; the manifest's `materials[].ai` holds what the repaint did to it ([measures](#what-a-repaint-did)) |
| `textures/T_<material>_<channel>.png` | `refine --bake` | base colour, roughness and normal of each refined material |
| `material-manifest.json` | `inspect`, `refine` | what was run and with what result (`schemas/material-manifest.schema.json`, 1.5) |
| `validation.json` | `validate` | every check and what it found (`schemas/material-validation.schema.json`) |

Exit codes: `0` done, `1` the run failed, nothing was refined, or full mode was not done in full, `2` bad input (no such file, unsupported format, unknown or invalid profile, full mode without a usable workflow or with a server on another machine, Blender not found).

## Inventory

For each material: the mesh objects and slots that use it and how many polygons each assigns to it, whether those meshes have a UV map, its image textures (size, colour space, packed or not, which inputs they reach), the numbers of its Principled BSDF, and for Base Color, Roughness, Metallic and Normal what drives the input (`connections`: linked or a number, the images and node types behind it). `problems` lists what stands in the way of refining or baking: no Principled BSDF, an image node without an image, an image that cannot be read, textures without a UV map.

## Which materials are refined

A profile is for one material type. A material's type comes from its name only: `Leather_Belt` is leather, `Steel_Buckle` metal, `IronArmor` and `Material.001` unknown. That is the fallback the issue ranks second; nothing looks at the texture or the mesh, and there is no segmentation adapter. A word that only often means a type is recorded with low confidence and never acted on: `Body_MAT` is `skin` at 0.5 (`material_name_weak`), below the 0.7 a material needs to be refined without being named.

- `--profile ID` may be given several times, one profile per material type; the default is `worn_leather` alone. For each profile the first material of its type is refined.
- `--all-materials` refines every material of each profile's type. It never applies a profile to another type or to an unknown material.
- `--material NAME=PROFILE` refines exactly the named materials with the profile given for each and ignores what their names suggest; `--material NAME` uses the one `--profile`. The manifest records `classification_method: user` for them. Real characters rarely name a material after what it is made of, so this is the usual way. A name the asset does not have fails the run and lists the names it has.

A run replaces the result of the run before it, so everything a character needs goes into one command. With several profiles the manifest's `profile_id` is null and `profiles` lists them; each material entry names its own.

If no material qualifies, nothing is written but the report and the manifest, the status is `needs_review` and the exit code is `1`.

## What a profile changes

`config/material-profiles/<id>.json` (`schemas/material-profile.schema.json`, 1.3):

| Profile | Type | Metallic | Roughness | IOR | Other | Normal / bump strength |
| --- | --- | --- | --- | --- | --- | --- |
| `worn_leather` | leather | 0 | 0.68 | 1.45 | coat 0 | 0.25 / 0.12 |
| `woven_fabric` | fabric | 0 | 0.85 | 1.5 | coat 0, sheen 0.3 | 0.4 / 0.15 |
| `worn_metal` | metal | 1 | 0.4 | not set | coat 0 | 0.5 / 0.2 |
| `aged_wood` | wood | 0 | 0.7 | 1.5 | coat 0 | 0.5 / 0.2 |
| `natural_skin` | skin | 0 | 0.5 | 1.4 | coat 0, subsurface 0.1 | 0.5 / 0.1 |

`roughness`, `metallic`, `ior`, `coat_weight`, `sheen_weight` and `subsurface_weight` are set on the input of that name on the Principled BSDF; `normal_strength` and `bump_strength` on the Strength of every Normal Map and Bump node behind the shader's Normal input.

**Only `worn_leather`'s numbers come from the issue. The other four are my starting values and nobody has judged them on a character.** They are starting points for art direction, not physical constants. `worn_metal` sets Metallic to 1, which makes the base colour the reflection colour: a texture painted with shading in it will look dark. Copy a profile under a new id to change it. A profile may give a `ranges` entry for a value; a profile whose own value lies outside it is refused.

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

`--protect-detail <level>` takes the 32-texel tiles whose fine detail is `level` or more out of the mask before the texture is sent, so that step 5 cannot change them: an emblem or lettering stays as it was. Fine detail is the mean distance of a texel's brightness from that of its surroundings, on a 0-255 scale, the same figure `tile_detail` reports. The option is off by default and no level is calibrated; the mask ends hard at a protected tile. `materials[].ai.protected_detail` records the level and how many texels were taken out.

### What a repaint did

Recorded per repainted material in `materials[].ai`, for the person who reviews. **None of these accepts or rejects a repaint**: it needs review whatever they say, and every limit in them is uncalibrated. Positions are texels from the image's top-left corner.

| Record | Holds |
| --- | --- |
| `tile_changes` | how much the colour of each 32-texel tile changed, for tiles the mask covers at least half of; the five most changed |
| `tile_detail` | fine detail of every tile the mask touches, also in part, before and after. A tile that had at least 2.0 and kept less than half of it is a candidate for lost detail (`loss_candidates`, the five worst with before, after and how much of the tile the mask covers) |
| `new_lines` | texels on straight lines one or two texels wide, at least 16 long and 8 apart in brightness from both sides, that the composite has inside the mask where the original had none within two texels. Lines along rows, columns and both diagonals |
| `repeated_motifs` | tiles where the repaint made texels separated by 2–16 texels in horizontal, vertical or diagonal directions much more alike than in the source, and much more alike than texels less than that apart: an area painted flat, smooth or with faint noise repeats nothing and is left to `tile_detail`. A candidate is listed for review; thresholds are uncalibrated and do not judge the repaint |
| `seams` | for every mesh edge of the material that lies in two places of the UV map, how unlike the colours just inside the island on each side are, before and after (median, 95th percentile, largest), and the seams whose sides moved apart by more than 8 (`edges_grown`, the five worst with both positions) |
| `uv_overlap` | written before the repaint: texels more than one UV triangle of the material lies over, of those any lies over. Islands laid over each other, as mirrored halves often are, are repainted as one and shown as several |

| `ai_stage` | Meaning | Status |
| --- | --- | --- |
| `completed` | every refined material was repainted | `completed` |
| `partial` | some were; the others are listed with the reason as warnings and under `materials[].ai.skipped` | `needs_review`, refined file kept |
| `not_applicable` | none could be (no single base colour image, no UVs) | `needs_review`, refined file kept with the numbers |
| `unavailable` | no server answered | `failed`, nothing kept |
| `failed` | the server refused the workflow, the job failed or saved no single image, or compositing failed | `failed`, nothing kept |

The manifest's `ai` entry records the server address and what it says about itself, the workflow file's name and SHA-256, the model files the workflow names, the prompts, the seed and the mask settings; each material's `ai` entry records the files, the job id, the share of texels changed and the largest difference outside the mask. **Checksums and licenses of the models are not recorded**: the server's API does not give them. They are yours to check ([AI model policy](AI_MODELS.md)).

## A run against a real ComfyUI

Run on 2026-12-22: ComfyUI 0.49.0 on this machine (PyTorch 2.7.0+cu126, GTX 1060 6 GB), Blender 5.3.0, Stable Diffusion XL base 1.0 (`sd_xl_base_1.0.safetensors`, SHA-256 `31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b`, CreativeML Open RAIL++-M license according to its model page; not distributed here). Workflow `config/comfyui/refine_base_color.sdxl_base.json`: SDXL base is not an inpainting model, so instead of blanking the mask (`VAEEncodeForInpaint`, the other example) it encodes the texture and lets the sampler change only the masked latent (`SetLatentNoiseMask`), at denoise 0.45, 24 steps, `dpmpp_2m` / `karras`, CFG 6. Prompts are the profile's.

Asset: the costume material of one real character (BlackMaria, the joined reference case of [Segmentation](SEGMENTATION.md)), base colour 1024×1024, profile `worn_leather`, seed 7. The mask covered 94.9 % of the texture; 5,152 triangles have UVs outside the unit square and were left out of it. 2 min 17 s for the whole refinement, most of it the model.

| Check | Result |
|---|---|
| Preservation (geometry, UVs, slots, weights, armature, three times) | passed |
| Outside the mask | unchanged (largest difference 0) |
| `material validate` | every check passed |
| Change inside the mask, per 32-texel tile (0–255) | median 5.5, 95th percentile 12.9, largest 24.3 |
| Looked at | leather grain and creases added over the whole costume; **a small gold coin vanished, the gold diamond emblem became a brown stain, the white panel got stains** |

The largest-change tiles listed in the manifest found the vanished coin and an eyelet of the lacing; the emblem's tile is not among them, because the mask covers less than half of it and such tiles are not measured. The measures are recorded to point a reviewer at places; no limit is set on them.

Because of this, **a refinement whose AI stage painted anything is `review_required: true`**, with a message saying so, even when every check passed. The repaint changes the texture as a whole, so details a model does not recognise (emblems, coins, lettering) are at risk; a mask that leaves them out, or a lower denoise, are the levers, and neither was tried.

## Baking

The record of the normal map holds `sideways`: how many of its texels hold a normal more than 45° off the surface's own, of all texels, margin included. It is recorded at every bake and not judged; a few such texels belong to steep detail, streaks of them along island borders are the fault described under [Scope and limitations](#scope-and-limitations).

`refine --bake` bakes each refined material with Cycles on the CPU, after refinement and after the AI stage if there was one, into four 8-bit PNG files of one size:

| File | Holds | Colour space |
| --- | --- | --- |
| `T_<material>_BaseColor.png` | the colour the surface shows, without lighting | sRGB |
| `T_<material>_Roughness.png` | roughness | Non-Color |
| `T_<material>_Normal.png` | tangent-space normal, with the profile's strengths applied | Non-Color |
| `T_<material>_Metallic.png` | metallic, baked by showing the value as emission | Non-Color |

- The size is `--bake-size`, else the size of the largest image the material already uses, else 1024.
- The mesh's active UV map is the layout. A mesh that uses the material and has no UV map means the material is not baked: `baked.skipped` gives the reason and the status becomes `needs_review`.
- Metallic is set to 0 while the base colour is baked and put back, because a metallic surface has no diffuse colour and would bake black. Characters in a file name other than letters, digits and `_` become `_`.
- Baking leaves nothing in `refined.blend`: the file is not saved again, and the baked textures are not connected to the material. They are files for an engine or another tool.
- On one real character (2048 x 2048, 20,000 triangles) refinement with baking took 12 seconds, and the baked base colour differs from the source texture by 0.0003 on average inside the material's texels.

## Validation

`material validate <source>` checks the last refinement of that source file. It reads the manifest, opens the source and `refined.blend` in Blender, and writes `validation.json`.

| Check | Passes when |
| --- | --- |
| `source_unchanged` | the source file has the hash the manifest recorded |
| `files_unchanged` | every file the manifest lists exists and has its recorded hash |
| `geometry`, `uvs`, `material_assignments`, `skin_weights`, `armatures` | the refined file, read now, matches the source, read now |
| `refined_materials` | each refined material is there, is in a slot, and holds the values the manifest says it was given |
| `source_materials_kept` | each source material is still in the refined file with the numbers the source has |
| `textures_readable` | every image a refined material uses can be read |
| `ai_composites` | the composite equals the original outside the mask, and the image packed in the refined file is that composite |
| `baked_textures` | each baked file opens, has the recorded size and colour space, and is not black everywhere (a metallic map may be) |

A check that does not apply (no AI stage, nothing baked) is `not_applicable`. Exit codes: `0` every check passed, `1` a check failed, `2` nothing to validate (no manifest, or the last run kept no refined file).

Passing means the files are what the manifest says they are. It does not say a material looks right; `review_required` stays true when the refinement itself asked for review.

## What is checked during a refinement

- The source file has the same SHA-256 after the run as before.
- Geometry (vertex positions, polygons, object placement), UV layers, material slots and polygon assignments, vertex groups with their weights and armature modifiers, and armature bones are hashed three times: in the source as read, after refinement, and in `refined.blend` opened again. Slots compare equal when a refined material stands where its source material stood. Any difference makes the status `failed`, the refined file is deleted and the exit code is `1`.
- The manifest records the SHA-256 of every file the run kept.

## Scope and limitations

- Full mode is tested with a stand-in server (`tests/fake_comfyui.py`: the calls, the mask, the composite and the failure paths) and, when `COMFYUI_URL` and `COMFYUI_WORKFLOW` are set, against a real server (`-m comfyui`: that the server, workflow and model run and the composite stays inside the mask). One real character was refined and looked at. Nothing shows that a generated texture is good in general, tiles across UV seams, or keeps the lighting out of the albedo.
- The mask is in UV space. An image model sees a flat texture, not the garment; islands that are neighbours on the mesh are not neighbours in the image.
- A base colour image with more than 8 bits per channel is sent and composited as 8-bit (`reduced_to_8_bit` in the manifest). UDIM tiles and UVs outside the unit square are not handled; such triangles are counted and left out of the mask.
- The texture is sent whole, at its own size. Nothing tiles or downsizes it for a model's working resolution.
- Nothing was imported into Unreal Engine 5.9. An FBX or GLB with the refined materials is not written; `refined.blend` and the baked textures are the result, and connecting the textures in an engine is manual.
- The baked normal map of the real character has streaks of wrong colour along some UV island borders: 14,891 of 4.2 million texels hold a normal pointing more sideways than outwards, where the source normal map has an ordinary one. The cause is not known. Ruled out: how the margin is filled (extending the island's own texels gives the same 14,891), squashed or sliver UV triangles (259 of them lie there), mirrored UV islands (21). 61% of the texels lie in the margin outside every UV triangle and the rest on island borders, so most are never shown on the mesh, but a border texel can be. The mesh has custom split normals, which were not looked into. Baked textures are 8-bit; height, emission, alpha, sheen and subsurface are not baked, so a fabric's sheen and a skin's subsurface exist in `refined.blend` only.
- The repaint measures look at brightness in whole 32-texel tiles, at lines along rows, columns and diagonals, at motifs that repeat within 16 texels, and at one point on each side of a seam. Lines at other angles, motifs with a longer period and colour shifts without a change in detail are not looked for. They were run on generated textures only; what their figures are on a real repaint, good or bad, is not known.
- `validate` does not compare a baked texture with what the material shows; the tests do that on a generated asset.
- Height connections, UV islands and image file formats are not in the inventory.
- The material stage has its own output directory and manifest. It is not a stage of the job workspace that `extract` writes, and `export` does not read it.
- Custom split normals, shape keys and vertex colours are not part of the preservation check.
- Tried on generated assets and on two rigged FBX characters, with `worn_leather` only on the real ones; Blender 4.5 LTS.
