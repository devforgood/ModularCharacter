# Pose Conversion

Turns a rigged asset in T-pose, or with its arms between T-pose and A-pose, into A-pose in a derived copy. It is the rigged route of [pose normalization](POSE_NORMALIZATION.md) for one case: the arms at another angle, everything else already in place. The source file is never changed.

Implemented in `scripts/blender_pose_convert.py` and `src/modularcharacter/core/pose/profile.py`.

## When it runs

`pose` and `extract` convert an asset when all of these hold:

- [pose classification](POSE_CLASSIFICATION.md) finds it `convertible`, which requires a fully rigged humanoid with one skeleton: it is `t_pose`, or it is `other` with straight arms that point outward, each from `pose.t_pose_max_angle` (15°) above horizontal to `pose.a_pose_max_angle` (65°) below. The two arms may differ; each is turned by its own amount;
- `pose.convert` is on (the default).

Assets with bent elbows, raised arms or arms along the body, assets labelled `unknown`, and assets without a complete rig are not converted.

```powershell
python -m modularcharacter extract "D:\Assets\tpose_character.fbx"
```

```text
Asset asset-<source> was converted to A-pose; parts were extracted from the derived asset.
Asset asset-<derived>: 5 parts, 0 with warnings.
Pose: a_pose, profile needs_review.
```

## What it does

1. Removes all animation from the copy. Actions were authored for the old rest pose and would be wrong on the new one.
2. Resets the pose, then turns each upper-arm bone about the world's front-back axis (Y) through its shoulder, by the difference between `pose.target_arm_angle` (45°) and the arm's measured angle. Forearm, hand and fingers follow as children.
3. Bakes the posed shape into every mesh the armature deforms, and into each of its shape keys.
4. Makes the pose the armature's rest pose.
5. Packs textures into the copy and saves it as `derived/<derived asset ID>.blend` in the source asset's workspace.

Vertex weights, vertex groups, UVs, materials, topology and bone names are not touched, unless stray weights are repaired as described next.

## Stray limb weights

Automatic rigging can weight the side of a cape to the forearm and the foot because they are the nearest bones. When the arms turn, that cloth is torn. Before turning anything, the conversion looks for such weight (`stray-weights-v1`, `src/modularcharacter/core/rigging/stray.py`):

1. For each arm and leg, take the vertices with more than 1% of their weight on it and group those joined by an edge or a shared position.
2. A group is stray when no vertex of it comes near the limb: within 1.25 upper-arm lengths of the arm's bones, or half a thigh length of the leg's. A sleeve or trouser leg, however wide, is joined to weighted vertices on the limb itself and is not stray.
3. A group that follows the limb alone is left out, because an object floating at a hand is meant to follow it. A mesh whose stray groups nowhere exceed 10% is left alone.

What was found is in the profile under `parameters.stray_weights`. By default nothing is changed, and the reasons name the setting that would.

**`pose.repair_stray_weights: true`** takes the weight off, in the derived copy only. What a vertex has on other bones is scaled up to its old total; a vertex with less than half of its weight left takes the average of its neighbours. Other vertices keep their weights exactly. The profile then says `preservation.weights: changed`, gives the number of vertices, and has another ID, so repaired and unrepaired copies do not mix. The distortion check runs on the result as always.

The distances were set on five rigs ([Results on Real Characters](REAL_CHARACTER_RESULTS.md)). An asset already in A-pose is only examined when a copy of it is made for its cloth, see below.

An asset **already in A-pose** keeps its pose. With `pose.cape_bones` or `pose.skirt_bones` on, a copy of it is made in the same way, without turning anything (`target_arm_angle` is null), if a cape or skirt is found; stray weights are then repaired too, if that is on. Otherwise it is left as it is and the profile says so.

## Cape bones

A cape skinned to the body tears whenever the body bends: its upper half follows the back, its lower half the hips and legs. **`pose.cape_bones: true`** gives it bones of its own in the derived copy (`cape-chains-v1`, `src/modularcharacter/core/rigging/cape.py`).

1. **Find it.** The cape is the largest connected sheet that stays 14% of the skeleton's height away from every line between two joints, lies behind the hips, and is at least 30% of the height wide and 25% tall. It is followed up to 10% from the body, and behind the hips past the arms, whose lowered bones its sides hang beside, unless the cloth follows an arm. Loose pieces of the mesh lying on it are included as well. Plumes, long hair, aprons and skirts that reach around to the front do not qualify. Without a cape nothing is added, and the profile says so.
2. **Bones.** Five chains of four bones, `cape_<chain>_<bone>`, from the character's right to the left, hang on the trunk bone the upper edge follows most. Every bone points straight up from its joint and has X to the side, so turning about X swings it back.
3. **Weights.** From the upper edge down, over 8% of the height, the old weights give way to the chains. Below that the cape follows nothing else. A vertex has at most 8 bones.

