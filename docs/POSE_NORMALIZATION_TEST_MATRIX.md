# Pose Normalization: validation matrix and remaining evidence

This matrix separates implemented behavior from evidence that still requires Blender or a real asset. It does not change the selected rigged + unrigged product policy in [POSE_NORMALIZATION.md](POSE_NORMALIZATION.md).

## Existing automated coverage

| Area | Current coverage | Evidence |
|---|---|---|
| Rig classification | T-pose, A-pose, other, unknown; asymmetry, bent elbows, helper bones, scale changes, missing wrists and incomplete hierarchies | `tests/test_pose.py` |
| Imported rig inspection | FBX/GLB fixtures, joint landmarks, profile/manifest/part schemas, default compatibility gate | `tests/test_blender_pose.py` |
| Rigged T-to-A conversion | Derived asset, bind-pose bake, source immutability, mesh attributes, review-by-default, explicit opt-in, repeatability | `tests/test_blender_pose_convert.py` |
| Approval gate | A pose requiring review cannot enter assembly without a matching approval | `tests/test_approvals.py`, `tests/test_validation_approvals.py` |
| Deformation safety | Edge stretch distributions and conservative review thresholds | `tests/test_pose.py`, `tests/test_blender_pose_convert.py`, `docs/REAL_CHARACTER_RESULTS.md` |

## Remaining validation gaps

1. **Unrigged input route:** add representative meshes without an armature or usable deform weights. Verify joint estimation, confidence per joint, derived mesh deformation, topology/UV/material preservation and review behavior.
2. **Partial/invalid rig route:** cover orphan bones, disconnected deform hierarchies, empty or contradictory vertex groups, non-finite transforms and meshes with mixed rig states.
3. **Shape keys and animation:** explicitly define whether each operation preserves, transfers or rejects shape keys and animation. A baked bind-pose change must not silently retain incompatible animation data.
4. **Coordinate systems:** test non-identity object and armature transforms, negative scale, non-uniform scale, differing FBX axis conventions and unit scale.
5. **Cross-skeleton boundary:** confirm A-pose normalization never bypasses the independent skeleton fingerprint/bind-pose compatibility gate.
6. **Real-character evidence:** record source license, asset hash, rig class, pose label, confidence, conversion result, deformation metrics and human visual verdict. Synthetic fixtures alone cannot calibrate thresholds.

## Execution split

- **Python-only:** classification, profile contracts, confidence validation, schema validation and compatibility policy.
- **Blender CI:** import/export, derived-copy behavior, actual armature transforms, vertex/attribute preservation and representative pose deformation.
- **Manual asset review:** anatomy plausibility, pinching, gaps, silhouette, joint placement and animation suitability. Record the reviewed asset hash and screenshots; do not infer visual correctness from a passing test.

## Acceptance rule

Do not mark the unrigged route production-ready until at least one licensed representative asset per supported geometry class passes the Blender checks and a human visual review. Low-confidence or unsupported cases remain `needs_review`; do not relax the gate to increase pass rate.
