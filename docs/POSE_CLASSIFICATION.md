# Pose Classification

The first step of [pose normalization](POSE_NORMALIZATION.md): decide which pose a rigged asset rests in, and write a pose profile saying so. Classification itself changes nothing. An asset already in A-pose passes; one in T-pose, or with its arms between T-pose and A-pose, is handed to [pose conversion](POSE_CONVERSION.md); anything else gets a profile that asks for review.

Algorithm version: `rest-pose-v5`. Implemented in `src/modularcharacter/core/pose/`.

## Run

```powershell
python -m modularcharacter pose "D:\Assets\character.fbx"
```

`extract` runs the same step before it cuts parts, so the command is only needed to look at the result on its own. The profile is written to `pose-profile.json` in the job workspace (`schemas/pose-profile.schema.json`) and summarized in the manifest under `stages.pose_normalization`.

## Outcome

| Asset | `source_pose` | Profile `status` |
|---|---|---|
| Fully rigged, one skeleton, arms in the A-pose range, confidence at or above `min_confidence` | `a_pose` | `passed` |
| The same with lower confidence | `a_pose` | `needs_review` |
| Arms horizontal | `t_pose` | converted, then `needs_review` unless accepted ([Pose Conversion](POSE_CONVERSION.md)); `needs_review` when `pose.convert` is off |
| Arms between T-pose and A-pose, or one in each | `other` | converted like a T-pose |
| Arms along the body, raised, or elbows bent | `other` | `needs_review` |
| Rigged but no arms and legs could be identified | `unknown` | `needs_review` |
| Rig class `unrigged`, `partial`, `invalid` or `unknown` | `unknown` | `needs_review` |
| More than one distinct skeleton, or none | `unknown` | `needs_review` |

Unless the asset was converted, `normalization_method` is `none` and there is no derived asset: a `passed` profile means the source asset is already in the target pose.

Every part extracted from the asset records the profile's ID, its status (`pose_status`) and the pose label. The [compatibility gate](COMPATIBILITY.md) accepts a part only when that status is `passed` and the label is `a_pose`. The label a part records is the profile's `result_pose`: the pose of the asset the part was cut from.

## Rig class

Before classifying, the asset's rig class is taken from the inspection report: a mesh with an armature modifier is `rigged` when every vertex has weight on a bone of that armature, `partial` when some do, `invalid` when none does; a mesh parented to a bone counts as `rigged`; any other mesh is `unrigged`. The asset's class follows the rule in [Pose Normalization §2](POSE_NORMALIZATION.md#2-input-classes). Only `rigged` assets are classified, so a character with one unskinned accessory is `partial` and needs review.

## Method

Only deform bones are used, through their rest positions in world space and their hierarchy. **Bone names are never read.**

1. **Limbs.** A limb starts at a bone that lies off the centre line (more than 2 % of the skeleton's height from X = 0), whose parent lies on it, and that has a mirror image on the other side. Two children of one bone that mirror each other about a line within that distance of X = 0 are a pair too: on a real rig whose neck sits 1.2 cm to the side, one clavicle starts almost on the centre line. From there the chain follows, at each bone, the child whose head is farthest away, which steps over twist bones and continues through a hand into one finger. A rig on which this finds no arms or legs, or whose arms seem to hang from the same bone as its legs, is looked at once more, and the reasons then say so. The second look leaves out bones far from the body (more than 6 times the median distance from the middle of the skeleton) and follows both sides at once, through bones that lie equally far from the bone above them on the left and on the right, toward the pair under which such a match lies farthest away. That is for game rigs: a second bone at the knee and one behind the shoulder, a hip bone in the same place as the thigh, a chain of weapon bones in one hand, weapons at the belt, a point for gunfire 22 metres under the floor (v5; v3 and v4 followed each side alone in the second look, v2 had the first look only). A rig found the first way keeps its verdict, because a long cape on both clavicles would mislead the second.
2. **Clavicles.** If a chain's first segment is shorter than 0.6 times its second, the first joint is dropped. The same when it is shorter than the second and the third is at least 0.7 times the second, because then the second and third are upper arm and forearm; a real rig has clavicles 0.74 times as long as its upper arms. The next joint is the shoulder.
3. **Legs and arms.** Chains shorter than 15 % of the skeleton's height are ignored. The legs are, of the pairs that descend by at least 20 % of the height, the one that reaches lowest (v4; until v3 the one that starts lowest, which on a game rig was a pair of skirt chains beside the thighs); the arms are the highest-starting pair above them. Without both, the pose is `unknown`.
4. **Arm angle.** For each side, the angle of the shoulder-to-elbow segment below horizontal. The two sides are averaged.
5. **Label.**

| Condition, checked in this order | Label |
|---|---|
| Sides differ by more than `max_side_difference` (10°) | `other` |
| An elbow is bent by more than `max_elbow_bend` (30°) | `other` |
| Mean angle within ±`t_pose_max_angle` (15°), arms pointing outward | `t_pose` |
| Mean angle from `a_pose_min_angle` (25°) to `a_pose_max_angle` (65°), arms pointing outward | `a_pose` |
| Anything else | `other` |

6. **Confidence.** The smallest of: `0.5 + margin / 20`, where margin is the distance in degrees from the mean angle to the nearest boundary between labels; `1 − side difference / (2 × max_side_difference)`; and 0.7 if no wrist was found, else 1. An A-pose verdict passes only at or above `min_confidence` (0.75).

The profile records the shoulder, elbow, wrist, hip, knee and ankle positions as joint landmarks, the measured angles under `parameters.arm_angles`, and the reasons for the verdict under `validation.reasons`. Left is +X: the character faces −Y.

## Configuration

The angles and the confidence threshold are the `pose` section of the configuration file. A profile's ID depends on them, so changing a threshold gives a new profile.

## Limits

- **The thresholds are not calibrated.** They are defaults chosen by reasoning, recorded as confidence policy `uncalibrated-v1`. Real characters that were classified are in [Results on Real Characters](REAL_CHARACTER_RESULTS.md).
- **Confidence is a rule of thumb**, not a probability.
- **Only the arms decide.** Legs apart, a tilted spine or a turned head do not change the label.
- **The method assumes a symmetric humanoid standing upright, facing −Y, centred on X = 0.** One that faces +Y is classified all the same, with left and right exchanged. An asset that is off-centre, rotated or asymmetric comes out `unknown`. Non-humanoids come out `unknown`.
- **Only the rest pose is read.** A rig that rests in T-pose and holds an A-pose through an action or pose-mode offsets is classified as T-pose.
- **Arms hanging steeply can be mistaken for legs** when a rig has no legs; the result is still `unknown`.
- **`passed` is a statement about the skeleton, not the mesh.** Nothing checks that the mesh matches its skeleton, and `validation.deformation` is `not_run`.
- **Only what turning the upper arms can fix is converted** (`parameters.convertible`). Bent elbows, raised arms and arms along the body stay as they are. Unrigged assets are not handled at all.
- Tested on generated rigs imported from FBX and GLB with Blender 4.5.18.