The profile lists the bones under `parameters.cape`, says `preservation.weights: changed`, and has another ID. The added bones are left out when the pose is classified again.

## Skirt bones

A skirt skinned to the legs is pulled apart down the middle when they part. **`pose.skirt_bones: true`** does for a skirt, of cloth or of armour, what `cape_bones` does for a cape (`skirt-chains-v3`, `src/modularcharacter/core/rigging/skirt.py`).

1. **Find it.** The skirt is the largest connected part below the hips that stays 6.5% of the skeleton's height away from every bone line, reaches at least 80% of the way around the body, and crosses the space between the legs in front and behind, which trousers do not. It follows the legs with at least 20% of its weight; one that follows them less has bones of its own already. Down to the hem, where the outline shrinks, everything on the outermost surface belongs to it, also where it lies close to a thigh; what lies within half the outline is between the legs and does not.
   A coat that is **open in front** counts too, when the opening is 45° to 170° wide around the front. In and beside the opening the outermost surface is trousers and belts, so there only the ring itself is taken, without what lies close to a leg.
2. **Bones.** Eight chains of three bones, `skirt_<chain>_<bone>`, the first in front and on towards the character's left, hang on the bone both legs hang on. In an open coat the first chain is at the left edge of the opening and the last at the right one, and neither edge follows the other.
3. **Weights.** As for the cape. At the waist too the skirt lets go of the legs.
4. **Free the legs.** Weights computed by distance do not stop at the skirt: the outside of a boot under it can follow the hips a little, and shows as spikes once the skirt swings away. Patches below the hips that follow the legs by 50 to 98%, with nothing but leg around them, take the weights of that leg. `parameters.skirt.freed_leg_vertices` gives their number.

Without physics in the engine the skirt hangs still and a raised leg comes through it.

## Cutting cloth free

Scanned and generated characters are often one surface: the lining of a skirt runs on into the trousers, the side of a cape into a sleeve. Between parts that move differently such faces stretch whatever their weights are. After a cape or skirt got its bones, the mesh is therefore cut where its cloth runs on into something else (`src/modularcharacter/core/rigging/cut.py`). Each face goes to the side most of its corners are on.

No vertex moves and no face, UV, material or corner normal changes; along the cut there are two vertices at one place. Where the cloth is fastened, and follows its own bones by less than a quarter, it stays attached. `parameters.cape.cut_edges` and `parameters.skirt.cut_edges` give the number of edges cut. What the cut uncovers was never modelled: with a leg raised, the top of a trouser leg can be seen to be open.

## Skeleton and physics

**The skeleton is no longer the source's.** The [compatibility gate](COMPATIBILITY.md) is unchanged and compares skeletons exactly, so these parts assemble with each other and not with parts on the original skeleton. Letting a skeleton with extra leaf bones match is a separate decision.

