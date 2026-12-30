# Skeleton Fingerprint v2

A skeleton profile describes one armature and carries two fingerprints and the rest transform of every bone. Two skeletons are the same skeleton for assembly when, under the same `fingerprint_version`, their structural fingerprints are equal and their bind poses are: by fingerprint, or within tolerance of each other ([below](#the-same-bind-pose-within-tolerance)). Names, file names and asset IDs play no part in that comparison.

v2 differs from v1 in two places (issue #7): bone axes are made unit length before they are hashed, and the gate compares rest transforms within tolerance where the fingerprints differ.

Implemented in `src/modularcharacter/core/rigging/fingerprint.py`. The inspection stage writes one profile per armature to `skeletons/<skeleton_profile_id>.json` in the job workspace (`schemas/skeleton-profile.schema.json`) and lists it in the character record.

## Input

For every bone of the armature, from the inspection report:

- name and parent name
- `use_deform`
- rest transform in armature space (`matrix_local`)

Every matrix element is rounded to six decimals when it is read from Blender, before anything else. That rounding is part of the algorithm: a fingerprint computed from unrounded values can differ when an element lies on a quantization boundary.

and the armature object's world transform.

## Deform bones

Only bones with `use_deform` set take part in the fingerprints. Control, IK and helper bones are ignored, so two rigs that differ only in their control setup have the same fingerprints.

The parent of a deform bone, for the fingerprint, is its nearest deform ancestor. A helper bone between two deform bones is skipped.

## Structural fingerprint

Covers which deform bones exist and how they are connected.

1. List `[name, deform parent name or null]` for each deform bone.
2. Sort the list by bone name.
3. Serialize `{"algorithm": "modularcharacter-skeleton-structure", "version": "v1", "bones": [...]}` as JSON with sorted keys, no whitespace, ASCII escapes.
4. The fingerprint is `sha256:` followed by the SHA-256 of that text in lowercase hex.

Bone order in the file does not matter. Bone names do: skin weights bind to bones by name, so a part skinned to `Head` cannot share a skeleton whose bone is called `Skull`.

## Bind-pose fingerprint

Covers where the deform bones rest.

1. For each deform bone, compute its rest transform in the scene's coordinate system: armature world transform × `matrix_local`.
2. Take the first three rows of that 4×4 matrix. Divide each of the first three columns, the bone's axes, by its length, then replace every axis element `v` by `round(v / 0.0001)` and every origin element by `round(v / 0.0001)` in scene units.
3. List `[name, quantized rows]` sorted by bone name.
4. Serialize `{"algorithm": "modularcharacter-skeleton-bind-pose", "version": "v1", "coordinate_system": "blender_z_up_neg_y_forward", "quantum": 0.0001, "axis_quantum": 0.0001, "bones": [...]}` the same way and hash it the same way.

Working in world space means an armature object scaled by 0.01 over bones a hundred times larger is the same skeleton as one modelled at full size. In v1 the axes kept that scale, so at 0.01 a bone's direction was hashed to about two significant digits; unit length gives every rig the same precision. It also means a character standing somewhere other than the origin has a different bind pose; pivots are meant to be normalized before profiling.

## Profile ID

`skeleton-` followed by the first 16 hex digits of the SHA-256 of `v2|<structural fingerprint>|<bind-pose fingerprint>`. Skeletons with equal fingerprints therefore have the same profile ID, in whichever asset they occur. The same rig from two files can have two IDs; the gate still takes it as one skeleton.

## The same bind pose within tolerance

A hash says yes or no and cannot be tolerant. Saved again as GLB or FBX, a real rig of 52 to 80 bones always came back with a different bind-pose fingerprint, though no bone moved by more than 0.000013 of the skeleton's height. So where the fingerprints differ, the [compatibility gate](COMPATIBILITY.md#bind-pose) compares the rest transforms the two profiles carry (`same_bind_pose`):

- the same deform bones;
- every origin within `0.0001` of the target skeleton's height (lowest to highest bone origin) on each axis;
- every axis, made unit length on both sides, within `0.001`. Roll counts: a bone turned about itself is a different bind pose.

Measured on real characters ([results](REAL_CHARACTER_RESULTS.md#skeleton-identity-with-fingerprint-v2)): the same rig through `.blend`, GLB, FBX and with its armature scale applied differed by at most 0.000034 of its height and 0.0001 in its axes; the closest two different characters on the same bones by 0.052.

## What changes which fingerprint

| Change | Structural | Bind pose |
|---|---|---|
| Different mesh on the same rig | same | same |
| Bones stored in a different order | same | same |
| Non-deform bone added or removed | same | same |
| Deform bone moved or rotated | same | different |
| Armature object moved or rotated | same | different |
| Armature scale applied to the bones (same size in the scene) | same | same, or within tolerance |
| Deform bone reparented | different | same |
| Deform bone renamed | different | different |
| Deform bone added or removed | different | different |
| Algorithm version changed | different | different |

Each row is covered by `tests/test_fingerprint.py`; the rows that can be produced from a generated asset are also checked through Blender in `tests/test_blender_skeleton.py`.

## Limits

- **The fingerprint describes the rig as Blender imported it.** Importers decide bone orientation. Three real rigs written by Blender to FBX, GLB and `.blend` and read back kept their axes within 0.0001; files written by other tools (Maya, 3ds Max, Unreal) were not compared with each other.
- **FBX does not carry the deform flag.** Blender imports every FBX bone as a deform bone, so helper and control bones in an FBX become part of the skeleton. The same rig saved as `.blend` keeps the flag and gets different fingerprints. Compare assets that came through the same format, or strip non-deform bones before export.
- **The quantum is a noise filter, not a tolerance.** Two values closer than 0.0001 still differ if they fall on opposite sides of a rounding boundary. The gate compares rest transforms for that; anything that compares fingerprints alone (the profile ID, a plan without the part's profile) can still tell the same rig apart from itself. Similar-but-not-equal rigs are not accepted: `compatible` is never given, and a garment on another skeleton has to be [converted](CONVERSION.md).
- **A profile is of a source rig or of a converted garment.** There are no canonical profiles. `pose_label` is always null here; the pose is in the [pose profile](POSE_CLASSIFICATION.md).
- **A fingerprint match is not eligibility.** The [compatibility gate](COMPATIBILITY.md) also requires full weights, a category, matching units and a pose profile.

## Re-verifying a skeleton read back from a file

The fingerprints decide which skeleton a part belongs to; that is the [compatibility gate](COMPATIBILITY.md), and it compares fingerprints exactly. `assemble`, `validate` and `export` then read files that the pipeline itself wrote and check that the skeleton in them is still the plan's target. That check is not a second gate, and an exact hash is the wrong tool for it: writing a rig to GLB or FBX and reading it back moves values by about 0.00002, which is enough to carry one across a rounding boundary and change the hash of an unchanged skeleton.

So a skeleton read back from a file is the target skeleton when (`skeleton_problems` in `core/rigging/fingerprint.py`):

1. its structural fingerprint equals the target's exactly — bones, names and hierarchy are never compared by tolerance; and
2. its bind-pose fingerprint equals the target's, or every deform bone's rest transform is within tolerance of the target profile's:
   - origin within `0.0001` scene units on each axis;
   - rotation-and-scale part within `0.001` of the length of the target bone's axes, so the test does not depend on the scale the rig is stored at.

The plan carries the target's rest transforms (`target_rest_matrices`, assembly plan 1.1) for this. A plan without them (1.0) is checked by fingerprint alone, as before. A bone moved by 0.1 still fails; `tests/test_skeleton_verification.py` covers the rule and `tests/test_blender_round_trip.py` runs a centimetre-scaled rig through extract, assemble, validate and export.

The tolerances are set from one generated rig and one real character and are not calibrated further.

## Changing the algorithm

Any change to what is hashed, to the serialization or to the quantum is a new `fingerprint_version`. Fingerprints of different versions are never compared; the assets are profiled again. A workspace written before the change holds part and target records that agree with each other on the old version. The gate rejects those too (`fingerprint_version_unsupported`), because assembly fingerprints the files anew with the current algorithm and would find a different skeleton. Run `extract` again.
