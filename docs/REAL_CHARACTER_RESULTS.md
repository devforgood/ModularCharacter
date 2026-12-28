# Results on Real Characters

**Status: measurements from eight sample files, run on 2026-12-21 with Blender 4.5.18. Partial pass. No sample is an approved automatic assembly, and no limit was changed because of them.** The sample files are not in the repository; they are third-party characters. What Unreal does with any of the output is untested ([KI-21](KNOWN_ISSUES.md)).

The purpose of this page is to hold the numbers that limits will later be calibrated against. Decisions taken from them are in [Known Issues](KNOWN_ISSUES.md) KI-20, KI-23 and KI-24.

## Samples

All are FBX with a humanoid rig of 65 to 69 bones stored at armature scale 0.01, and none has shape keys.

| Sample | Meshes | Vertices | Rest pose | Read |
|---|---|---|---|---|
| A | 1 (1 material) | 8,094 | T-pose | yes |
| B | 2 | 24,746 | T-pose | yes |
| C | 1 | 16,211 | arms 17.8° below horizontal | yes |
| D | 6 (body, hair, eyelashes, shirt, pants, shoes) | 31,440 | T-pose | yes |
| E | 7 (body, eyes, eyelashes, hair, top, bottom, shoes) | 19,404 | T-pose | yes, FBX 6.1 |
| F | 4 | 10,754 | T-pose | yes, FBX 6.1 |
| G | 1 | 2,654 | T-pose | yes, FBX 6.1 |
| H | 1 | 10,273 | one arm 16.6° down, one level | yes, FBX 6.1 |

Blender's standard FBX importer reads binary FBX 7.1 and newer, and the four FBX 6.1 files failed in it. They are now read with the newer importer that Blender 4.5 added, and the inspection report says so in its first warning ([Asset Inspector](ASSET_INSPECTOR.md)). On the four files both importers can read, they gave the same bones and vertices, with bone positions 0.000001 apart; for one of the four that was still enough to change the bind-pose fingerprint (KI-24).

## Pose

| Sample | Classified | T-pose to A-pose conversion | Worst edge | Edges over 1.5 | 99% of edges within | Where |
|---|---|---|---|---|---|---|
| A | `t_pose`, 1.0 | `needs_review` | 4.62 | 55 of 22,604 (0.24%) | 1.11 | upper arms and shoulders; 53 shortened |
| B | `t_pose`, 1.0 | checks passed | 1.05 | 0 of 49,898 | 1.05 | — |
| C | `other`, 0.64 | not attempted | — | — | — | — |
| D | `t_pose`, 1.0 | `needs_review` | 11.44 | 55 of 59,073 (0.09%) | 1.38 (shirt) | shirt sleeves (53); hair (2) |
| E | `t_pose`, 1.0 | `needs_review` | 3.00 | 34 of 38,125 (0.09%) | 1.44 (top) | top: upper arms and chest |
| F | `t_pose`, 1.0 | `needs_review` | 1.90 | 21 of 21,363 (0.10%) | 1.28 | upper arms and chest |
| G | `t_pose`, 1.0 | `needs_review` | 1.71 | 5 of 5,330 (0.09%) | 1.08 | shoulders |
| H | `other`, 0.17 | not attempted | — | — | — | — |