The bones do not move by themselves; the engine swings them. `tools/try_cape.py` builds a physics asset for them in Unreal and measures a trial motion ([Unreal Import Verification](UNREAL_VERIFICATION.md#cape-physics)). One chain turned on its own pulls at its neighbours, so neighbouring chains need to be tied.

## Result

The converted file is a new asset with its own workspace.

```text
data/output/
  asset-<source>/
    pose-profile.json            the conversion, as described below
    derived/asset-<derived>.blend
    manifest.json                stages.pose_normalization names the derived asset
  asset-<derived>/
    manifest.json                derived_from names the source asset and the profile
    pose-profile.json            the same profile
    inspection.json, skeletons/, parts/, character.json
```

- The derived asset ID comes from the source file's hash and the conversion settings, so running again reuses the same workspace. A `.blend` file does not hash the same twice, so the ID cannot come from the file.
- The source workspace holds no parts. Parts are cut from the derived asset and name it as `source_asset_id`.
- The derived asset has a **new skeleton profile and new fingerprints**. Its bones rest somewhere else than the source's.

The pose profile records `normalization_method: bone_transform`, `bind_pose_baked: true`, `source_pose` (`t_pose` or `other`), `result_pose`, both asset IDs, both skeleton profile IDs, the arm angles before and after, and each mesh's largest edge-length change.

## Checks

| Check | How | Fails when |
|---|---|---|
| Target pose reached | The derived skeleton is classified again | It is not `a_pose` with enough confidence; `result_pose` is then `unknown` |
| Attributes preserved | Topology counts, UV layers, material slots and indices, vertex groups and weights, shape-key names compared before and after | Any differs |
| Distortion | Every edge's length before and after | A mesh is torn, as defined under [Validation](VALIDATION.md#folds-and-tears) |
| Self-intersection | The pairs of a mesh's triangles that cross each other, before and after | A pair crosses that did not before |

For each mesh the profile records the verdict (`parameters.meshes[].tears`) and the distribution of the changes (`edge_changes`, `surface_area_ratio`, `volume_ratio`; fields as in [Validation](VALIDATION.md#pose-deformation)). The reasons quote both for a torn mesh, and say when the mesh is coarse: then a sound fold can be held as well ([Validation](VALIDATION.md#folds-and-tears)).

Self-intersection is told within one mesh; how the parts of an asset cross each other is measured when they are cut ([Validation](VALIDATION.md)). For each mesh the profile records in `parameters.meshes[].self_crossings`:

| Field | Meaning |
|---|---|
| `pairs_before`, `pairs_after` | Pairs of triangles that cross before and after the conversion |
| `added_pairs` | Those that cross only after it. Any at all sends the conversion to review; what the asset had is recorded and not held against it |
| `added_faces`, `added_area_share` | The triangles in the added pairs, and their share of the mesh's area |
| `added_at` | The bones the two triangles of those pairs are weighted to most, with counts, the most frequent first |
| `touching_pairs` | Pairs said to cross only after it although their corners kept their distances to each other within 0.0001 of the character's height. They touch, rounding decides whether they cross, and they are not counted as added |

- Triangles that share a vertex, or meet in one place as at a seam, are neighbours and not counted. A fold in which neighbours pass through each other is therefore not found here.
- The base shape is measured, not the shape keys.
- There is no limit under which an added crossing passes: none is calibrated. A sleeve that presses into the armpit counts like one that goes through a pouch, and a person tells them apart. How often sound real characters are held by this has not been measured.
- Pairs are compared one by one. A layer that already lay in another and slides along it crosses other triangles than before, and those count as added.

When a mesh is torn or crosses itself where it did not, the conversion also writes `review/pose_conversion.blend` in the source asset's workspace and `pose` and `extract` print its path: every such mesh, in its converted shape, coloured by edge change as described under [Validation](VALIDATION.md#pose-deformation). The profile names it in `parameters.review_file` and the manifest lists it with the stage's files. In a second colour attribute, `intersection`, the corners of the triangles that cross only since the conversion are red. `tools/render_views.py --color-attribute edge_change`, or `intersection`, draws it.

Not checked: deformation in representative poses, which is `not_run`. Nor whether the mesh fits its skeleton: a character whose arm mesh stops short of its hand bone converts as its weights say and passes ([results](REAL_CHARACTER_RESULTS.md#the-limits-on-seven-more-characters)).

A failed check leaves the derived asset in place for inspection with a `needs_review` profile and the reasons.

If Blender fails during the conversion, no derived asset is kept. The source asset keeps its T-pose profile, with a warning that says the conversion failed, and extraction continues on the source.

## Review gate

**A converted asset needs review by default, even when every check passes.** Its profile says `needs_review`, so the [compatibility gate](COMPATIBILITY.md) rejects its parts with `pose_not_validated`. The checks above cannot tell whether a shoulder collapsed, or whether a sleeve cut into a torso that is another mesh.

`pose.accept_converted: true` lets a conversion whose checks pass count as `passed`. The profile records that the setting was on. Turn it on only for assets whose converted result has been looked at, or for a batch whose rigs are known to convert cleanly.

For one asset, `approve <workspace> --subject pose --reviewer <name>` records a person's approval of its conversion instead: the profile stays `needs_review`, and the gate accepts its parts while `pose-profile.json` is unchanged ([Compatibility Gate](COMPATIBILITY.md#approvals)).

## Refusals

The conversion stops, and the asset stays as it is, when:

- a mesh deformed by the armature has any other modifier, because the pose cannot be baked through it;
- a mesh shares its mesh data with another object;
- evaluating a mesh changes its vertex count.

## Limits

- **Only the upper arms.** Legs, spine, hands and fingers are not adjusted. An arm that is also turned forward keeps that turn.
- **The shape is ordinary skinning.** Whatever the rig's weights do at 45° is what gets baked, including volume loss at the shoulder.
- **A converted skeleton does not match a native A-pose one.** In the test fixtures the converted T-pose rig and the same rig built in A-pose have equal structural fingerprints and different bind-pose fingerprints, although their joints coincide: the bones' own axes differ after being turned. Converted parts therefore assemble with each other, not with parts from an asset that was authored in A-pose. See KI-20.
- **Custom normals are kept as stored** and may not suit the new shape; the profile carries a warning.
- **Shape keys** are baked one at a time at full value; a test checks that an offset along the arm turns with the arm. Keys that depend on other keys, and drivers, are not handled.
- **Animation is dropped** from the derived asset.
- **The derived file is a `.blend`** and is rewritten, with a different file hash, on every run.
- **Cloth weighted to the arms comes along.** A cape or long sleeve that an auto-rigger gave some arm weight is dragged down and torn; see g1 in [Results on Real Characters](REAL_CHARACTER_RESULTS.md). The distortion check catches it, and `pose.repair_stray_weights` repairs what is far from the arm. Cloth touching the arm still moves with it.
- Automated tests use generated rigs; real characters were converted by hand.
