# Face Texture Repair

From [issue #14](https://github.com/devforgood/ModularCharacter/issues/14). **Only the first step exists ([issue #15](https://github.com/devforgood/ModularCharacter/issues/15)): finding where the parts of a face lie on the mesh, and what is wrong with their textures, materials and UVs. Nothing is repaired.**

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

## Limits

- **A part that is present but wrong is not seen**: a doubled eye, a displaced brow or a stain has enough detail. There is no detector for wrong colours.
- **One view is measured**, the first that found the face. What only other views show is not judged.
- **Hair cards hide the face.** The face map treats a transparent card as solid, so on Nova the face behind a loose strand belongs to the hair and stays `unknown`. That errs towards a review, not a wrong label.
- **What is found depends on the framing**; a few per cent change which three-quarter views find a face.
- Materials other than a Principled BSDF, and images combined by other nodes, are not worked out: no claim is made about them.
- The character has to stand upright and face -Y or +Y in Blender, and its textures have to be found: without them everything is magenta and no face is recognised.
- Which pixel shows which mesh face is kept (`views/*_faces.npy.gz`); the step from there to texels is not written.

## Not done

From issue #15: colour anomalies and edge coherence, telling smears from blur, normal passes, a map from pixels to texels (which mesh face a pixel shows is kept in `*_faces.npy.gz`), SAM 2 refinement of the masks, eyelashes, nostrils and ears. Issues #16 to #18: inpainting, compositing, quality checks.

## Tests

`tests/test_face_regions.py` and `tests/test_face_detectors.py` run without Blender. `tests/test_blender_face_regions.py` runs the command on a generated figure with painted masks in place of the model, sound and with every fault at once. The test marked `landmarks` runs the real model on a character named by `FACE_SAMPLE`; it passed on Black Maria.
