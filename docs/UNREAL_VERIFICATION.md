# Unreal Import Verification

**Status: run on 2026-12-21 with Unreal Engine 5.9.0 and Blender 5.3.0.** The assumptions about axes, scale, skeleton and morph targets hold; Unreal changes names, weight precision and the number of influences ([KI-21](KNOWN_ISSUES.md)). The check is automatic. The manual procedure below it is for looking at the sample by eye.

## Automatic check

```powershell
python tools\verify_unreal.py --blender "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --engine "C:\Program Files\Epic Games\UE_5.9" <export dir> [<export dir> ...]
```

An export dir is the `export/` directory `modularcharacter export` wrote. The tool:

1. builds the small C++ module of the project in `unreal/` (needs Visual Studio's C++ tools; about a minute the first time);
2. has Blender open the assembled file and write where every vertex is at rest, with each morph target at 1, with each of the four most used bones turned by 30 degrees, and with each bone-driven parameter at 1;
3. has Unreal import the part files on one shared Skeleton and the combined file on its own, using Interchange's default settings, and skin the parts in the same poses, following the first part by Leader Pose;
4. compares the two vertex by vertex, both ways.

It checks bones, parents and bone positions, the shared Skeleton, triangles, the side the faces look to (by the sign of the volume they enclose; since 2026-12-27), influences per vertex, material and morph target names, that every slot has a material of the character and not one of the engine, that this material samples each exported texture whose link the FBX carries and Unreal reads ([Textures](#textures)), that a texture feeding base colour is read as colour and one feeding normal, metallic or roughness as data, warnings Interchange gives about the files, and the vertex distances: at most 0.01 cm at rest and for morph targets, 0.1 cm in a pose. Results go to `data/output/unreal-check/<name>/result.json`. The weights are imported in 8 or 16 bits as the export's manifest says (`unreal_import`), in 8 when it does not say. `--high-precision-weights` and `--default-weights` import in 16 or 8 bits whatever it says; when a pose fails in 8 bits and passes in 16, the cause is Unreal's storage and not the file. The export directories are not changed. Imported assets stay in `unreal/Content/Check/`, which git ignores. The material and texture checks and the tie of a result to the export's file hashes (issue #24) were first run in Unreal on 2026-12-23. When the engine-side code for the materials fails, the skinning comparison still runs and the material checks fail as not measured.

Unreal may have fewer triangles than the export only by those that collapse: its skeletal mesh build joins corners in the same place (0.00002 cm) whose UVs differ by no more than 1/1024 and whose tangents and weights agree, and leaves out a triangle that is left with two corners. Blender counts the triangles this can happen to, without looking at tangents and weights, so the count is an upper bound; none of them has an area. Fewer than that, or more than were exported, fails. The number missing is in `dropped_triangles`.

### Textures

What Unreal's default import takes from an FBX file written by Blender, seen on 2026-12-23 by importing a character with a different image on each input:

| Principled input | In Unreal |
|---|---|
| Base Color, Emission Color | sampled, as colour |
| Normal | sampled, as a normal map |
| Roughness | sampled, but **as colour (sRGB on)**, through a Phong shininess input: the check fails. Not usable as it comes in |
| Metallic, Specular IOR Level, Emission Strength | **not sampled**: Blender links them to `ReflectionFactor`, `SpecularFactor` and `EmissiveFactor`, and Unreal does not read a texture there |
| Alpha | the link is not in the FBX; the export's manifest warns |

Links that do not arrive are no failure of the export. They are listed in `result.json` as `texture_links_not_in_fbx` and `texture_links_unreal_ignores` and printed as `connect by hand`. The files are in `textures/`. `passed` therefore does not mean that the character looks right as it was imported.

### Materials from the manifest

`unreal/Scripts/connect_materials.py` replaces the imported materials by ones made from what the export's manifest says of them (`materials`, schema 1.13; an older export has to be written again). Import the FBX files, then in the editor's Cmd console:

```
py "<repository>/unreal/Scripts/connect_materials.py" "<export dir>" /Game/Characters/Girl
```

It finds the meshes of the export in that folder by name, puts textures and materials into `<folder>/Materials`, gives the slots the new materials and saves what it touched. Run again, it makes them over. The editor needs the Python Editor Script Plugin.

- Base colour, emission (colour times strength), normal, roughness, metallic, specular and alpha are connected, from the channel the manifest names and inverted where it says so; an input without a texture gets its value from Blender. A colour picture on an input that takes one number gives its luminance, as in Blender.
- Roughness, metallic, specular and alpha pictures are read as data, normal maps with green flipped and at the strength they had.
- A material with a picture on alpha is masked, at a clip value of 0.25, and not translucent. Every material is two-sided. Ambient occlusion is not connected, because Blender's shader has no input for it and the manifest does not name one.
- **Nothing is guessed.** What cannot be made exactly is printed as `By hand`: a link through other nodes, an input Unreal's default shading does not have, one alpha value over a whole surface, a picture that would have to be colour and data at once, a material that is not one Principled BSDF. Such a material keeps what it had on import; such an input is left alone.

`tools/verify_unreal.py --connect-materials` does the same to the imported parts and holds the materials to the manifest: every texture used and read the right way, every input connected, and shaders that compile (check `material_inputs`). It does not judge the picture on the screen ([Pictures](#pictures)). The first run compiles the shaders: about nine minutes for 21 materials, against half a minute without.

Tried on 2026-12-27 (Unreal Engine 5.9.0, Blender 5.3.0):

| Export | Result | By hand |
|---|---|---|
| girl2, 5 parts | passed; without the option it fails on two roughness textures | none |
| Eidos, 16 parts | passed | none |
| Eleanor, 8 parts | passed; without the option it fails on three roughness textures | none |
| A generated character with packed and inverted channels, a normal map at half strength, emission, a separate alpha picture and a coat | passed | the coat |

### Pictures

`--pictures` draws the imported parts together, at rest, from the front, side and back, and writes two pictures beside `result.json`:

- `unreal_lit.png`: with three plain lights that turn with the camera, so that every view is lit alike;
- `unreal_colour.png`: the bare base colour, to hold against what [`tools/render_views.py`](DEVELOPMENT.md) draws of the assembled `.blend`.

With `--connect-materials` they show the materials made from the manifest, without it those of Unreal's default import. The check `pictures` fails only when a view could not be drawn or shows nothing but background; the share of each view that is not background is under `pictures` in `result.json`. **What the pictures show is for a person to judge.**

Looked at on 2026-12-27 for Eidos (16 parts, `--connect-materials`): shape, textures, normal maps and base colour look the same as in Blender, from the workbench for the base colour and from Eevee with the same three lights for the lit one. Thin strands of hair at the front and sides are fewer in Unreal, because the material is masked and not translucent. The pictures also showed what no check had: her eyes were white, in Blender as in Unreal. The downloaded file has the see-through layers of the game's eye shader (reflection, tear film, shadow) opaque and without a texture, and they covered the eyes; the brows and lashes were white for want of a material. That is put right in the copy the pipeline is given, and with it (11 parts) the eyes show and every check passes. The generated character has one colour a texture and shows only that something is drawn. Not looked at: the other characters, packaged builds, translucency, and Lumen or a level's own light.

### In motion

`--motion motion.json` also puts animation clips on the character and compares it while it moves. The file is the one `tools/try_cape.py` takes ([form](../scripts/blender_clip_motion.py)). Blender lays the clips on the character's skeleton and writes them to an FBX file; Unreal imports that for the Skeleton of the parts and plays it on the first part, which the others follow. At two moments of each clip every vertex is held against the assembled `.blend` in the pose Blender reads from the same file (check `motion`, at most 0.1 cm). With `--pictures` one of these moments of each clip is drawn too (`unreal_motion_<clip>_lit.png`).

Run on 2026-12-27 with Mixamo's Longbow Locomotion Pack, which is not in the repository: standing, walking, running, turning by 90 degrees and a crouched walk, 10 moments.

| Character | Result | Largest distance | Added by Unreal's compression |
|---|---|---|---|
| Eidos, 266 bones, 11 parts | passed | 0.016 cm | 0.31 cm |
| girl2, 53 bones, 5 parts, 8-bit weights | **failed** on `motion` | 0.143 cm | 0.35 cm |
| girl2, `--high-precision-weights` | passed | 0.0008 cm | 0.35 cm |

- **Compression.** Unreal compresses an animation on import, and that alone moved a vertex by up to 0.35 cm. It belongs to the animation and not to the character, so the check reads the keys as they were imported, and the result gives the other number beside it (`moved_by_animation_compression_cm`) without judging it.
- **Weights.** girl2 bends further here than the 30 degrees of the ordinary check, and 8 bits are no longer enough for the limit. Its manifest asks for "Use High Precision Skin Weights" since ([Weights in 8 bits](#weights-in-8-bits)).
- **Bounds.** Without a physics asset the bounds of a mesh stay with its root bone. In a clip that travels in the hips the head, a part of its own, left them and was not drawn while the body was. The pictures use enlarged bounds. In a game, move the actor or the root bone, or give the parts a physics asset; following a leader does not help by itself, the leader needs one.
- **Helper bones.** A clip moves only the bones it names; the others follow their parents. In the game Eidos comes from, helper bones have a motion of their own. Without it the ornaments behind her shoulders stand up to 2.2 cm further off the body than at rest; the 14 pieces that open most are all theirs. This was measured by hand in Blender and is not a check.
- In the pictures of Eidos and, drawn in Blender with clothes that are not part of the export, of girl2, shoulders, hips and knees bend without collapsing.

Not tried: animation made for the character's own skeleton, Unreal's own retargeting, root motion, a packaged game.

The comparison of vertices does not depend on any of the pictures: they are skinned on the CPU by the module, with the engine's bone matrices and the imported weights and morph targets.

## Results

| Character | Bones | Vertices | Default import | Largest distance in a pose | 16-bit weights |
|---|---|---|---|---|---|
| Generated sample | 19 | 16 | **failed**: 19 influences cut to 8 | 5.90 cm | same |
| g1, g2, g3 | 65 | 125,336 each | **failed** in 3 of 4 poses, all else passed | 0.52 cm | passed, 0.0017 cm |
| Eleanor, 8 parts | 57 | 169,766 | passed | 0.064 cm | passed, 0.0002 cm |

Run again on 2026-12-27 (Unreal Engine 5.9.0, Blender 5.3.0, after the changes of that week):

| Export | Result | Largest distance in a pose |
|---|---|---|
| Generated sample, 19 influences | **failed** as before, on influences and poses only | 5.90 cm |
| One part with 19 influences, exported on an approval of `bone_influences` | **failed** the same way | 5.90 cm |
| One part with 8 influences, validated | passed | 0.039 cm |
| Two parts, prepared and exported through the ComfyUI nodes | passed | 0.00002 cm |
| Eleanor, 8 parts | **failed** on one check: three roughness textures are read as colour ([Textures](#textures)); shape, skeleton, influences and poses passed | 0.064 cm |

The second row is what approving `bone_influences` means: the approval lets the file out and does not change what Unreal does with it. The box of the fixture is 1 m wide and follows all bones equally, which is as bad as it gets; for a real character look at the pose distances before relying on such an approval. Eleanor passed on 2026-12-21, before the texture check existed.

### Weights in 8 bits

Tried on 2026-12-28 for issue #21 (Unreal Engine 5.9.0, Blender 5.3.0). The engine's source says how weights are stored: they are made to add up to 1 in 16 bits, each is cut to its upper 8 bits, and what is cut off is given to the strongest bone. So no vertex loses weight. `core/validation/weight_storage.py` does the same, and `result.json` holds the calculated distances against those of Unreal (`eight_bit_weights`):

| Character, imported in 8 bits | Poses times parts | Calculated, largest | Unreal, largest | Largest difference |
|---|---|---|---|---|
| girl2, 4 bends, walking and running | 40 | 0.1227 cm | 0.1221 cm | 0.0006 cm |
| Eleanor, 4 bends | 32 | 0.0642 cm | 0.0642 cm | 0.0001 cm |
| Eidos, 4 bends | 44 | 0 | 0.0001 cm | 0.0001 cm |

What `validate` then says of them, from its own poses:

| Character | Largest distance | Pose | 16 bits |
|---|---|---|---|
| girl2 | 0.131 cm | `crouch` | yes |
| Eleanor | 0.158 cm | `arms_raised_elbows_bent` | yes |
| Eidos | 0 | any | no: its weights are whole steps of 8 bits already |

- girl2 and Eidos were validated and exported again from copies and imported as their manifests say. girl2, in 16 bits, is within 0.0006 cm also while walking and running, where it failed in 8; Eidos passes in 8.
- Eleanor passes the check of the import in 8 bits, because that turns only the four most used bones, one at a time. Not imported in 16 bits this time; on 2026-12-21 that gave 0.0002 cm. Her motion was not tried: the thumb of her rig is held in place and the check refuses to pose it.
- The vertices are skinned by the check's module. A picture drawn on the GPU of girl2's hair, carried 20 m from the origin, is the same in 8 and 16 bits, so nothing is pulled towards the origin there either.

### Converted garments

Run on 2026-12-28 (Unreal Engine 5.9.0, Blender 5.3.0) on two [converted garments](CONVERSION.md), each with the body it was converted for, and on one of them as its author made it. All three were exported on development approvals with `--allow-unvalidated`, for this check alone; `poses` turns the four most used bones by 30 degrees.

| Export | Bones on a vertex, body and garment | 8 bits, largest distance | 16 bits, largest distance |
|---|---|---|---|
| Guard 1 on guard 2, same bones | 4 and 6 | 0.074 cm, on the body; 0.062 cm on the garment | 0.0005 cm |
| Guard 1 with the author's weights | 4 | 0.066 cm | 0.0002 cm |
| Eleanor's stockings on guard 2, through a mapping of bones | 4 and 4 | 0.044 cm | 0.0005 cm |

- **Transferred weights arrive as any others do.** The parts share one skeleton, no influence is lost, and every vertex is where Blender has it. In 16 bits, as all three manifests ask, and with `--connect-materials` every check passes. In 8 bits the last one fails on its roughness texture, for the [reason known](#textures).
- 8 bits cost a converted garment about what they cost its original. From the poses of `validate`, which go further, the manifest gives 0.159 cm for the converted guard and 0.130 cm for the original, both while crouching and both over the limit of 0.1 cm.
- The transfer blends the weights of three corners and so gives a vertex more bones than either mesh had: 6 against 4. None here reached the 8 that `max_influences` allows, so the cut at 8 was not tried on a converted garment.
- The pictures show both at rest as in Blender: the guard whole, and the stockings standing out behind the legs of a character they do not fit. Unreal neither repairs nor worsens a bad fit.
- Not tried: animation clips on a converted garment.

### Several root bones and mirrored meshes

Tried on 2026-12-27 for issue #32 (Unreal Engine 5.9.0, Blender 5.3.0). Every case is the generated humanoid with 19 bones under one root, exported by the pipeline from an FBX source; a prop is a box on two bones of its own.

| Case | What Unreal made of it |
|---|---|
| One root; the same with a prop under it | passed |
| A second root with a prop on it | **failed**: the second root and the bone below it are missing in every part and in the combined file. The prop is there and is bound to the first root: turning that moves its vertices by 19.8 cm where they should stay |
| Three roots, a prop on each of the two others | **failed** the same way for both |
| A second root that no vertex follows | **failed**: that bone is missing, everything else is right |
| The same root as the first bone of the file | **failed**: all 19 bones of the character are missing, and its body is bound to the helper |
| A prop with scale (-1, 1, 1) | **failed**: every vertex is in its place and the faces are inside out |
| The armature with scale (-1, 1, 1) | **failed**: the faces of every part are inside out |
| A prop with scale (1, 2, 1) | passed |

- Unreal keeps the first root of the file and says nothing: Interchange gave no warning in any case, each file became one skeletal mesh, and the parts shared one Skeleton.
- So `validate` fails an export with several root bones and sends a mirrored mesh to review (the check `engine_import`, [Validation](VALIDATION.md#checks)). A helper root fails too although no vertex is lost: which root is kept hangs on the order in the file.
- Blender's FBX import marks every bone as a deform bone, so a helper root of an FBX source counts as one that is exported. In a `.blend` with the flag off it is not written.
- Not tried: saving and opening the imported assets again, and Unreal's older FBX importer.

### The list of bind poses

An FBX file says twice where the bones were when the mesh was bound: in a matrix beside the weights of every bone, and in a list of bind poses. Blender writes both. On 2026-12-27 a game character (`Eidos`, 266 bones, 16 parts, Unreal Engine 5.9.0, Blender 5.3.0) passed every check of the pipeline and came into Unreal with its vertices up to 176 m away, 100 times too large, with a warning that the bind pose is not valid.

- Interchange asks the FBX SDK whether the list agrees with the hierarchy. Asked directly, with the SDK of the engine, it named two of the 266 bones. It compares place, scale and Euler angles relative to the parent, to within 0.0001, for angles of a degree. The exporter's numbers, in single precision, are not closer than that where the angles are near 90 degrees about Y. Eleanor passed with 0.0000995.
- When it says no, Interchange moves the vertices by the pose at time zero, and there the transform of the mesh object is lost: the scale of 100 the exporter writes for metres, or a turn.
- Without the list the SDK makes one from the matrices beside the weights, and accepts it. So the export leaves the list out ([Export](EXPORT.md#fbx-settings)).

| Eidos | Unreal | Largest distance |
|---|---|---|
| as exported before | **failed**: bind pose refused in all 17 files | 17,571 cm |
| list written again from the exact transforms (head only) | **failed** the same way | 16,816 cm |
| data in centimetres, no scale on the objects | right, but the warning stays, and Eleanor now got it too | 0.015 cm |
| **without the list** | **passed**, no warning | 0.00008 cm |

Eleanor and the generated character with morph targets come in as before without the list. Of the applications that read FBX only Unreal and Blender were tried.

### Named FBX options and the exporter's defaults

For issue #26, on Blender 5.3.0: every option the export names has the value the exporter has by default, but for the project's own choices ([Export](EXPORT.md#fbx-settings)). The options left unnamed concern animation, batches and the file dialog. The generated humanoid with a prop and Eleanor were each exported twice from one assembled file, once with the 24 other options named and once without them. What Unreal made of both, and all vertex distances, are identical. The FBX files are not byte for byte: Blender writes the time and new IDs into each.

### A body candidate on a real character

For Eleanor, whose body part has 65,594 vertices, a [body candidate](ASSEMBLY.md#body-candidate) was made by moving the skin of the torso outwards by up to 1 cm (a test shape, not a reconstruction). 4,045 vertices were moved in the assembly; the crossings with hair and clothing this made were sent to review, and the export was refused until they, the open edges and the region were approved (approvals of the kind `development`: nobody judged the character). In Unreal the body has the candidate's shape and every check passed but the three roughness textures.

At rest every vertex is within 0.0001 cm in all five of the first table. None of the four real characters is a validated assembly; they were exported with `--allow-unvalidated` to test the files.

The generated 19-influence sample is deliberately invalid under the pipeline's default Unreal limit: `validate` must return `needs_review`. The sample builder exports it with `--allow-unvalidated` solely so the Unreal import check can demonstrate the engine's truncation from 19 influences to 8. Its manifest is not a production-validated export. The ordinary fixture is a box that follows three bones (hips, spine and chest) with 3 influences per vertex; `humanoid_a_every_bone` has a box along each of the 19 bones, for the bend check; the dedicated high-influence fixtures test the review gate.

- **Axes and scale:** 1 Blender unit is 100 cm, X stays, Y flips, Z stays up.
- **Skeleton:** no extra `Armature` bone; every part file is accepted on the Skeleton made by the first. The combined file becomes one skeletal mesh.
- **Morph targets:** `Wide`, `Tall`, `Bulge` and `Long` have Blender's shape and start at 0, also when the source had them at another value.
- **Leader Pose:** followers move with the leader's bones. A morph target set on a leader component also acts on a follower that has one of that name.
- **Bone-driven parameters:** `shoulder_width` and `hip_width`, applied as component-space bone offsets, land within 0.0001 cm of Blender's preview.
- **Names:** the part of a name before its last `:` is dropped, spaces in bone names become `-`, and other characters an object name cannot hold become `_`. `renamed` in `result.json` lists them.
- **Bind pose:** Unreal can throw away the bind pose of a whole mesh over a list in the file that the export no longer writes ([below](#the-list-of-bind-poses)). Until 2026-12-27 it did: cape bones laid along the cape brought the mesh in lying on its back, and pointing the bones up cured it. The check still reports the warning.
- **Pirate with a repaired face** (2026-12-23, 76 bones, one part, texture enlarged to 4096): **failed**, only on the bind pose warning, for the part and for the combined file. Largest distance 0.028 cm. The repaired base colour and the normal map are sampled, read as colour and as data. 327 of 23,530 triangles are missing; 365 can collapse. They belong to spare parts the author drew to a point.
- g1 to g3 with [cape bones](POSE_CONVERSION.md#cape-bones) (85 bones): passed, 0.0014 cm with 16-bit weights.
- g1 to g3 lose most to 8-bit weights because their weights add up to as little as 0.59 and 61,811 of them are below 1/255. Import such a character with "Use High Precision Skin Weights".

Not checked: materials and textures by eye but for [one character](#pictures), animation in a game (check 18 below), packaged builds, and the older FBX importer.

## Animation track coverage

Pass one or more Unreal asset paths for AnimSequence assets already imported into the
verification project:

```powershell
python tools\verify_unreal.py --blender "<blender.exe>" --engine "<UE_5.9>" `
  --animation-asset "/Game/Animations/Walk" `
  --animation-asset "/Game/Animations/Attack" <export dir>
```

For each sequence, the Unreal-side script reads its bone track names with
`unreal.AnimationLibrary.get_animation_track_names`, compares them with the
reference bones of the imported target Skeleton using the same `unreal_name`
conversion as FBX verification, and writes an `animations` array to
`result.json`. Each entry reports matched, missing and unmatched names,
counts, and `coverage_ratio`. The report is informational only and does not
change the export pass/fail verdict. The ratio uses all reference bones in the
target Skeleton as its denominator.

This is a track-presence measure: a listed track may contain no meaningful
motion, and an absent track may still inherit motion from an animated parent.
It does not prove runtime retargeting, pose quality, or visual compatibility.
Run on 2026-12-27 against real AnimSequence assets: the engine's `Tutorial_Idle`
and `Tutorial_Walk_Fwd` (another skeleton) cover 0 of 19 bones of the fixture and are
listed as unmatched; an animation imported for the fixture's own skeleton covers 19 of
19. An asset path that does not exist leaves the whole export `NOT CHECKED`, with the
path in `unreal_error.txt`.

## Cape physics

```powershell
python tools\try_cape.py --blender <blender.exe> --engine <UE_5.9> <export dir> [<export dir> ...]
```

For characters converted with [`pose.cape_bones`](POSE_CONVERSION.md#cape-bones) or [`pose.skirt_bones`](POSE_CONVERSION.md#skirt-bones). Unreal imports the export, builds one physics asset for the cape and the skirt and runs a fixed motion of 9.5 seconds with it: stand, run at 4 m/s, stop, bow 45 degrees, rise, turn about, stand. Blender compares every sixth step with the mesh at rest. The tool measures and passes no verdict. Mesh, physics asset and materials are saved in the project under `/Game/Cape/<name>`. The materials are built from the export's manifest (`unreal/Scripts/materials.py`), with roughness, metallic and occlusion, which FBX does not carry, two-sided, and with the green of the normal map turned over, which Unreal has the other way round than Blender. The run needs a graphics card to compile them. Numbers and frames to look at go to `data/output/cape-trial/<name>/`.

The physics asset (`UCapeLibrary::BuildCapePhysics`):

- a flat simulated box for each bone, jointed along its chain;
- ties between neighbouring chains, at the lower end of each box, that let them drift by a share of their distance; a closed skirt's last chain is tied to its first, an open coat's is not;
- kinematic capsules for the body, as thick as three quarters of the mesh around the bone, and no thicker than leaves the cloth free at rest;
- linear damping of 1.5 on the boxes in place of air. Without it a cape hangs straight down at any steady speed.

| Setting | Cape | Skirt |
|---|---|---|
| Swing of the root away from the body, towards it | 70, 70 degrees | 35 behind to 70 in front, 10 |
| Swing of the other bones | 25, 25 | 25, 10 |
| Drift between chains | 10% | 35% |
| Mass of a box | 0.5 kg | 3 kg |
| Drift of the front chains from the thigh | not tied | 6% of the skeleton's height |

As light and as free as the cape, the skirt came through it from inside in the turn, six boxes at once. With these settings none did.

Run on 2026-12-21, cape and skirt together, before the front chains were tied to the thighs, largest over each phase:

| Phase | g1: longest stretch | Edges over 3% | In the body | g3: longest stretch | Edges over 3% |
|---|---|---|---|---|---|
| Stand | 1.0% | 0 | 0.0 cm | 2.2% | 0 |
| Run | 3.4% | 4 | 2.9 cm | 10.7% | 58 |
| Stop | 2.8% | 0 | 0.0 cm | 9.4% | 26 |
| Bow | 1.1% | 0 | 0.0 cm | 2.0% | 0 |
| Turn about | 1.7% | 0 | 0.0 cm | 6.1% | 15 |
| Stand again | 1.6% | 0 | 0.0 cm | 2.4% | 0 |

Stretch is the change of an edge's length as a share of the skeleton's height, "in the body" how far the middle of a box reaches into a capsule. In pictures the cape flies back in the run, swings forward and is caught by the body at the stop and follows the back in the bow; the legs push the skirt ahead of them; both hang as before at the end. Before cape and sleeve were [cut apart](POSE_CONVERSION.md#cutting-cloth-free), the cloth between them stretched by 9.0% in the run on g1.

- The 58 edges on g3 were cloth between the legs taken for skirt. That is corrected in the numbers for animation clips below, not in this table.
- `FPhysAssetCreateParams` creates bodies that collide with nothing unless `bDisableCollisionsByDefault` is turned off. With it on, the cape swung through the body.

### With animation clips

```powershell
python tools\try_cape.py --motion motion.json --blender <blender.exe> --engine <UE_5.9> <export dir>
```

The motion file lists clips to play one after the other; its form is described in `scripts/blender_clip_motion.py`. Where the clips' rig names its bones differently, `bones` in the motion file says which is which. Blender puts them on the character, whose rest pose and proportions may differ, and Unreal imports the result as an animation sequence and plays it. Travel stays in the hips. Without a skinned mesh in the file Unreal drops the rotation of the armature object, and the character lies on its back; the script adds a triangle to each bone.

Run on 2026-12-21 with Mixamo's Longbow Locomotion Pack, which is not in the repository, 23 seconds, largest over each phase:

| Phase | g1: longest stretch | Legs bare, chains not tied | Legs bare, tied | g3: longest stretch |
|---|---|---|---|---|
| Idle | 1.9% | 1% | 1% | 2.1% |
| Walk | 1.9% | 0% | 0% | 2.0% |
| Run | 3.4% | 8% | 6% | 4.0% |
| Stop | 2.6% | 7% | 1% | 3.3% |
| Turn 90 degrees | 2.6% | 5% | 1% | 2.7% |
| Crouched walk | 4.1% | 9% | 3% | 3.8% |
| Idle again | 3.4% | 8% | 0% | 3.2% |

"Legs bare" is the share of the leg's vertices that cloth hides at rest and that can be seen from a quarter of all around.

The scripted motion had not shown this: a knee thrust forward between two chains of the skirt parted them, came out in front, and stayed there. Thicker thighs, boxes without gaps, wider joint limits and up to eight physics steps a frame did not help. Tying the front chains to the thigh by less than the thigh is thick did.

What is left: boxes of the skirt still reach up to 12 cm into the thigh in the crouch, and two or three come through the cape where the crouching thigh lifts the skirt's side. In pictures both are hard to see.

**A coat open in front**, run on 2026-12-22 with the same clips on a character with a 3ds Max biped rig (`Eleanor2`, see [Results on Real Characters](REAL_CHARACTER_RESULTS.md)):

| Phase | Longest stretch | In the body | Legs bare |
|---|---|---|---|
| Idle | 0.3% | 0 cm | 1% |
| Walk | 0.4% | 0 cm | 3% |
| Run | 1.0% | 0.4 cm | 3% |
| Stop | 0.7% | 0.2 cm | 1% |
| Turn 90 degrees | 0.4% | 0 cm | 2% |
| Crouched walk | 0.8% | 2.5 cm | 3% |

It needs no settings of its own. A knee goes out through the opening, and the front edges follow the thighs. The stretch does not show cloth that was wrongly left with the legs: a version that cut a strip off both front edges had nearly the same. Look at the pictures.

**Not tried:** a running game, the RigidBody animation node, which takes the same physics asset and costs less than simulating in the world, frame rates other than 60, and the cost itself. The capsules follow the bones' thickness, not armour.

# Manual procedure

Useful for looking at the sample in the editor. It was written before the automatic check; checks 1 to 13 and 15 to 17 are covered by the results above.

## 1. Build the sample

```powershell
python tools\build_unreal_sample.py --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
```

This writes `data\output\unreal-sample\`:

```text
character\export\SK_Sample_Body01.fbx       the body, on the whole skeleton
character\export\SK_Sample_Clothing01.fbx   a sleeve on the left upper arm
character\export\SK_Sample.fbx              both on one skeleton
character\export\export.json                export manifest
character\customized\preset-*\preview.glb   the shape Blender gets for each preset
expected.json                               the numbers to compare with
```

The sample is a generated test rig: a box for a body, a small box for a sleeve, 19 bones named `Bone01` to `Bone19`. It is enough to check axes, scale, the skeleton and morph targets. It says nothing about how a real character looks.

What it contains, in Blender's frame (Z up, the character faces -Y, metres):

- Body: a box from (-0.15, -0.15, 1.05) to (0.15, 0.15, 1.35). Morph target `Wide` moves the +X side out by 0.05. Morph target `Tall` raises the four top corners by different amounts: 0.04 at (-X, -Y), 0.08 at (-X, +Y), 0.12 at (+X, -Y), 0.16 at (+X, +Y).
- Sleeve: a 0.1 box on the character's left arm (+X). Morph targets `Bulge` (doubles its Y size) and `Long`.
- The feet bones point towards -Y, the direction the character faces.

`expected.json` lists file and mesh names, the bones with their parents, the morph targets of each mesh, the parameters, and for three presets the bounds of each mesh in Blender metres and in Unreal centimetres **if** import converts as assumed: 1 unit = 100 cm, X stays, Y flips, Z stays.

## 2. Import

In an empty Unreal Engine 5.9 project:

1. Import `SK_Sample_Body01.fbx` as a Skeletal Mesh with morph targets enabled, letting it create a new Skeleton. Keep the import settings at their defaults and write down any you change.
2. Import `SK_Sample_Clothing01.fbx` as a Skeletal Mesh, choosing the Skeleton created in step 1.
3. Import `SK_Sample.fbx` separately, with its own new Skeleton.

## 3. Check and record

| # | Check | Expected if the assumptions hold |
|---|---|---|
| 1 | Each file imports without errors; note every warning | no errors |
| 2 | Body mesh bounds, in cm | X -15..15, Y -15..15, Z 105..135 |
| 3 | Which way is up, and which way do the feet bones point | up is +Z; the feet point along one horizontal axis — write down which |
| 4 | Which side is the sleeve on, in Unreal's X/Y | X 22.9..32.9 if X stays; write down what it is |
| 5 | Skeleton: number of bones, and the root | 19 bones, root `Bone01`, **no** extra bone named `Armature` above it |
| 6 | Bone names and parents | as in `expected.json` → `skeleton.bones` |
| 7 | Morph targets on the body | `Wide`, `Tall` |
| 8 | Morph targets on the sleeve | `Bulge`, `Long` |
| 9 | Body with all morph targets at 0 | top at Z 135. In Blender the source had `Tall` at 0.5; whether Unreal starts at 0 is one of the questions |
| 10 | `Wide` = 1 on the body | X max goes from 15 to 20; nothing else moves |
| 11 | `Tall` = 1 on the body | the four top corners rise by 4, 8, 12 and 16 cm. **Which corner rises by 16** tells how X and Y were converted: (+X, -Y) if Y flips |
| 12 | The sleeve file is accepted against the body's Skeleton | yes, without a skeleton-mismatch prompt |
| 13 | Body as leader, sleeve following with Leader Pose; rotate the left upper arm bone | the sleeve follows the arm |
| 14 | With Leader Pose set, set `Bulge` on the sleeve component, and separately set a morph target on the leader | write down whether each component needs its own morph target values |
| 15 | Combined file: one mesh or two, and its material slots | write down what it is |
| 16 | Materials: `Skin`, `Trim`, `Cloth` | write down the names and count Unreal creates |

### Bone-driven parameters

`expected.json` → `parameters` lists `shoulder_width` with two `bone_translation` bindings (offset ±0.027 m in X) and `hip_width` (±0.015 m). In Blender, moving the head of the left upper arm bone by +0.027 m in X moves the sleeve's bounds from X 22.9..32.9 cm to 25.6..35.6 cm (`presets.wide`).

| # | Check | Expected if the assumptions hold |
|---|---|---|
| 17 | Move the left shoulder bone by 2.7 cm along the axis that corresponds to Blender's +X, in component space, with a bone-modifying node in an Animation Blueprint or a control rig | the sleeve bounds become X 25.6..35.6 |
| 18 | Do the same while an animation plays | write down whether the offset survives animation and where it must be applied |