- Sample B is the first real character whose conversion passes every check. The runs had `pose.accept_converted: true`, so its profile became `passed` and the default gate accepted it without `--allow-unknown-pose`. With the setting at its default (off) a converted asset stays `needs_review` until someone has looked at it.
- Sample D's worst edge is in the hair: 2 of its 13,736 edges, one weighted to an arm bone. The shirt is the mesh that actually folds, with a worst edge of 1.88. The worst edge alone does not tell these apart, which is why the distribution is now recorded.
- Sample C rests between the T-pose and A-pose ranges, and sample H has its arms at different angles. Conversion from such poses was not implemented at the time, so they could only be assembled with the diagnostic override.
- Of the six T-pose characters, one converts within the limit of 1.5. In the other five the edges over the limit are 0.09% to 0.24% of all edges and sit where an arm meets the torso.
- Surface area changed by less than 1% in every mesh. Enclosed volume changed by up to 21% (sample D's body), but that mesh is open, so the figure is not a measure of volume loss.

## Assembly, validation, export

Every sample except B was assembled only with `--allow-unknown-pose`, and all were exported only with `--allow-unvalidated`. Every part was given the category `body` by one catch-all rule, so `categories` needs review wherever there is more than one part.

| Sample | Parts | `assemble` | `validate` | Bend test: worst edge | Edges over 4 | Open boundary edges |
|---|---|---|---|---|---|---|
| A | 1 | ok (override) | `needs_review` | 17.91, shoulder | 1 of 24,023 | 1,302, all in the source mesh |
| B | 2 | ok | `needs_review` | 6.28, shoulder | 5 of 44,085 | 0 |
| C | 1 | ok (override) | `needs_review` | 8.20, finger | 6 of 50,192 | 276, all in the source mesh |
| D | 6 | ok (override) | `needs_review` | 17.51, head | 6 of 29,348 | 7,413 in four parts, all in the source mesh |
| E | 7 | ok (override) | `needs_review` | 7.58, thigh | 16 of 7,263 | 3,266 in four parts from the source mesh; one part changed (below) |
| F | 4 | ok (override) | `needs_review` | 13.36, finger | 34 of 19,709 | 858 in three parts, all in the source mesh |
| G | 1 | ok (override) | `needs_review` (seams only) | 3.21, finger | 0 of 8,296 | 222, all in the source mesh |
| H | 1 | ok (override) | `needs_review` | 8.88, shoulder | 13 of 28,590 | 2,374, all in the source mesh |

- In seven of eight samples the bend test is tripped by a handful of edges out of thousands, while 99% of edges change by a factor of 1.26 or less, except in the one mesh of sample E that holds its worst edge (1.65). Whether those few edges are damage or tight joints has not been judged by eye.
- No open edge came from a material split, and 26 of 27 assembled meshes have exactly as many open edges as their part had when extracted. The exception is sample E's shoes: 6 open edges when extracted, 10 in the assembled file, and 2 non-manifold edges that were not there. Its 2,852 quads and 790 triangles should make 6,494 triangles; the GLB part file holds 6,492. Two triangles were lost on the way through GLB, which leaves four more open edges and two non-manifold ones. The cause was found afterwards: triangulated for GLB, two triangles of the mesh are the same as another triangle, as happens when a triangle lies on three corners of a quad, and Blender's glTF importer removes repeated triangles when it reads the file; the GLB file holds all 6,494. The generated test asset `humanoid_a_folded` has such a face and loses it the same way. A first guess recorded here, zero-area triangles, was wrong. Parts and assemblies are now `.blend` files by default and every part file is read again at extraction ([Extraction](EXTRACTION.md#part-file-format)). Run again that way, sample E's shoes keep their 3,642 polygons and 6 open edges, and for all eight samples the source, the converted copy, the parts, the assembled file and the combined FBX hold the same triangles, open and non-manifold edges, and — from the converted copy on — the same vertex positions, surface area, weight per bone and joint positions (`tests/test_blender_mesh_preservation.py` with `MODULARCHARACTER_SAMPLES`). The numbers in the table above are from the GLB runs.
- Parts intersect in samples B (9,422 face pairs: a joint mesh inside a surface mesh), D (363: body and eyelashes) and F (227 in two pairs).
- Export read-back passed for every file. Base colour and normal textures are connected in the FBX files. Specular, glossiness and emission textures are written to `textures/`; those the FBX files do not connect are listed in the manifest.

Front, side and back pictures of the source, the A-pose asset, the assembled file and the exported FBX were made with `tools/render_views.py` and compared by eye: same proportions, textures present, arms lowered in the A-pose files. That is a spot check by one reader, not a quality verdict.

The review file of sample A's conversion, drawn with its colours, shows the edges over the limit in both armpits and nowhere else. The single edge over the bend limit in sample A does not show in a picture: it lies under the shoulder armour.

## Skeleton identity

Sample B's file was imported into Blender and saved again as FBX and as GLB, and both copies were run through the pipeline.

| Compared with sample B | Largest bone offset | Quantized values that differ | Gate |
|---|---|---|---|
| B saved again as FBX | 0.000001 | 0 of 780 | accepted |
| B saved again as GLB | 0.000007 | 2 of 780 | **rejected**, `bind_pose_mismatch` |
| A (same bone names, other character) | 0.071 | 439 of 780 | rejected |
| C (same bone names, other character) | 0.325 | 683 of 780 | rejected |
| D (other bone names) | — | — | rejected, `skeleton_structure_mismatch` |

- The gate rejects the same rig when it comes from a GLB copy, over a difference four orders of magnitude smaller than the difference between two characters. This confirms the weakness recorded in KI-20. The gate is unchanged: it still requires equal fingerprints.
- Samples A, B and C share a structural fingerprint and differ in bind pose, as they should: same bones, different proportions.

## Skeleton identity with fingerprint v2

Run on 2026-12-22 with Blender 5.3.0 (issue #7). Three rigs, g1 and g3 (Mixamo, 65 and 52 bones) and a 3ds Max biped (80 bones), all stored at armature scale 0.01, were imported and written again by Blender: as `.blend`, as GLB, as FBX, and with the armature's scale applied (armature at 1, bones in metres, the same size in the scene) as `.blend` and FBX. Each copy was inspected and compared with its source. Distances are shares of the skeleton's height.

| Copy | Same bind-pose fingerprint | Largest origin offset | Largest axis difference | Gate |
|---|---|---|---|---|
| `.blend` | yes, all three | 0 | 0 | same skeleton |
| GLB | no, all three | 0.0000052 to 0.0000085 | 0.0001 | same skeleton, within tolerance |
| FBX | no, all three | 0.0000006 to 0.0000007 | up to 0.0001 | same skeleton, within tolerance |
| Scale applied | no, all three | 0.0000006 to 0.0000337 | up to 0.000085 | same skeleton, within tolerance |
| FBX at 100 times the size | no | 58 to 100 | — | another skeleton |

Under v1, which compared fingerprints only, all three scale-applied copies and two of the three GLB copies would have been rejected; the FBX copies and g3's GLB copy passed. The v2 fingerprint differs for more copies than v1's did: unit-length axes are hashed a hundred times finer than v1 hashed the axes of an armature at 0.01. What accepts them is the comparison within tolerance, not the hash.

Six Mixamo characters and X Bot were compared with each other and with g1 to g3 on the bones they share. Castle Guard 01 and 02 have the same bones and hierarchy and differ by 0.052 of the height, the closest pair of different characters; the others by 0.07 to 2.2. g1, g2 and g3 are one rig (0 apart on their common bones), and g1 and g2 have the same bones too, so they are one skeleton. A tolerance of 0.0001 of the height leaves a factor of three over the largest offset of a copy and of 500 under the closest different character.


Run on 2026-12-21 with Blender 5.3.0: g1, g2 and g3 (one mesh of 125,336 vertices each on a 65-bone Mixamo rig, the same character with small differences) and Eleanor (8 meshes, 169,766 vertices, 57 bones, Biped names).

The first classifier misread both rigs. In g1 it took the clavicle for the upper arm and reported an elbow bent by 38.6 degrees; in Eleanor it found no arms. With `rest-pose-v2`:

| Character | Classified | Arms below horizontal | Result |
|---|---|---|---|
| Eleanor | `a_pose`, 1.0 | 50.6 degrees | passed, no conversion |
| g1, g2, g3 | `other` | 15.4 and 15.8 degrees | converted to 45.0 and 44.9; `needs_review` |

- **g1 is a judged case of real damage.** The worst edge changes by a factor of 33.10, and 2,850 of 270,079 edges (1.06%) are over 1.5, most of them a centimetre or longer. In pictures the arms, body and armour look right and the sides of the cape are folded up and torn: the auto-rigger gave the cape weights on arm, hip and foot bones together. The limit of 1.5 was right to stop it. The earlier samples, whose exceedances were not judged, had 0.09% to 0.24% over the limit.
- Only g1 was looked at in pictures; g2 and g3 have the same numbers.

With `pose.repair_stray_weights` on, 6,513 of g1's 125,336 vertices lose arm or leg weight and the cape keeps its shape in pictures:

| g1 | Weights as they were | Repaired |
|---|---|---|
| Worst edge in the conversion | 33.10 | 5.36 |
| Edges over 1.5 | 2,850 (1.06%) | 554 (0.21%) |

What is left lies in the armpits and where the cape touches the upper arm. The owner looked at the picture and accepted these as normal folds.

Turning single bones of the converted character by 30 degrees shows why the legs are included. Edges that change by more than a factor of 4:

| Bone | Arm weight removed only | Arm and leg weight removed |
|---|---|---|
| Left upper leg | 433 | 163 |
| Right upper leg | 364 | 158 |
| Left foot | 227 | 1 |

A first version of the repair scaled up whatever weight was left. That turned 8% of head weight in a corner of the cape into 100%, and turning the head pulled the corner out; the bend test below found it. A vertex left with less than half of its weight now follows its neighbours.

Stray groups on the other rigs with recognized limbs (Eleanor, a HIT2 swordswoman, a witch): none that the rule would change.

## Calibration of the deformation limits

Largest change of an edge's length as a fraction of the skeleton's height, among edges that change by more than a factor of 1.5, and the largest factor:

| Character | Pose | Largest change | Largest factor | Judged |
|---|---|---|---|---|
| Eleanor | arms turned 30 or 45 degrees; each of 56 bones 30 degrees | 0.016 | 19.5 | sound |
| HIT2 swordswoman | the same, 115 bones | 0.016 | 31 | sound |
| Witch | the same, 73 bones | 0.022 | more than 10,000 | sound |
| g1, g2, g3, weights repaired | converted to A-pose | 0.026, 0.026, 0.028 | 5.4 | accepted by eye (g1) |
| g1, weights as they were | converted to A-pose | **0.138** | 33 | torn by eye |

Farther than 0.25 of the height from the turned joint, no edge of the three sound characters changes by more than 0.0075; in the torn cape 1,908 do.

Damage made on purpose, forearm weight given to vertices beside the hip of these characters and the arms turned 30 degrees:

| Damage | Largest change | Caught by |
|---|---|---|
| One vertex, half its weight | 0.060 to 0.083 | length |
| A patch, 30% of its weight | 0.035 to 0.058 | length |
| A patch, 10% | 0.008 to 0.017 | change far from the joint |
| A wide smooth blend, up to 50% | 0.005 to 0.017 | change far from the joint; on Eleanor's dense mesh only the share of edges, 0.83% |
| The same, up to 20% | as undamaged | not caught; no edge changes by a factor of 1.5 |

The share is limited to 0.5% because long hair on the swordswoman reaches 0.30%.

With these limits, through the commands: g1 to g3 convert and pass with repaired weights, g1 without the repair is refused, and the bend test passes Eleanor and the swordswoman. It still holds g1 to g3 for review, rightly: when the spine bends, the upper cape follows the back and the lower cape the hips and legs, and the cloth between them tears by 0.15 to 0.17. That needs bones for the cape; see the next section. The witch was measured, not run through the commands: she has an unskinned part.

## The limits on seven more characters

Run on 2026-12-22 with Blender 5.3.0 (issue #8): six Mixamo characters downloaded from Mixamo (Castle Guard 01 and 02, Peasant Girl, Peasant Man, Pirate, Prisoner) and X Bot, none of them used to set the limits. All rest in T-pose; each went through `extract` with `pose.accept_converted: true`, then `plan`, `assemble` and `validate`, with the default limits. Every review file was drawn and looked at; so were the conversions that passed.

| Character | Edges | Conversion | Bend test | Judged by eye |
|---|---|---|---|---|
| Castle Guard 01 | 4,729 | torn: 7 edges, 0.045 | passed | **sound**: an armpit fold between breastplate and shoulder plate; the edges shrink by a factor of 10 to 12, from 0.05 to 0.005 of the height |
| Castle Guard 02 | 4,650 | passed | torn: a thigh, 1 edge, 0.033 | damaged: the tabard between the legs stretches with the raised thigh |
| Peasant Girl | 5,330 | passed | torn: a thigh, 1 edge, 0.044, and 3 far | damaged: the long skirt follows the leg, its hem tears and the boots come through |
| Peasant Man | — | passed | passed | sound |
| Pirate | 35,924 | torn: 2 edges, 0.074 | torn: a shoulder, 2 edges, 0.052 | damaged: the side of the cape follows the arm and is dragged down with it, as on g1 |
| Prisoner | — | passed | passed | converted as its weights say; the source is lopsided (below) |
| X Bot | — | passed | passed | sound |

All seven end `needs_review` in validation for other reasons: open edges in the source mesh (six), and X Bot's two meshes cutting into each other in 9,431 face pairs (its joints lie inside its surface, as in sample B).

- Four of the five meshes held for review are damaged, and no conversion that passed was. The one false alarm is a mesh of 4,700 edges whose median edge is 0.025 of the height, eight times longer than on Pirate: a fold that shrinks a long edge by a factor of ten changes its length by more than a dense mesh's edges can. Damage changes length in both directions too (Pirate's cape edges shrink by 1.6), so shrinking is not the sign. One case does not set a rule; the limits are unchanged.
- Prisoner's right arm mesh ends 0.46 from the middle while its hand bone is at 0.74, and the mesh has no vertex group for that hand. The conversion turned both upper arms by 45 degrees as asked and passed; the arms look different because the mesh does. Nothing checks a mesh against its skeleton (KI-18).
- The skirt, tabard and cape held for review are what `pose.skirt_bones` and `pose.cape_bones` are for; those runs had both off.

## The compound poses on real characters

Run on 2026-12-28 with Blender 5.3.0 (issue #8), to decide whether the [compound poses](VALIDATION.md#compound-poses) should be judged. Twenty-two characters: the seven above, g1 to g3, the three that went through to an export (Eleanor, Eidos, girl2), the HIT2 swordswoman and eight game rigs not measured before. The game rigs were measured as they are in their files, back in their rest pose. Pictures of fourteen of them in all four poses were looked at by the assistant, not by the project owner; g1 to g3, Eleanor, Eidos and girl2 are as judged before. Largest change of an edge's length as a share of the height, over all meshes:

| Character | Bend test | Arms raised | Arms forward | Crouch | Spine twist | By eye |
|---|---|---|---|---|---|---|
| girl2 | 0.017 | 0.006 | 0.004 | 0.011 | 0.003 | sound |
| Eleanor | 0.016 | 0.020 | 0.009 | 0.019 | 0.012 | sound |
| Eidos | 0.025 | 0.020 | 0.023 | 0.024 | 0.005 | sound |
| HIT2 swordswoman | 0.014 | 0.021 | 0.019 | 0.013 | 0.006 | sound |
| Game rig A | 0.012 | 0.012 | 0.013 | 0.016 | 0.005 | sound |
| Prisoner | 0.012 | 0.012 | 0.012 | 0.018 | 0 | sound |
| X Bot | 0.010 | 0 | 0 | 0 | 0 | sound; separate rigid shells |
| Castle Guard 01 | 0.025 | **0.052** | **0.049** | **0.050** | 0.018 | sound: armpits, and the back of the tabard drawn smoothly over the seat |
| Peasant Man | 0.026 | **0.032** | **0.034** | 0.029 | 0.005 | sound: armpits |
| Castle Guard 02 | **0.033** | **0.042** | **0.034** | **0.054** | 0.017 | tabard, as in the bend test; its armpits are as sound as those of 01 |
| Peasant Girl | **0.044** | 0.011 | 0.008 | **0.080** | 0 | skirt, as in the bend test |
| Pirate | **0.052** | **0.083** | **0.037** | **0.044** | 0.008 | cape dragged by the arm, as in the bend test |
| g1, g2, g3 (weights as they were) | **0.25 to 0.28** | **0.08 to 0.09** | **0.19 to 0.21** | **0.33 to 0.36** | **0.21 to 0.24** | cape torn, as in the bend test |
| Game rig B | 0.018, torn far away | 0.011 | 0.011 | **0.056** | 0.005 | four edges at the front of the skirt, folded in |
| Game rig C | **0.047** | 0.015 | 0.010 | **0.051** | 0.003 | the low crotch of wide trousers, pulled between the knees |
| Game rig D | 0.028, torn far away | **0.044** | **0.039** | **0.040** | 0.007 | a few edges of the fur cloak and in the cuffs of the boots |
| Game rig E | 0.012, torn far away | 0.025 | 0.030 | 0.027 | 0.007 | sound |
| Game rig F | 0.025 | 0.017 | 0.017 | 0.014 | 0.007 | sound |
| Game rig G | 0.012 | 0.014 | 0.017 | 0.008 | 0.004 | no picture |
| Game rig H, head and hands only | 0.004 | 0 | 0 | 0 | 0 | no picture |

Bold is over the limit of 0.03. The arms or legs of game rigs D to H were not found at first; the last five rows were added once they were ([rest-pose-v5](POSE_CLASSIFICATION.md)).

- **The compound poses stay unjudged.** With the limits of the bend test they would hold eleven of these twenty-two. Nine of the eleven are held by the bend test already; the two they would add, Castle Guard 01 and Peasant Man, are sound. No character was found damaged by them alone. A limit high enough to leave the sound ones alone (0.055) finds only what the bend test finds.
- **The limit of 0.03 stays.** In the bend test every mesh judged sound is at 0.026 or below and the least damaged one at 0.033.
- Characters with chains of skirt or cape bones are held when one chain is turned alone (game rig B by 6 bones, two others by 3 and 14). No animation does that; it costs a look at the picture.

### Faults found on the way

| Finding | Now |
|---|---|
| On four of five biped game rigs a compound pose turned another bone than its name says: a twist or knee bone at the same place as the calf, sleeve bones for the forearm, skirt chains for the thighs. On game rig C it left the feet behind and showed 0.123 on a sound character | The bone that carries the hand or foot is turned, and the legs are the pair that reaches lowest ([rest-pose-v4](POSE_CLASSIFICATION.md)). The table above is measured with this |
| On one rig a pair of weapons at the belt was raised as arms | The arms are found; where they are not, there are no poses, with the reason |
| No arms or legs were found on four of nine game rigs, and the wrong arms on a fifth: weapon bones in one hand, a hip bone in the place of the thigh, and a height made too large by far bones. Their pose was `unknown`, or `other` for the wrong reason | All five are read: four A-poses at 48.6 to 60.4 degrees, two of them (0.73) for a person to look at, and one with its arms along the body. The other rigs keep their verdict |
| Two rigs face the other way, so a crouch would have bent the knees backwards | Forward is where the toes point |
| On two rigs a point for gunfire hangs 22 metres under the floor. Their height came out as 24 metres, so the largest change was 0.001 and no tear could have been found, in validation or conversion. On two others weapons made the height 1.1 and 1.9 times too large | Bones far from the body that have nothing to do with the mesh [do not count](VALIDATION.md#folds-and-tears). The height is the same as before on the sixteen others compared |

### Long edges

Castle Guard 01 and 02 and Peasant Man have a median edge of 0.020 to 0.025 of the height; all others 0.013 or less. A rule that lets coarse meshes change more was looked for and not found:

| | Change | Factor | Change against the median edge | Distance from the joint | Judged |
|---|---|---|---|---|---|
| Castle Guard 01, conversion | 0.045 | 10 to 12 | 1.8 | not recorded | sound |
| Castle Guard 01, arms raised | 0.052 | 11.8 | 2.1 | 0.10 | sound |
| Castle Guard 02, bend test | 0.033 | 4.4 | 1.3 | 0.09 | damaged |

The sound fold is the larger one in each figure that could tell them apart, so any allowance for long edges that passes it passes the damage too. The finding now says that the mesh is coarse and that the picture has to decide; the verdict stays `needs_review`.

## Cape bones on g1 to g3

With `pose.cape_bones` on as well, 20 bones are added under the upper spine and 16,721 vertices follow them (18,234 on g3). Largest change of length when a bone turns 30 degrees, on g1:

| Bone | Without cape bones | With |
|---|---|---|
| Upper spine | 0.151, torn | 0.018, passed |
| Middle spine | 0.136, torn | 0.014, passed |
| All chains together at the top | — | 0.044, torn at the crease under the shoulders |

In pictures of a step with the back bent, the cape stays one sheet. No cape was found on Eleanor, the witch or the swordswoman, who have none.

What tore after that was the armoured skirt when a thigh turned (0.09 to 0.11), the armpits when an arm turned another 30 degrees (0.05 to 0.06), and the crease under the shoulders.

## Skirt bones and cuts on g1 to g3

The skirt's lining and the trousers are one surface on this mesh, and so are the cape's sides and the sleeves. With `pose.skirt_bones` on as well, 24 bones are added under the hips, 35,057 vertices of g1 follow them, and the mesh is cut along 671 edges at the skirt and 176 at the cape.

Bones that tear the mesh when turned 30 degrees:

| | Cape bones | Cape and skirt bones, cut free |
|---|---|---|
| g1 | 10 | 1: the left thigh, 5 edges, 0.028 |
| g3 | 12 | 4, each with 1 to 3 edges, at most 0.031 |

The armpits and shoulders needed nothing of their own: what tore there was the cape fused to the sleeve. On g3 a first version took cloth between the legs for skirt. Beside the body's axis neighbouring vertices then followed different chains, and edges stretched by 0.16 in a run; what lies within half the outline now stays with the legs. Skirt bones without the cut made the thighs worse, 0.18, because the trousers were then pulled between leg and skirt.

The three still end `needs_review`, for these few edges, for open edges in the source mesh and for weights that do not add up to 1. No skirt was found on Eleanor, the witch or the swordswoman, whose skirt has bones already.

Freeing the legs (`skirt-chains-v3`) changed 303 vertices of g1 and 131 of g3 and left the numbers above as they were or a little better: no bone tears g1 any more. A first version that freed every mixed vertex near a leg made the left thigh worse on both, 0.05, where cloth between the legs ran on into the patch.

## Skirt bones on an open coat

`Eleanor2` is a character in a generated pirate outfit (TRELLIS.2, 190,117 vertices, coat, trousers, boots and belts in one surface) on a 3ds Max biped rig, in A-pose already. The coat was skinned half to the thighs and half to the pelvis. The opening was found at 61 degrees to either side; 60,475 vertices follow 24 new bones, 171 edges were cut, and 2,847 vertices of boots and trousers that had 8 to 17% of their weight on the pelvis were given back to the legs. Before that the boots' cuffs came out as spikes in a crouch.

It ends `needs_review`: the collar, sleeves and neck of the source tear when the neck turns (119 edges, 0.055), hair and body intersect the outfit, and the meshes have open edges. None of that is in the coat.

## Textures of g1 to g3

The three FBX files name their textures by one absolute path in the output folder of the generator. Another character was generated into that folder a day later, so every picture of them showed the wrong textures. Of twelve generated files still on disk one has g1's UV coordinates, triangle for triangle; its textures were put beside the FBX files with a [texture list](EXTRACTION.md#textures-that-the-asset-names-wrongly). In Blender and rendered in Unreal 5.9 the character now looks as it was generated.

## The baseline tolerances on six characters

Run on 2026-12-24 with Blender 4.5.18 (issue #8): the six real characters at hand, all resting in T-pose, each through `run` with `pose.accept_converted: true` and one category rule, once with part and assembly files as `.blend` and once as FBX. The question was how far the figures of an assembly lie from the baseline of its asset when nothing changed but the file a part went through, since that is what the two tolerances have to clear: `intersection_growth_tolerance` (0.01) and the tolerance for two open edges being at the same place (0.0001 of the height of the parts).

| Character | Parts | Open edges | Largest offset of an edge | Tolerance | Crossing pairs | Validation |
|---|---|---|---|---|---|---|
| 1 | 7 | 3,272 | 0.00000086 | 0.000378 | 7, all as before the conversion | review: a thigh tears 5 edges |
| 2 | 4 | 858 | 0.00000087 | 0.000180 | 4, one added to by the conversion | review: that crossing |
| 3 | 1 | 222 | 0.00000083 | 0.000203 | — | review: a thigh tears 1 edge |
| 4 | 1 | 2,374 | 0.00000083 | 0.0000165 | — | passed |
| 5 (as one part) | 1 | 1,302 | 0.00000083 | 0.000175 | — | review: 8 open edges at folds |
| 6 (X Bot) | 2 | 0 | — | 0.000181 | 1, added to by the conversion | review: that crossing |

- **Open edges.** All 8,028 open edges lie where the asset has one before its pose was converted, in both formats; none was unmatched or missing. The offset is the rounding of a file, about 0.0000008 whatever the size of the character, so the tolerance is 20 to 450 times above it. It is a share of the height, and character 4 is 0.165 high in its units: a much smaller character would fall under the rounding, and its edges would then go to review, not pass. The tolerance stays; what it lacks is a case that should not match and is close.
- **Crossings against the baseline.** 12 crossing pairs in two formats: in 23 of 24 comparisons the assembly has the figures of the baseline exactly. The one exception is the smallest crossing (27 to 30 face pairs at a head, area 0.0002): as FBX the baseline has 29 pairs and the assembly 27, with areas 2 and 8 % smaller. Nothing grew, so the tolerance was never used and stays at 0.01. A share is a weak measure for a crossing of a few faces, where one face is several percent; no crossing grew, so there is nothing yet to set an absolute floor from.
- **What a conversion added.** Of the 12 pairs 10 are as before the conversion (8 with nothing added, 2 with 1 to 4 faces on a side and at most 1 % of the crossing area) and pass. Two are reviewed: character 2's smallest crossing, to which lowering the arms added 3 and 4 faces, 15 and 30 % of its area, and X Bot's two meshes, 210 and 30 faces. Whether these two are visible was not judged.
- **Validation.** One of six passes every check. Before open edges were compared by place none could: five of the six have open edges, all their own. Character 5 has 30 edges where more than two faces meet, and 8 of its open edges end at one; such edges are held for review, and it is the only one of the six that has any. The two tears are the bend test's (character 3 has the figures of Peasant Girl above, judged damaged there); they were not looked at again.

Not done: other tools' files, characters in other poses, a judgement by eye of the two crossings held for review.

## Parts of different characters on one skeleton

Run on 2026-12-24 with Blender 4.5.18, for the first item of the roadmap's Stage 2: the six characters of the section above, numbered as there, and a copy of character 6 (X Bot) saved as GLB. The question was what the pipeline as it is does when parts of different real characters are asked for on one skeleton. **Answer: nothing is combined. The gate rejects every pair of different characters, so no part of one real character was put on the skeleton of another, and what such a combination looks like or measures was not found out.** What follows is where each combination stopped, what the skeletons differ by, and, from the same character taken through two files, what the stages after the gate do with parts of two assets.

How it was run: each file through `extract` with `pose.accept_converted: true`, as in the calibration above, so every pose profile passed by that setting and no person looked at a conversion; all six rest in T-pose and were converted to A-pose. Parts were chosen by hand with `plan <workspace> <workspace> --target <workspace> --part <part ID>`, then `assemble`, `validate` and `export` on that plan, each as far as it went. Categories came from name rules written for this run by the AI model that ran it, from object names, bounds and texture names; no person confirmed them. Wherever a review stood in the way, a development approval was entered (`--kind development --reviewer scratch-check`) to see how far the path goes. **Those are no sign-off: nobody looked, and every figure below that rests on one says so.** No threshold or gate was loosened. Unreal Engine was not run: what it does with any of these files is unverified.

### The skeletons

| Characters | Deform bones | Same bones and hierarchy | Height, lowest to highest joint |
|---|---|---|---|
| 1 and 2 | 67 | with each other | 3.687 and 1.777 |
| 5 and 6 | 65 | with each other | 1.759 and 1.820 |
| 3 | 69 | with none: two ribbon bones the others lack | 2.011 |
| 4 | 69 | with none: two sleeve bones the others lack | 0.162 |

Every part of each character was planned against the skeleton of every other, with the default policy: 30 ordered pairs of different characters, all `rejected`.

| Pairs | Reason codes | What the plan records |
|---|---|---|
| 1 with 2, both ways | `bind_pose_mismatch` | bone origins up to 1.9415 scene units apart (0.53 of the height of character 1, 1.09 of character 2), unit axes up to 0.299 apart |
| 5 with 6, both ways | `bind_pose_mismatch` | origins up to 0.0710 apart (0.039 and 0.040 of the height), axes up to 0.301 |
| the other 26 | `skeleton_structure_mismatch`, `bind_pose_mismatch` | no distance: with other bones nothing is compared |
| 6 with its GLB copy, both ways | none, `planned` | fingerprints differ, origins 0.000008 apart, axes 0: the same bind pose within tolerance |

- The tolerance is 0.0001 of the height for origins and 0.001 for axes. The closest pair of different characters is 390 times over the first and 300 times over the second.
- **Size is not normalized.** The six stand 0.162 to 3.687 scene units high, every part record has `unit_scale` 1.0, and `unit_scale_mismatch` was never given. Character 1 is twice the size of character 2 and that shows only inside `bind_pose_mismatch`.
- Not a figure of the pipeline, computed from the skeleton profiles for this page: with one skeleton scaled to the height of the other and stood on the same ground, the farthest joint is 0.039 of the height away for 1 and 2 and 0.053 for 5 and 6 (0.027 to 0.095 over all pairs, on the bones they share). The distance from a joint to its parent, as a share of the height, differs by factors of 0.61 to 1.26 between 1 and 2 and of 0.65 to 1.87 between 5 and 6. The characters differ in proportion, not only in size; a scale factor would not make them one skeleton.

### Combinations of different characters

| | Asked for | `plan` | Stopped by |
|---|---|---|---|
| a | body, eyes, eyelashes and hair of 1 with the outfit of 2, on the skeleton of 1 | `rejected`, 4 of 5 accepted | the outfit: `bind_pose_mismatch` (1.9415, 0.299) |
| a, the other way | body, eyes and eyelashes of 2 with top, bottom and shoes of 1, on the skeleton of 2 | `rejected`, 3 of 6 | the three garments: `bind_pose_mismatch` |
| b | body of 6 with the clothing cut out of 5 by shell labels, on the skeleton of 6 | `rejected`, 1 of 2 | the clothing: `bind_pose_mismatch`, `segmentation_needs_review`; with a development approval of the segmentation, `bind_pose_mismatch` (0.0710, 0.301) alone |
| b, the other way | body cut out of 5 with the joints mesh of 6, on the skeleton of 5 | `rejected`, 0 of 2, then 1 of 2 | the joints: `bind_pose_mismatch`; the body: `segmentation_needs_review` until the development approval |
| c | top, bottom and shoes of 1 with the one mesh of 3, on the skeleton of 1 | `rejected`, 3 of 4 | the mesh of 3: `skeleton_structure_mismatch`, `bind_pose_mismatch` |
| `run` with the files of 1 and 2 | all 11 parts on the skeleton of 1 | `failed` at `plan`, 7 of 11 | the four parts of 2: `bind_pose_mismatch` |

- On each of these plans `assemble`, `validate` and `export` were tried and refused before Blender started (exit code 2: "only a planned assembly can be assembled", "Only an assembled plan can be validated", "Only an assembled plan can be exported"). So there are no intersections, seams, pose deformation, bone influences or skeleton notes for a combination of different characters.
- As a diagnostic apart from the results: combination a planned with `--allow-unknown-pose` is rejected the same way. The override lifts the pose requirement, not the skeleton comparison, and nothing lifts that.
- What a person is told: `plan` prints the reason code. The distances are in the plan file only, in scene units, and for a structure mismatch the plan does not say which bones differ. `run` ends `failed` and names no next step.

### The same character from two assets

Since no pair of characters passes the gate, the stages after it were run on parts of two assets that are one character. These show how those stages treat parts of different assets. They say nothing about fit.

| | Parts | Gate | `validate` | `export` |
|---|---|---|---|---|
| 6, one asset | body and joints from the FBX | `planned` | `needs_review`: `intersections`, 9,429 face pairs, as when extracted, but the pose conversion added to it | refused |
| 6, two files | body from the FBX, joints from the GLB copy | `planned`; the joints by tolerance, 0.000008 | `needs_review`: `intersections`, 9,431 face pairs, no baseline | refused; written with a development approval of `intersections` |
| 6, `run` with both files | both bodies and both joints meshes | `planned`, 4 of 4 | `needs_review`: `categories` (2 bodies), `intersections` on all six pairs | not run; `categories` cannot be approved |
| 5, one asset | body and clothing cut by shell labels | `planned` on a development approval of the segmentation | `needs_review`: `seams` only (8 open edges at folds); `intersections` passed, 587 face pairs as before the conversion | refused |
| 5, two assets | that body, and the clothing cut the same way out of a copy with other material numbers (`run --refine-material`, an asset of its own) | `rejected` until the copy's segmentation had a development approval of its own, then `planned` | `needs_review`: `seams` as above, and `intersections`: the same 587 face pairs, no baseline | refused; written with development approvals of `intersections` and `seams` |
| 5, the same surface twice | the whole character as one part, and the clothing cut out of it | `planned` | `needs_review`: `intersections`, 12,226 face pairs, no baseline; `seams` on both | refused |

The figures of the two rows that reached an export, both on development approvals only:

| | 6, two files | 5, two assets |
|---|---|---|
| Crossing | 5,210 faces of the joints, 20.2 % of their area, reaching 0.0368 (2.04 % of the height); 3,572 faces of the body, 10.8 %, reaching 0.0494 (2.73 %) | 244 faces of the body, 31.8 %, reaching 0.0502 (2.86 %); 282 faces of the clothing, 4.1 %, reaching 0.0351 (2.00 %) |
| Open edges | none | 426 and 876, all where the asset has them (largest offset 0.00000083, tolerance 0.000175); 8 of the clothing's at folds |
| Bend test | passed; worst edge 6.28 at a shoulder, largest change 0.0099 of the height | passed; worst edge 3.02 at the upper spine, largest change 0.0190 |
| Compound poses, not judged | crossing 9,381 to 9,584 face pairs (9,431 at rest); no mesh torn | crossing 593 to 733 (587 at rest); the body counts as torn in the crouch, 0.0301 against 0.03 |
| Bones on a vertex, weights under 1/255 | 3 at most; 24 | 4 at most; 4 and 56 |
| Skeleton | one root, armature scale 0.01, no note | the same |
| Other checks | `structure`, `weight_integrity`, `materials`, `categories`, `pose_profiles` passed | the same |
| Export | `validated: false`, 1 development approval; the files were read back | `validated: false`, 4 development approvals (two segmentations, `intersections`, `seams`); three textures written once for both parts |

- **Between assets every crossing is reviewed.** Character 5's body and clothing cross in 587 face pairs. From one asset that is the crossing the asset had before its pose was converted, and passes. With the clothing from the copy it is the same 587 pairs with the same areas and reach, and needs review, because a baseline is of one asset. For character 6 the two-file crossing has the figures of the one-asset crossing to within 2 faces.
- **Approvals are per asset and per assembled file.** The two-asset row of character 5 needed four: a segmentation approval in each asset's folder, and two of validation checks that hold for that one assembled file. Another combination of the same two parts with a third would need its own.
- **The same thing twice is not noticed as such.** Two bodies are a category finding, which cannot be approved. Two joints meshes, both `accessory`, are not a finding. The whole character with its own clothing again passes `categories` (one `body`, one `clothing`). The only trace is in `intersections`: coincident surfaces cross in 18 to 58 % of their area, and the mesh that is there twice reaches 0 to 0.000003 from its copy; nothing reads that as a duplicate.
- A workspace given twice to `plan`, and labels given to a `run` of two files, are refused as bad input (exit code 2).

### On generated assets: equal names, and a garment that is too large

The real pairs could not show what happens to equal names with different content, so the repository's generated humanoid with textures was copied once: the box 1.3 times larger and named as an outfit, material and images of the same names in other colours. Both passed the gate natively (A-pose, one skeleton).

- Materials and images are kept apart: `Skin` and `Skin.001`, `T_Skin_Color.png` and `T_Skin_Color_02.png`, `T_SkinGloss.png` and `T_SkinGloss_02.png`, four files with four hashes, each material with its own. The name a material gets depends on what else is in the assembly: the outfit's part file holds `Skin.001`. On character 5 the clothing's material is `maria_M1.001` even in the one-asset assembly.
- **Validation passed, every check, and the export is `validated: true`.** The outfit encloses the body without touching it, so nothing crosses, and nothing else measures how a garment sits on a body. A garment 30 % too large is not a finding.

### Pictures

`tools/render_views.py` drew the assembled files and the combined FBX files from the front, the side and the back. The AI model that ran the measurement looked at four sheets: character 5 assembled from one asset and from two, the export of the latter, and the export of character 6 from two files. The two assemblies of character 5 and the export look alike: the whole character, textured, body and clothing in place. Character 6 shows whole, with its joints between the surface pieces. The pictures are unlit, so the other material numbers of the copy do not show. Two parts of character 2 were drawn to see what its object names hold (below). This is an observation by a model, not a person's sign-off; the sheets of the other assemblies were drawn and not looked at.

### What the pipeline lacks for this to be usable

1. **A way to bring a part to another skeleton.** 30 of 30 ordered pairs are rejected, and the closest pair is still 0.027 of the height apart after scaling. This is weight transfer between skeletons ([issue #34](https://github.com/devforgood/ModularCharacter/issues/34)) and Phase 8; `compatible` and `convertible` are never produced.
2. **A common size.** Heights of 0.162 to 3.687 under one `unit_scale`; the gate cannot tell "twice as large" from "another character".
3. **A message a person can act on.** The reason code is printed without the distance, the bones that differ are not named, and `run` gives no next step for a skeleton mismatch.
4. **A measure of fit.** Crossing faces are the only signal, a garment that is too large gives none, and between assets every crossing goes to review whatever its size: nothing tells the 587 pairs a sound character has from a garment made for another body.
5. **Slots and duplicates.** Only more than one `body`, `head` or `hair` is found. Two garments for one place, the same mesh twice, and a part planned together with the mesh it was cut from are not.
6. **Reviews that scale.** Approvals of crossings and open edges are of one assembled file. Bodies times outfits is the number of reviews.
7. **A choice of parts in `run`.** With several files it plans every part of every file, and segmentation or material refinement take one file; every combination here was planned by hand.
8. **Categories that do not rest on names.** Character 2's object names do not say what they hold: the object named as its body is the outfit, the one named as eyelashes is the body, and the one named as clothes is the eyelashes (bounds, vertex counts and texture names; the first two also seen in pictures). A rule on material names matches nothing when parts are extracted by object: the first extraction left its four parts `unknown`.
9. **A body that is whole.** Character 2's body part is a head, a neck and two forearms with hands: there is no torso and there are no legs under its outfit (seen in a picture of the part). On another character's body its outfit might do; its body under another character's clothes would show holes wherever they cover less. Nothing in a part record or a check says what of a body is there.
10. **Material names that stay.** `Skin.001` or `maria_M1.001` depending on the order of assembly; what name Unreal Engine gives the same garment in two characters is unverified.

### Not done

- Import into Unreal Engine of any file written here.
- Any combination of different characters beyond `plan`. Nothing was assembled against the gate.
- A person's review of any conversion, segmentation, crossing or open edge. Every approval was a development stand-in.
- Characters that rest in A-pose as given, rigs from other tools than the one all six come from, rigid parts with anchors.

One defect was found and fixed on the way: `export` printed neither the approvals of validation checks it rested on nor `DEVELOPMENT APPROVAL` when the only development approval was one of those; the manifest had both.

## What the gate says of other skeletons

Run on 2026-12-28 for stage 0 of [Converting a Part to Another Skeleton](CONVERTIBLE.md#11-stages): 39 skeleton profiles of 24 real characters, which earlier runs had left (some hold more than one skeleton, or are there before and after their pose conversion). Every profile was planned against every other, 1,482 ordered pairs, with a stand-in part record; no part file was opened and nothing was assembled.

- **The verdicts are the same as before the change** on all 1,482 pairs, `skeleton_size_mismatch` aside: 4 are accepted (copies of g1 and g2, which are one rig), the others rejected for the same reasons.
- `skeleton_size_mismatch` is given on 1,026 pairs, never alone. The ratios run on without a gap from 1.0 to 1.43 and start again at 2.16, so no figure in the first stretch parts like from unlike: 1.1 is a word for a figure that is given with it. Where units differ the ratio is a hundred and more.
- **Bones under another parent were never named.** The comparison read the parent under the name the inspector uses, and a skeleton profile has another. 52 pairs have such bones and say so now.
- **Heights.** On four game rigs a point for gunfire hangs 22 metres under the floor or a weapon bone 4 metres over the head: 23.9 to 24.3 and 9.2 scene units high counted from all bones, 1.7 to 2.2 and 4.7 without them. The rule validation uses for this, without its knowledge of which bones move the mesh, took the legs off a rig with most of its bones in the face (0.65 instead of 1.66); the gate therefore leaves a far bone out only behind a gap. On two rigs an arrowhead or an effect bone near the body still makes the height up to a tenth larger.

## The first conversions

Run on 2026-12-28 with Blender 5.3.0, for stage 1 of [Converting a Part to Another Skeleton](CONVERTIBLE.md#11-stages). Two castle guards from one library have the same bones in other places. Each is **one mesh, body and clothes together**: no pair of real characters at hand has equal bones and clothes of their own. So one was declared clothing and the other body, which says how the transfer behaves and nothing about how a real garment fits. Poses and conversions were approved as `development`.

| | Guard 1 on guard 2 | Guard 2 on guard 1 |
|---|---|---|
| Scale (heights 2.056 and 2.152) | 1.047 | 0.955 |
| Vertices | 2,410 | 2,374 |
| Distance to the body, as shares of the height: median, 99 %, farthest | 0.007, 0.046, 0.061 | 0.006, 0.030, 0.039 |
| Inside the body | 33.0 % | 44.1 % |
| Nearest to an open rim of the body | 8.8 % | below 5 % |
| Follow the opposite side; go between limb and trunk | 4; 34 | 5; 96 |
| Pieces on one bone that bend now | 9 of 11 | 8 of 8 |
| Single bones whose turn tears the mesh | **12** of 36 | **10** of 34 |
| The same mesh with its author's weights, on its own skeleton | **0** of 36 | **2** of 36 |

- Both end `needs_review` after 3 to 4 seconds, 8 with the comparison and the pictures `convert` makes since. The first was approved, planned, assembled, validated and exported; validation ends `needs_review` on `pose_deformation`, `intersections` and `seams`.
- **The transferred weights are worse than the author's.** Edges that change too much in the compound poses, converted against the same mesh with its author's weights: guard 1 crouching 42 against 9, arms forward 18 against 11, arms raised no more than before; guard 2 crouching 47 against 16, arms forward 34 against 2, arms raised 33 against 10.
- **Seen in a picture**, resting: as the original. With the arms raised and the hips bent: the limbs follow, spikes stand out of the knees and beside the neck, and the shoulder plates bend.
- **The approved crossing is not asked about again.** Guard 1 on guard 2 cross in 4,488 face pairs in the conversion and in the assembly alike, with no growth in area or reach. That assembly needed review for it before; now `intersections` passes on the approval that was there.
- **The garment's openings stay its own.** With its open edges carried over, all 251 of guard 1 lie where they should after the conversion, the assembly and the file round trip (farthest 0.0000013 units off, tolerance 0.00022), and are not asked about. `seams` still needs review for guard 2, the body: 4 of its 279 end at folds.
- **The same in one run.** `run guard2 guard1 --part … --convert …` stopped for the pose of guard 1, then for the conversion, then at validation for `pose_deformation` and `seams`; each approval stood in the next `resume`. The first try lost the approval of the pose: the run had been given a relative output root, `resume` gives an absolute one, and the assets were extracted again. Fixed.
- **Fit tells an oversized garment.** Guard 1 converted once more, 1.3 times larger: half of its vertices lie farther than 0.115 of the height from the body, against 0.007, and 65 % beyond 0.05, against 0.7 %. It crosses the body in fewer places than the right size does (1,355 face pairs), so the crossing says nothing about it.
- g1 and g2 were refused, as they should be: they are on one rig already.
- Not tried: a separate garment, a mesh of more than 2,410 vertices. Imported into [Unreal Engine](UNREAL_VERIFICATION.md#converted-garments) later the same day.

## A garment on a skeleton with other bones

Run on 2026-12-28 with Blender 5.3.0, for stage 2 of [Converting a Part to Another Skeleton](CONVERTIBLE.md#11-stages).

**The draft of a mapping**, on 20 skeletons of 17 structures, from 19 to 487 bones. All eight limb bones were found on each. Bone names, which the draft does not use, served as the answer where two rigs share more than 30 of them:

| | Right |
|---|---|
| 86 ordered pairs of ordinary humanoid rigs: trunk, arms and legs | 1,994 of 2,024 bones (98.5 %) |
| The same pairs: fingers | 1,418 of 1,726 (82 %); wrong mostly where a hand has one finger beside the thumb |
| 20 pairs of game rigs with 219 to 487 bones | between 6 of 41 and 61 of 63 |

No draft of the 374 pairs contradicts the landmarks, and none of the 6 ordered pairs with equal bones is refused by them. **On one game rig the classifier took the bones of the skirt and the sleeves for legs and forearms.** A right mapping onto it is refused, and the message says why that can be.

**One garment**: the stockings and shoes of Eleanor (5,412 vertices, 57 bones, names of one tool) on guard 2 (43 bones, names of another). The draft had a guess for 33 bones, all of them right but the head, which it gave to the neck. The rest, twist bones, fingers, neck and pelvis, was filled in by hand, as a development test and no review.

- 8 seconds; scale 1.389; the median distance to the body is 0.017 of the height, the farthest 0.067; 63 % lie inside the body. No vertex changed sides or went between arm and leg.
- **It cannot be worn like this.** The guard's legs are short for his height, so the garment's knees lie at his thighs: 1,473 vertices went from a leg to the hips, and in a crouch 55 edges change too much against 0 with the author's weights. The pictures show the knees crumple.
- So the mapping does its work, and one scale for a whole garment does not bridge another build. [Fitting the limbs](#fitting-the-limbs) does it better.

## Fitting the limbs

Run on 2026-12-29 with Blender 5.3.0: two garments converted onto guard 2 with `--fit-limbs` and without. A development test; nobody reviewed the results.

| | Stockings of Eleanor, 5,412 vertices | | Outfit of guard 1, 2,410 vertices | |
|---|---|---|---|---|
| | one scale | fitted | one scale | fitted |
| Median distance to the body, shares of the height | 0.0166 | 0.0174 | 0.0069 | 0.0036 |
| Farthest | 0.067 | 0.042 | 0.061 | 0.044 |
| Inside the body | 63 % | 86 % | 33 % | 34 % |
| Vertices that went between limb and trunk | 1,473 | 0 | 34 | 47 |
| Bones that tear it, one by one (author's: 0) | 2 | 0 | 12 | 8 |
| Edges that change too much, arms raised (author's: 0 and 9) | 0 | 0 | 9 | 29 |
| The same, arms forward (0 and 11) | 0 | 0 | 18 | 39 |
| The same, crouch (0 and 9) | 55 | 31 | 42 | 24 |
| Pairs of triangles that cross the body | 1,261 | 581 | 4,488 | 6,560 |

- **On another build it is what was missing.** Thighs became 0.66 and calves 0.59 times as long; knees and ankles lie where the guard's are, and the pictures show stockings around his legs and not behind them. More of them lies inside, because his legs are thicker, which nothing here fits. A crouch still crumples them at the thighs.
- **On nearly the same build it is no clear gain.** The outfit lies twice as near to the body and tears at fewer bones, but more of its edges change too much when the arms move, and it crosses the body more often because it hugs it; the knee guards crumple in a crouch. This is why it is not on by default.
- 16 of the outfit's 9,195 custom normals are up to 0.0035 off, by how Blender stores them.

## A game rig with helper bones, and a character without a rig

Run on 2026-12-27 with Blender 5.3.0 and Unreal Engine 5.9.0. Neither file can be redistributed.

**Eidos**, a `.blend` with 268 bones and 16 meshes. What the first run met, and what became of it:

| Finding | In the file or in the pipeline |
|---|---|
| No legs found, so the pose was `unknown`: a second bone at each knee and one behind each shoulder hid the limbs | pipeline; fixed ([rest-pose-v3](POSE_CLASSIFICATION.md)). Now A-pose at 60.4 degrees, confidence 0.73, which a person has to look at |
| The review picture was white: the scene's own compositor painted over it | pipeline; fixed |
| Every vertex 100 times too far away in Unreal | pipeline; fixed ([the list of bind poses](UNREAL_VERIFICATION.md#the-list-of-bind-poses)) |
| Two root bones, the second one empty | file; `engine_import` fails it. Removed in a copy |
| The right knee guard follows a belly bone where the left one follows the thigh, and tears when the leg bends | file; `pose_deformation` fails it. Put on the thigh in the copy |
| No texture is connected | file; connected by name in the copy |
| 28 edges of the hair end at a fold | file; `seams` needs a person |

The prepared copy goes through to an export of 16 parts that Unreal takes without a finding: largest distance 0.00008 cm. The alpha of the hair has to be connected by hand. The project owner approved the pose and the hair.

**girl2**, an FBX file with five meshes (228,136 vertices) and no armature. `extract` cuts the five parts and says `unrigged`, pose `unknown`; `run` stops at `plan`, because there is no skeleton to assemble on. That is as intended: nothing here makes a rig. The message was not: it asked for the profile file of one of "0 skeleton profiles". It now says that the asset has no skeleton.

The same file was then given a skeleton of 53 bones outside this repository, by a script that knows this model's joints, takes weights from bone heat and turns the mid-step pose into an A-pose (the right hand, a near fist, is the left one's mirror image). With that, all five parts are accepted, the pose passes at once and every check of the validation passes but `seams`: 12 open edges of the hair end at a fold, which the project owner has approved. Exported, Unreal has every vertex in its place at rest, and within 0.064 cm in the bends, about what 8-bit weights cost other characters. The check fails only on two roughness textures read as colour, as on Eleanor.

## Not checked

- Import into Unreal Engine, and animation.
- The angle thresholds of the pose classifier, and the customization limits, against real characters.
- Whether the edges over the limits in samples A to H are visible defects, and those samples under the new limits.
- Customization parameters on these characters, beyond sample A's generated shoulder and hip width (2.21 and 2.56 against a limit of 2.0).
- Splitting a single mesh into head, body and clothing (Phase 3).
