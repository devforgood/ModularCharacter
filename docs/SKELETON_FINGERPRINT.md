# Skeleton Fingerprint v1

A skeleton profile describes one armature and carries two fingerprints. Two skeletons are the same skeleton for assembly when both fingerprints are equal under the same `fingerprint_version`. Names, file names and asset IDs play no part in that comparison.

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
2. Take the first three rows of that 4×4 matrix and replace each element `v` by the integer `round(v / 0.0001)`.
3. List `[name, quantized rows]` sorted by bone name.
4. Serialize `{"algorithm": "modularcharacter-skeleton-bind-pose", "version": "v1", "coordinate_system": "blender_z_up_neg_y_forward", "quantum": 0.0001, "bones": [...]}` the same way and hash it the same way.

Working in world space means an armature object scaled by 0.01 over bones a hundred times larger is the same skeleton as one modelled at full size. It also means a character standing somewhere other than the origin has a different bind pose; pivots are meant to be normalized before profiling.

## Profile ID

`skeleton-` followed by the first 16 hex digits of the SHA-256 of `v1|<structural fingerprint>|<bind-pose fingerprint>`. Skeletons with equal fingerprints therefore have the same profile ID, in whichever asset they occur.

## What changes which fingerprint

| Change | Structural | Bind pose |
|---|---|---|
| Different mesh on the same rig | same | same |
| Bones stored in a different order | same | same |
| Non-deform bone added or removed | same | same |
| Deform bone moved or rotated | same | different |
| Armature object moved, rotated or scaled | same | different |
| Deform bone reparented | different | same |
| Deform bone renamed | different | different |
| Deform bone added or removed | different | different |
| Algorithm version changed | different | different |

Each row is covered by `tests/test_fingerprint.py`; the rows that can be produced from a generated asset are also checked through Blender in `tests/test_blender_skeleton.py`.

## Limits

- **The fingerprint describes the rig as Blender imported it.** Importers decide bone orientation, so the same character exported to two formats can come back with different bone rest rotations. The generated test rig, whose bones point straight up, matches across FBX, GLB and `.blend`. That has not been shown for real rigs.
- **FBX does not carry the deform flag.** Blender imports every FBX bone as a deform bone, so helper and control bones in an FBX become part of the skeleton. The same rig saved as `.blend` keeps the flag and gets different fingerprints. Compare assets that came through the same format, or strip non-deform bones before export.
- **The quantum is a noise filter, not a tolerance.** It absorbs float noise from an export and import round trip. Two values closer than 0.0001 still differ if they fall on opposite sides of a rounding boundary, and "almost the same" skeletons are simply different. Similar-but-not-equal rigs belong to the `compatible` and `convertible` classes, which are not implemented.
- **Only source profiles exist.** Canonical profiles, bone mapping and conversion are not implemented. `pose_label` is always null because there is no pose classifier.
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

Any change to what is hashed, to the serialization or to the quantum is a new `fingerprint_version`. Fingerprints of different versions are never compared; the assets are profiled again.
