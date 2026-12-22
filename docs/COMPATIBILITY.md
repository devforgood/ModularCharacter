# Compatibility Gate

The gate decides which extracted parts may be assembled on one target skeleton. It compares records only; it does not open part files in Blender and does not assemble anything. Its output is an assembly plan (`schemas/assembly-plan.schema.json`) that [`assemble`](ASSEMBLY.md) consumes.

Policy version: `same-skeleton-v1`. Implemented in `src/modularcharacter/core/compatibility/gate.py`.

## Run

```powershell
python -m modularcharacter plan <workspace> [<workspace> ...] --target <target>
```

- `<workspace>` is a job workspace written by `extract`. All its parts are checked, or only those named with `--part PART_ID` (repeatable).
- `--target` is a skeleton profile file (`skeletons/skeleton-….json`), or a job workspace that has exactly one skeleton.
- The plan is written to `<output_root>/assemblies/<assembly_id>/assembly-plan.json`, or to `--output`.

Exit codes: `0` the plan is `planned`, `1` it is `rejected`, `2` bad input. A rejected plan is still written, with the reasons.

Blender is not needed for this command.

## Decision

A part is **accepted** when its compatibility class is `exact` and no requirement is missing. Everything else is rejected, each with one or more reason codes. Missing information is always a reason to reject.

A plan is **`planned`** when it has at least one part and every part was accepted. One rejected part makes the plan `rejected`: the plan describes the combination that was asked for, and leaving a part out quietly would describe a different one.

### Compatibility class

Decided from the part's `rig` section and the target profile.

| Class | When | Reason code |
|---|---|---|
| `exact` | Skinned; same fingerprint version, structural fingerprint and bind-pose fingerprint as the target | none |
| `incompatible` | Structural fingerprint differs | `skeleton_structure_mismatch` |
| `incompatible` | Bind-pose fingerprint differs | `bind_pose_mismatch` |
| `incompatible` | Has an armature but no weighted vertex | `weights_missing` |
| `unknown` | Not bound to a skeleton | `not_rigged` |
| `unknown` | Parented to a bone without skin weights | `rigid_attachment_unsupported` |
| `unknown` | Rig status missing or unrecognized | `rig_status_unknown` |
| `unknown` | Part has no fingerprints | `fingerprints_missing` |
| `unknown` | Target has no fingerprints or no deform bones | `target_fingerprints_missing` |
| `unknown` | Fingerprint algorithm versions differ | `fingerprint_version_mismatch` |

`compatible` and `convertible` are never produced. They need approved profile aliases and conversion, which do not exist. A skeleton that matches in structure but not in bind pose is reported as `incompatible`, not `convertible`.

### Requirements

Checked for every part, whatever its class.

| Reason code | Meaning |
|---|---|
| `category_unknown` | The part has no category |
| `weights_partial` | Skinned, but some vertices have no weight on the skeleton |
| `coordinate_system_unknown` / `coordinate_system_mismatch` | Coordinate system not recorded, or different from the target's |
| `unit_scale_unknown` / `unit_scale_mismatch` | Unit scale not recorded, or different from the target's |
| `pose_unknown` / `pose_not_validated` / `pose_not_target` | See [Pose requirement](#pose-requirement) |
| `segmentation_needs_review` | The part was cut out of a mesh by face labels (`segment --separate`) and its record says the segmentation needs review, or that the part did not keep what the source had. Parts made by `extract` are not affected |
| `part_file_missing` / `part_file_changed` | The part file is gone, or its SHA-256 no longer matches the record |

The plan lists codes in `reason_codes` and the matching sentences in `reasons`.

### Attachment

An accepted part gets `attachment_anchor: "skeleton"` and its world matrix as `local_transform`: a skinned part is placed by its binding to the shared skeleton, and equal bind-pose fingerprints mean both were authored in the same space. Anchors for unskinned parts are not defined.

## Pose requirement

A part must come from an asset whose pose profile passed. This is the default and it stays the default.

| Reason code | Meaning |
|---|---|
| `pose_unknown` | The part has no pose profile |
| `pose_not_validated` | The profile's status is not `passed`; it needs review |
| `pose_not_target` | The profile passed but the pose is not `a_pose` |

A profile passes for a fully rigged humanoid that already rests in A-pose ([Pose Classification](POSE_CLASSIFICATION.md)), and for a T-pose asset converted to A-pose once `pose.accept_converted` is on ([Pose Conversion](POSE_CONVERSION.md)). A converted asset that nobody accepted is `pose_not_validated`. Everything else is rejected.

A matching bind-pose fingerprint is not a substitute. It shows that two parts are bound to skeletons that rest in the same place; it does not show that the asset went through pose normalization, which is what the profile records.

### Experimental override

`--allow-unknown-pose` (or `compatibility.require_pose_profile: false`) skips the three checks above. It exists for development and technical validation, for example to exercise the assembler on rigs that are not humanoid.

- The plan records `policy.require_pose_profile: false` and `policy.experimental_override: true`, carries a warning, and gets a different `assembly_id`.
- `plan` and `assemble` print `EXPERIMENTAL`, and the assembled plan records `validation.pose_profiles: not_run`.
- A plan made this way is a diagnostic result. It is not a production assembly and must not be reported as one.

## Determinism

The same parts, target and policy give the same plan, byte for byte apart from the tool version. Parts are listed in part ID order. `assembly_id` is derived from the policy version, the pose requirement setting, the target profile ID and the part IDs.

## Limits

- The gate trusts the part records and the target profile. It checks that part files match their recorded hash, not that a file's content matches its record; the assembler fingerprints each part file's armature again.
- Part records keep `compatibility.class: unknown`. Compatibility is relative to a target, so the verdict lives in the plan.
- Missing or duplicate categories (two bodies, no head) are not checked. That belongs to assembly.
- Unrigged and rigidly attached parts are always rejected.
- The gate assembles nothing; [`assemble`](ASSEMBLY.md) builds a planned plan. Anchors for unskinned parts, and seam and intersection checks, are not implemented.
- Tested on generated fixtures only. Whether real rigs exported through different tools produce equal fingerprints is unverified (KI-20).
