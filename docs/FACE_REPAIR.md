# Face Texture Repair

From [issue #14](https://github.com/devforgood/ModularCharacter/issues/14). **Only the first half of the first step exists ([issue #15](https://github.com/devforgood/ModularCharacter/issues/15)): finding where the parts of a face lie on the mesh.** Nothing looks for damaged textures yet and nothing is repaired.

## Finding the regions

```powershell
$env:FACE_LANDMARKER_PYTHON = "$PWD\.venv-sam2\Scripts\python.exe"      # any Python with mediapipe, opencv, Pillow
$env:FACE_LANDMARKER_MODEL = "$PWD\models\mediapipe\face_landmarker.task"
python -m modularcharacter face regions "D:\Assets\character.fbx"
```

MediaPipe is optional, runs in a Python of its own and sends nothing anywhere. The model file is `https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task`.

1. **Head.** 16.5 % of the height below the top of the meshes, in a view 30 % of the height wide. No rig is used.
2. **Views.** Front, both three-quarter views and both sides, drawn by the segmentation renderer with a map from every pixel to the mesh face it shows.
3. **Landmarks.** MediaPipe Face Landmarker looks for one face per view and gives 478 points. The outlines of brows, eyes, irises and lips become masks; the skin is the outline of the face less those.
4. **Which mesh.** On a character of several objects the hair often has the most vertices at the head. Rays through the box of the found face are counted by the object they hit first, and that object is labelled (`--object` names one instead). Brows or eyes that are objects of their own are not labelled.
5. **Fusion.** A mesh face gets the region that covers at least half of its pixels, over all views that found a face. A view that found none, or does not show the mesh face, does not count against anything.

Written to `<output-root>/asset-<id>/face/`: `face-regions.json` ([schema](../schemas/face-regions.schema.json)), `face-region-labels.json` (a region per mesh face), `views/` and `masks/`. The source is only read, and its hash is checked at the end.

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

## Results on ten real characters

Run on 2026-12-22 with Blender 5.3.0 and MediaPipe 1.2.2, 15 to 82 s each (the model 0.4 to 0.7 s). The regions were painted over the renders and judged by eye; there are no reference labels, so no accuracy is given.

| Character | Views with a face | Result | By eye |
|---|---|---|---|
| Black Maria | front, one 3/4 | completed | right |
| Peasant Girl | front, both 3/4 | `views_disagree` | right; the mesh is coarse, a brow is 9 faces |
| Pirate | front, one 3/4 | `region_missing`: right eye | right: she wears an eye patch |
| Nova | front, one 3/4 | `region_missing`: irises; `face_map_mismatch` | what is labelled is right, but half the face is not labelled (below) |
| Peasant Man | front, one side | `region_missing`, `regions_out_of_place` | right half good; left brow and eye wrong, which the check found |
| Prisoner | one 3/4 | three reasons | a decayed face |
| Castle Guard 01 and 02, Spartan | none | `face_not_found` | helmets cover the face |
| Guardian | none | `face_not_found` | the cloak covers the face |

## Limits

- **Hair cards hide the face.** The face map treats a transparent card as solid, so on Nova the face behind a loose strand belongs to the hair and stays `unknown`. That errs towards a review, not a wrong label.
- **What is found depends on the framing.** An earlier framing, a few per cent off, found the Pirate in both three-quarter views and took the side of a guard's helmet for a face (three review reasons).
- The character has to stand upright and face -Y in Blender.
- Which pixel shows which mesh face is kept (`views/*_faces.npy.gz`); the step from there to texels is not written.

## Not done

From issue #15: the detectors (blur, smearing, gloss, alpha, normal), UV diagnosis, normal and albedo passes, texel mapping, SAM 2 refinement of the masks. Issues #16 to #18: inpainting, compositing, quality checks.

## Tests

`tests/test_face_regions.py` runs without Blender. `tests/test_blender_face_regions.py` runs the command on a generated figure with painted masks in place of the model. The test marked `landmarks` runs the real model on a character named by `FACE_SAMPLE`; it passed on Peasant Girl.
