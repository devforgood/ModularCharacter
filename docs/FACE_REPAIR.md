# Face Texture Repair

From [issue #14](https://github.com/devforgood/ModularCharacter/issues/14). One command does all of it ([issue #18](https://github.com/devforgood/ModularCharacter/issues/18)):

```powershell
python -m modularcharacter face run "D:\Assets\character.fbx" --describe "a young woman with blue eyes" --comfyui-models D:\ComfyUI\models
python -m modularcharacter face validate <face folder> --reviewer "Your Name"     # after looking at review.png
```

[What it does and what its results mean](#all-in-one) is below, after the steps it is made of: finding the parts of a face on the mesh and what is wrong with them ([issue #15](https://github.com/devforgood/ModularCharacter/issues/15)), painting parts without detail anew with a local image model ([issue #16](https://github.com/devforgood/ModularCharacter/issues/16)), and putting that painting into the textures of a copy of the asset ([issue #17](https://github.com/devforgood/ModularCharacter/issues/17)). **A person has to look at every painting.**

## Finding the regions

```powershell
$env:FACE_LANDMARKER_PYTHON = "$PWD\.venv-sam2\Scripts\python.exe"      # any Python with mediapipe, opencv, Pillow
$env:FACE_LANDMARKER_MODEL = "$PWD\models\mediapipe\face_landmarker.task"
python -m modularcharacter face regions "D:\Assets\character.fbx"
python -m modularcharacter face diagnose "D:\Assets\character.fbx"      # the regions, then what is wrong with them
```

MediaPipe is optional, runs in a Python of its own and sends nothing anywhere. The model file is `https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task`.

1. **Head.** 16.5 % of the height below the top of the meshes, in a view 30 % of the height wide. No rig is used.
2. **Views.** Front, both three-quarter views and both sides, drawn by the segmentation renderer with a map from every pixel to the mesh face it shows.
3. **Landmarks.** MediaPipe Face Landmarker looks for one face per view and gives 478 points. The outlines of brows, eyes, irises and lips become masks; the skin is the outline of the face less those.
   If no view finds a face, materials that are see-through over most of their surface are drawn solid and the views are looked at once more (`head.drawn_opaque`): a face made transparent by mistake hides itself. After that the character is looked at from the other side (`head.faces` says which way it faces).
4. **Which mesh.** On a character of several objects the hair often has the most vertices at the head. Rays through the box of the found face are counted by the object they hit first, and that object is labelled (`--object` names one instead). Brows or eyes that are objects of their own are not labelled.
5. **Closer.** The views are drawn and looked at again from where the rays hit, 1.7 times the size of the face's box, so that fewer mesh faces fall between two pixels. If fewer views find the face from there, the first views stand.
6. **Fusion.** A mesh face gets the region that covers at least half of its pixels, over all views that found a face. A view that found none, or does not show the mesh face, does not count against anything. Mesh faces too small to be seen take the region around them, up to three deep (`filled_face_count`).

Written to `<output-root>/asset-<id>/face/`: `face-regions.json` ([schema](../schemas/face-regions.schema.json)), `face-region-labels.json` (a region per mesh face), `views/`, `masks/`, and `closeup/`, one view of the face's colours alone. The source is only read, and its hash is checked at the end.

Regions: `face_skin`, `eyebrow_left/right`, `eye_left/right` (without the iris), `iris_left/right`, `lips`, else `unknown`. Left is the character's. Eyelashes, nostrils and ears, which issue #15 also names, are not found: the model has no outline for them.

| Status | Meaning | Exit code |
|---|---|---|
| `completed` | none of the reasons below; not a proof that the regions are right | 0 |
| `needs_review` | at least one of them | 1 |
| `unavailable` | no Python or model file was named; nothing was drawn or guessed | 1 |
| `failed` | Blender or the model failed, or the source changed | 1 |

| Reason | When |
|---|---|
| `face_not_found`, `face_not_found_in_front`, `face_found_in_one_view` | few views, or not the front, found a face |
| `region_missing` | a region has fewer than 3 mesh faces |
| `regions_out_of_place` | a left part is not left of its right one, or brows, eyes and lips are not above one another. Measured on the mesh as drawn, so it does not depend on the model |
| `views_disagree` | two views name more than 10 % of the labelled faces differently |
| `face_map_mismatch` | render and face map differ on more than 1 % of a picture |

Every number here is uncalibrated. `agreement` is the share of a region's pixels that fell in its masks, not a probability; MediaPipe gives no score per point.

### On real characters

Run on 2026-12-22 and 23 with Blender 5.3.0 and MediaPipe 1.2.2. The regions were painted over the pictures and judged by eye; there are no reference labels, so no accuracy is given. One character alone takes about half a minute; the slowest here, dense meshes with six others running, took five.

- **A face was found on 15 of 20**: on one only after its see-through material was drawn solid (Katya), on two only from behind, because they face +Y (KATYA and Guardian). Not found: three in helmets (Castle Guard 01 and 02, Spartan), g1, whose bearded face under a helmet is in plain sight, and one generated character whose face has no features left. All five are sent to review.
- **Right where labelled** on Black Maria, Nova, Peasant Girl, Vice, KATYA, Guardian, girl2 and Eleanor. Hair over the face leaves gaps on Nova, girl2 and Eleanor.
- **Wrong in part**: Pirate's right eye and brow are labelled on her eye patch, with no reason given for a review; Peasant Man's left brow and eye, which `regions_out_of_place` found; one of three characters made by an image-to-3D model, found in one view only.

## Diagnosis

`face diagnose` writes `face-diagnosis.json` ([schema](../schemas/face-diagnosis.schema.json)) beside the regions. Each finding has a `kind`, the place, the number and its limit. An `artifact` is something to repair; a `blocker` is a reason its texels cannot be repaired by themselves. Exit code 0 only when every part was judged, nothing was found and the regions need no review.

| Finding | Kind | When |
|---|---|---|
| `lacks_fine_detail` | artifact | skin, brows, eyes or lips have less fine detail than authored faces (below) |
| `see_through` | artifact | more than half of the skin's texels are neither solid nor a hole |
| `metallic_skin`, `glossy_skin`, `coated_skin`, `glassy_skin` | artifact | metallic over 0.1, roughness under 0.3, coat over 0.2, transmission over 0.05, as a number or as the mean of the texture on the skin |
| `normal_without_image`, `normal_colour_space`, `base_colour_space` | artifact | a normal map node without an image; a normal map read as colour, a colour texture read as data |
| `texels_shared` | blocker | more than 5 % of a region's texels are used twice, as on a mirrored face |
| `uv_shattered` | blocker | less than half of the skin lies in one piece of the texture |
| `uv_degenerate`, `uv_outside_unit_square`, `no_uv_map` | blocker | surface without texels; tiles or UDIM; no UVs |
| `material_not_read`, `base_colour_not_read` | blocker | no Principled BSDF, or not exactly one base colour image |

`not_judged` lists parts under 300 pixels in the close-up: not measured is not sound. Stretch, mirroring and every UV layer's numbers are recorded and not judged. Only the detail limits are calibrated; the rest are rules of thumb.

### Fine detail

Measured in one picture of the base colour alone, 1024 pixels, the face about 600: no light, no relief, everything solid. In the texture itself it could not be measured, because generated models cut a face into pieces a few texels wide that lie all over the atlas. The measure is how much brightness smoothing by one pixel takes away, 75th percentile over a part, away from the edge of the face.

**Calibration (2026-12-23).** Ten authored characters, whose textures were taken as sound after looking at them; the limit of each part is 5 % under the least of the ten (skin 0.44, brows 0.56, eyes 1.70, lips 0.57). For eight of them the texture image itself was then damaged and the character drawn again. A face counts as found when any part is.

| | Faces found |
|---|---|
| Blurred, 8 pixels of the picture | 8 of 8 |
| Blurred, 4 | 6 of 8 |
| Blurred, 2 (hardly visible) | 5 of 8 |
| Smeared along 40 pixels | 7 of 8 |
| Made by an image-to-3D model (Pirate_t1, Pirate_T, Yi), not used to set the limits | 3 of 3 |
| The ten sound ones | none, by construction |

Leaving each character out while setting the limits, the damaged counts stay the same and **two of the ten sound faces are called faulty** (Vice, whose smooth style has the least detail, and Peasant Girl's eyes). Expect false alarms on smooth, stylised faces. KATYA, an authored face not used for the limits, has no findings; Guardian, whose archive lacks the eyes' texture, is called short of detail in the eyes only.

What did not work, so that it is not tried again:

- **Blurring the picture instead of the texture** gave limits that separated everything, also leave-one-out, and then missed most truly blurred textures: edges the mesh makes (lids, nose) stay sharp, and rounding to 8 bits counts as fine detail once the rest is gone.
- **Ratios of fine to coarse detail** fail for the same reason.
- **Telling smearing from blur** by the direction of the detail: sound faces are as directional (0.6 to 0.9) as smeared ones. Both come out as `lacks_fine_detail`.

### What it found on assets as downloaded

- Skin with metallic 0.5 on Peasant Girl, Peasant Man and Prisoner, 0.74 on Katya, 0.56 on Yi.
- See-through faces on Katya and Black Maria: the importer drives alpha with a texture that means something else.
- A normal map node without an image on Black Maria.
- A mirrored face on Vice: both halves use the same texels.
- Shattered UVs on all three generated characters.
- Skin with metallic 1.0 and UVs in other tiles on Guardian.

## Repair

```powershell
python -m modularcharacter face repair <face folder> --comfyui-models D:\ComfyUI\models `
    --describe "a weathered bearded pirate man" --seed 7
```

`<face folder>` is the one `face diagnose` wrote; if a file it needs has changed since, it is refused. Start ComfyUI first. Only a ComfyUI on this machine is used, and there is no option to allow another.

1. **What.** Parts with the finding `lacks_fine_detail`. Eyes and brows are one job, lips one, skin one; skin first. Metal or see-through skin and normal maps are settings, not pictures: they are listed under `left`, for [material refinement](MATERIAL_REFINEMENT.md). A face with `regions_out_of_place` is refused, because it would be painted in the wrong place.
2. **Where.** Inside a smooth outline around the part in the close-up of `face diagnose`, never on another object. The regions themselves are too ragged on generated meshes to draw an eye in.
3. **How.** `config/comfyui/face_workflows.json` gives each kind of job a workflow file, a version and its settings, and holds the prompts; `--describe` is put before them. The cut-out is given a little grain first (below).
4. **Kept or not.** The painting is laid over the picture through the mask; the file is read back, and a change outside the mask fails the run. Then the fine detail inside the outline has to lie between that of damaged faces and half more than that of the most detailed authored one. If not, the next seed is tried, up to `--attempts` (2). A job without an accepted painting is left as it was.
5. **Same face?** The landmark model compares the picture before and after. More than 3 % of the face's width on average gives `face_moved`.

Written to `<face folder>/repair/`: `repaired.png`, every input, mask, painting and composite, and `face-repair.json` ([schema](../schemas/face-repair.schema.json)) with the server's versions, the hashes of workflow and model, all settings, seeds and measurements.

| Status | Meaning |
|---|---|
| `needs_review` | something was painted; the reasons say what to look at. There is no better status: nothing judges whether a painted eye is a good one |
| `nothing_to_repair` | no part asked for lacks detail; the only case with exit code 0 |
| `unavailable` | no ComfyUI answered; nothing was painted |
| `failed` | a model that is not approved (`ai_stage: blocked`), a node or file the server lacks, a job that failed or ran out of time (it is cancelled), or no painting that passed |

### Models have to be approved

`config/comfyui/models.json` ([schema](../schemas/model-registry.schema.json)) lists each model file with its hash, source, revision and license. A file that is not listed, is `disallowed`, or whose hash is another one is refused. A `pending` one runs only with `--allow-unapproved-model`, and the result says so. **Stable Diffusion XL base 1.0 is `approved`**, by the project owner on 2026-12-23; its license allows commercial use with restrictions on what is made. Approving a model is the owner's decision: read the license and set `status`, `approved_by` and `approved_on`. A run keeps the status its model had when it painted; paint again after an approval.

### What made it work

Tried on Pirate_T, a face an image-to-3D model left without eyes, before the settings were fixed:

| Tried | Result |
|---|---|
| Painting inside the regions as they lie on the mesh | smudges: no room for an eye |
| Inside an outline around eye and brow, denoise 0.65 | an eye in the right place, but as blurred as the face around it |
| Each eye again, enlarged, denoise 0.35 and 0.5 | no sharper |
| Denoise 0.85 | sharp, another person's eyes |
| ControlNet Union, repaint | gave the picture back almost unchanged |
| **Grain of 0.04 in the masked input** | sharp eyes that fit the face |
| Grain of 0.15 | a woven pattern; its detail measures 15, authored eyes 0.7 to 4.2 |

The model continues the blur it sees. Grain gives it something to turn into lashes and pores. Skin gets 0.015: with 0.04 the grain stayed.

### Results

Run on 2026-12-23 with ComfyUI 0.49.0 and SDXL base on a GTX 1060 6 GB, 74 to 220 s a painting, judged by eye. The third face is Pirate with her texture blurred on purpose, so the original is known.

| Face | Eyes and brows | Lips | Skin | Landmarks moved |
|---|---|---|---|---|
| Pirate_T (generated, no eyes) | good; the hair beside the brow became skin | **bad**: a wrinkled pattern where the mouth should be, and it passed | — | 0.043, `face_moved` |
| Pirate_t1 (generated, no eyes) | good, sharper than the face around them | fair, a hint of teeth | — | 0.024 |
| Pirate, blurred | close to the original; the brow lighter and redder | close to the original | fine grain back, no features changed | 0.023 |

- **The words matter.** Described as "a young woman with brown skin", Pirate's blue eyes came out brown and rounder (`face_moved`); described with blue eyes, blue. `iris_colour_changed` was added after that. `--part eyes --denoise 0.5` keeps more of what is there.
- **An eye was painted on her eye patch**, where the regions wrongly put one. An eye whose outline has a hue more than 0.2 from the skin's is now left out (`covered`), and the skin job leaves out pixels of such a hue. The patch is at 0.23, the next of eighteen faces at 0.18: one example, a narrow margin.
- **Detail is no judge of beauty.** Of seven mouths painted with these settings or near them two were grotesque, one with teeth outside its lips, and passed. Try other seeds and look.

## Onto the asset

```powershell
python -m modularcharacter face apply <face folder> --source "D:\Assets\character.fbx" --reviewer "Your Name" --texture-scale 2
```

Takes the painting `face repair` left and the asset that was diagnosed, which is compared by hash and only read. Written to `<face folder>/applied/`: `repaired.blend`, a copy of the asset with the changed textures packed; each of them as a PNG; `views/`, the copy from the front and both three-quarter sides, lit and as colours alone; and `face-apply.json` ([schema](../schemas/face-apply.schema.json)).

1. **Carried by the mesh.** Every texel of the face's triangles is placed in the world and looked up in the close-up. What is added to it is the *difference* the painting made there, so a texel where nothing was painted keeps its number, and so do small differences between a texture and a render of it. Texels coarser than the painting take a mean over what they cover. This does not care how the face is unwrapped: a face in thousands of pieces gets its eyes as well as one in a single piece.
2. **Only what the picture showed.** A texel behind something else, or on a surface seen edge on, is left alone. Four texels past the edge of an island are changed along, where no surface uses them, so that no seam shows.
3. **Refused**: when more than 1 % of the texels also show somewhere else (a mirrored face), when a node moves the texture, for UDIM textures and for ones with more than 8 bits a channel. Parts drawn together to a point, as assets hide spare heads, show nothing and do not count.
4. **Checked in another Blender.** The copy is opened again. Geometry, transforms, every attribute with UVs, colours and custom normals, weights, shape keys, modifiers, material slots and bones are compared by hash, the untouched texels bit by bit. Any difference fails the run and nothing is left behind.
5. **Looked at again.** The copy is drawn as the diagnosis drew the asset and compared with the painting. Less than 80 % of it showing, less than 40 % of its fine detail, or a change beside it is a reason for a review.

`completed`, and exit code 0, needs `--reviewer`: the name of who looked at the painting. It is recorded with the painting's hash; nobody checks it.

### The texture's size decides how much detail survives

`pixels_per_texel` says how many pixels of the painting one texel has to hold along a side. `--texture-scale 2` or `4` enlarges the texture first, up to 8192; without it the size stays.

| Face | Texture | Pixels per texel | Painting shown | Fine detail: before, painted, on the asset |
|---|---|---|---|---|
| Pirate, blurred on purpose | 2048 | 2.6 | 95 % | 0.43, 1.91, 0.55 |
| | 4096 (scale 2) | 1.3 | 94 % | 0.43, 1.91, 0.82, as the undamaged skin has |
| Pirate_T (generated) | 4096 | 3.6 | 94 % | 0.51, 3.93, 0.95 |
| | 8192 (scale 2) | 1.8 | 96 % | 0.51, 3.93, 1.59 |
| Pirate_t1 (generated) | 8192 (scale 2) | 1.5 | 95 % | 0.62, 3.41, 1.32: `detail_lost_in_texture` |

Run on 2026-12-23, half a minute to a minute and a half each; all checks of the copies passed. By eye the eyes sit where they were painted, also from both sides, without seams between the pieces of the generated textures. Thin dark lines remain in creases beside the eyes of the generated heads, where the picture did not reach. "Shown" only counts what texels of that size can hold; the last column tells the rest.

**Diagnosed again from the start**, the repaired copies (scale 2) no longer lack detail in what was painted: Pirate has no findings left where she had four, Pirate_T only the lips, which were not painted, and Pirate_t1 none, though its eyes came out too small to judge that time.

## All in one

`face run` runs `face diagnose`, `face repair` and `face apply`, and then checks the copy:

1. **Before and after.** The asset and the copy are drawn under the same light from the front and both three-quarter sides. `review.png` shows both rows; the landmark model says how far the face moved in each view.
2. **Diagnosed anew**, the copy as if it were any other asset: what was painted must no longer lack detail, and nothing new may be wrong.

It decides three things by itself, a bounded number of times, and records each step with its reason in `face-run.json` ([schema](../schemas/face-run.schema.json)):

| Found | Next |
|---|---|
| the irises changed colour | paint again with the next seeds and 0.8 of the denoise for the eyes, up to `--max-retries` (1); the painting that changed them least is kept |
| the detail did not survive in the texture | apply again with the texture enlarged, 2 and then 4 times, as long as it stays within 8192 (`--texture-scale auto`) |
| no fine detail lacking, or `--ai-mode off` | nothing is painted |

| Status | Meaning | Exit code |
|---|---|---|
| `succeeded` | nothing was wrong; or a person accepted a repair that left nothing behind | 0 |
| `partially_succeeded` | a person accepted it, and something is left: a part not painted, metal skin, detail lost | 0 |
| `review_required` | a person has to look, or a model has no approval yet (`blocked_by`) | 1 |
| `skipped` | detail is lacking and nothing was painted, with `--ai-mode off` or `optional` | 1 |
| `failed` | see `hard_fails` | 1 |

**`hard_fails` cannot be accepted by anyone**: the source changed, the diagnosis failed, a model that is not allowed, no ComfyUI, no painting with the detail of a face, texels shared with another place, a copy that differs from the asset in more than the painting or does not open, a change beside the painting, a face no longer found, new faults in the copy.

`face validate` compares every file of the folder with the hashes of the run and judges it again. With `--reviewer` it records who accepted which file, by hash. A folder that was changed since is refused, so what counts is what was looked at. A result painted with a model that is `pending` stays `review_required` whoever accepts it.

**Why nothing is accepted automatically.** Issue #18 asks that only results past the quality gates succeed by themselves. The gates that exist keep out what is measurably broken; none tells a good mouth from an ugly one. Tried on mouths painted on Pirate_T: the landmarks of the one with teeth outside its lips moved *less* (0.029 of the face's width) than those of the good one (0.055). Until a measure is found that agrees with the eye, a person decides.

### Runs on real characters

Run on 2026-12-23 with ComfyUI 0.49.0 and SDXL base (not approved yet at the time, `--allow-unapproved-model`), seed 7, on a GTX 1060 6 GB; pictures judged by eye by whoever wrote this.

| Asset | Status | Time | What happened |
|---|---|---|---|
| Pirate, texture blurred on purpose | `review_required` | 5.8 min | skin, eyes and brow, lips painted at the first seed; the texture was too coarse and was enlarged to 4096; diagnosed anew without a finding |
| Pirate as she is | `succeeded` | 0.5 min | nothing found, nothing painted |
| Pirate_t1 (generated, black smears for eyes) | `review_required` | 9.7 min | eyes and lips painted; texture enlarged to 8192, 4 times refused as too large and the 2 times copy kept; some detail still lost |
| Yi (generated, a helmet over the eyes) | `failed`, `nothing_painted` | 2.4 min | a face was seen in one view, in the wrong place, and the repair refused it |

- **Pirate**: iris, lashes and lips are sharp and close to the original. The brow is red-brown although dark brows were asked for; no check sees that.
- **Pirate_t1**: he has eyes where there were smears, and they hold from both sides. They look drawn beside his soft skin, and a dark wedge is left at the outer corner of one eye.
- **How far faces moved** in the lit views: 0.007 and 0.009 of the face's width for Pirate, 0.018 to 0.036 for Pirate_t1, whose new eyes are why. The third view gave him `face_moved_front_right`: a review reason that eyes painted where there were none will always tend to give.
- **The retries:** enlarging the texture was used and helped in both. Painting again because the irises changed colour did not come up, so it is tested with stand-ins only.
- `face validate` on Pirate's folder: unchanged files are accepted as the run's; with a reviewer it stays `review_required` for the model that is `pending`; one byte added to `review.png` and the folder is refused.
- **After the model was approved**, the blurred Pirate was run again without `--allow-unapproved-model`: `review_required` with nothing in `blocked_by`, and `succeeded` once a reviewer was given (a development test on a copy of the folder, not a real acceptance).

### Into Unreal Engine

The repaired copy is an asset like any other. For Unreal it goes through the [pipeline](PIPELINE.md): `extract`, `plan`, `assemble`, `validate`, `export`, then `python tools/verify_unreal.py --blender <blender> --engine <UE_5.9> <export dir>` ([Unreal Verification](UNREAL_VERIFICATION.md)). An enlarged texture is imported at its new size; Unreal streams and compresses it, and 8192 costs memory.

Done on 2026-12-23 with the repaired Pirate (texture enlarged to 4096), as far as the export: the texture beside the exported FBX is the repaired one, equal in every pixel. The plan needed `--allow-unknown-pose` and the export `--allow-unvalidated`, for reasons that have nothing to do with the face: her T-pose conversion waits for a review, and the source mesh has 641 open edges. 

**Imported into Unreal 5.9** the same day: the material samples the repaired texture, as colour, and the normal map; the mesh, skinned in four poses, is within 0.028 cm of Blender's. The check as a whole says `failed`, for a warning that Unreal made the bind pose anew, which has nothing to do with the face ([results](UNREAL_VERIFICATION.md#results)). Nobody has looked at her in Unreal.

## Limits

- **A part that is present but wrong is not seen**: a doubled eye, a displaced brow or a stain has enough detail. There is no detector for wrong colours.
- **Only the close-up's view is painted and applied.** What lies round the side of the face keeps its old texture.
- **Only colour is changed.** The normal map still has the old eyes, if it had any; roughness is as it was.
- **One view is measured**, the first that found the face. What only other views show is not judged.
- **Hair cards hide the face.** The face map treats a transparent card as solid, so on Nova the face behind a loose strand belongs to the hair and stays `unknown`. That errs towards a review, not a wrong label.
- **What is found depends on the framing**; a few per cent change which three-quarter views find a face.
- Materials other than a Principled BSDF, and images combined by other nodes, are not worked out: no claim is made about them.
- The character has to stand upright and face -Y or +Y in Blender, and its textures have to be found: without them everything is magenta and no face is recognised.
- Which pixel shows which mesh face is kept (`views/*_faces.npy.gz`); the step from there to texels is not written.

## Not done

From issue #15: colour anomalies and edge coherence, telling smears from blur, normal passes, a map from pixels to texels (which mesh face a pixel shows is kept in `*_faces.npy.gz`), SAM 2 refinement of the masks, eyelashes, nostrils and ears. From issue #17: brows and lashes as geometry, more than one view, normal and roughness for what was painted, 16-bit and UDIM textures. From issue #18: a measure of whether a painting is good; production fixtures with a missing brow, a broken normal map and several materials on one face.

## Tests

`tests/test_face_regions.py` and `tests/test_face_detectors.py` run without Blender. `tests/test_blender_face_regions.py` runs the command on a generated figure with painted masks in place of the model, sound and with every fault at once, and `face repair` against a stand-in server; one marked `comfyui` paints with a real one (`COMFYUI_URL`), passed on 2026-12-23. `tests/test_face_repair.py`, `tests/test_face_project.py` and `tests/test_face_verdict.py` run without Blender; `tests/test_blender_face_run.py` runs all steps with stand-ins. The test marked `landmarks` runs the real model on a character named by `FACE_SAMPLE`; it passed on Black Maria.
