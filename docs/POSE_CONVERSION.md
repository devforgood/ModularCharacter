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

**`pose.repair_stray_weights: true`** takes the weight off, in the derived copy only. What a vertex has on other bones is scaled up to its old total; a vertex with next to nothing left takes the average of its neighbours. Other vertices keep their weights exactly. The profile then says `preservation.weights: changed`, gives the number of vertices, and has another ID, so repaired and unrepaired copies do not mix. The distortion check runs on the result as always.

The distances were set on five rigs ([Results on Real Characters](REAL_CHARACTER_RESULTS.md)). The repair only runs as part of a conversion: an asset already in A-pose is not examined.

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
| Distortion | Every edge's length before and after | An edge changed by more than a factor of `pose.max_edge_stretch` (1.5) |

The worst edge decides. For each mesh the profile also records the distribution behind it (`parameters.meshes[].edge_changes`, `surface_area_ratio`, `volume_ratio`; fields as in [Validation](VALIDATION.md#pose-deformation)), and the reasons quote how many edges are over the limit and which bones they belong to. On the real characters tried, the edges over the limit are a fraction of a percent, in the upper arms and sleeves ([Results on Real Characters](REAL_CHARACTER_RESULTS.md)). The limit was not changed.

When a mesh is over the limit, the conversion also writes `review/pose_conversion.blend` in the source asset's workspace and `pose` and `extract` print its path: every mesh that is over the limit, in its converted shape, coloured by edge change as described under [Validation](VALIDATION.md#pose-deformation). The profile names it in `parameters.review_file` and the manifest lists it with the stage's files. `tools/render_views.py --color-attribute edge_change` draws it.

Not checked: self-intersection, and deformation in representative poses. Both are `not_run`.

A failed check leaves the derived asset in place for inspection with a `needs_review` profile and the reasons.

If Blender fails during the conversion, no derived asset is kept. The source asset keeps its T-pose profile, with a warning that says the conversion failed, and extraction continues on the source.

## Review gate

**A converted asset needs review by default, even when every check passes.** Its profile says `needs_review`, so the [compatibility gate](COMPATIBILITY.md) rejects its parts with `pose_not_validated`. The checks above cannot tell whether a shoulder collapsed or a sleeve cut into a torso.

`pose.accept_converted: true` lets a conversion whose checks pass count as `passed`. The profile records that the setting was on. Turn it on only for assets whose converted result has been looked at, or for a batch whose rigs are known to convert cleanly.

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
