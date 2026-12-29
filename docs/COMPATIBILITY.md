# Compatibility Gate

The gate decides which extracted parts may be assembled on one target skeleton. It compares records only; it does not open part files in Blender and does not assemble anything. Its output is an assembly plan (`schemas/assembly-plan.schema.json`) that [`assemble`](ASSEMBLY.md) consumes.

Policy version: `same-skeleton-v2`. Implemented in `src/modularcharacter/core/compatibility/gate.py`.

## Run

```powershell
python -m modularcharacter plan <workspace> [<workspace> ...] --target <target>
```

- `<workspace>` is a job workspace written by `extract`. All its parts are checked, or only those named with `--part PART_ID` (repeatable).
- `--target` is a skeleton profile file (`skeletons/skeleton-….json`), or a job workspace that has exactly one skeleton.
- The plan is written to `<output_root>/assemblies/<assembly_id>/assembly-plan.json`, or to `--output`. A run with `--body-reconstruction` keeps its plan in a folder of its own ([Run](RUN.md#body-reconstruction-review-in-a-run)).

Exit codes: `0` the plan is `planned`, `1` it is `rejected`, `2` bad input. A rejected plan is still written, with the reasons.

Blender is not needed for this command.

## Decision

A part is **accepted** when its compatibility class is `exact`, `anchored` for a rigid part, or `converted` for a [converted garment](CONVERSION.md), and no requirement is missing. Everything else is rejected, each with one or more reason codes. Missing information is always a reason to reject.

A plan is **`planned`** when it has at least one part and every part was accepted. One rejected part makes the plan `rejected`: the plan describes the combination that was asked for, and leaving a part out quietly would describe a different one.

### Compatibility class

Decided from the part's `rig` section and the target profile.

| Class | When | Reason code |
|---|---|---|
| `exact` | Skinned; same fingerprint version and structural fingerprint as the target, and the same bind pose: equal bind-pose fingerprints, or every deform bone within tolerance of the target's | none |
| `incompatible` | Structural fingerprint differs | `skeleton_structure_mismatch` |
| `incompatible` | Bind pose differs: the fingerprints differ and the rest transforms are not within tolerance, or the part's skeleton profile is not in its workspace to compare | `bind_pose_mismatch` |
| `incompatible` | Beside one of the two above, never alone: the part's skeleton is at least 1.1 times as high as the target's, or the target's as the part's | `skeleton_size_mismatch` |
| `incompatible` | Has an armature but no weighted vertex | `weights_missing` |
| `anchored` | Not bound to a skeleton, or parented to a bone without skin weights, and a person gave an [anchor](#attachment) for it | none |
| `unknown` | Not bound to a skeleton, no anchor | `not_rigged` |
| `unknown` | Parented to a bone without skin weights, no anchor | `rigid_attachment_unsupported` |
| `unknown` | The anchor's bone is not in the target, or deforms nothing | `anchor_bone_unknown`, `anchor_bone_not_deform` |
| `anchored` | No skinned part is planned with it, so there is no skeleton to hang it on (rejected) | `anchor_without_skeleton` |
| as without it | An anchor was given for a part that is not rigid (rejected) | `anchor_not_applicable` |
| `converted` | The part's skin weights were taken from a body on the target skeleton, its conversion record holds for this file, and a person approved it | none |
| `converted` | The same without a standing approval (rejected) | `conversion_needs_review` |
| `unknown` | The part says it was converted, and its conversion record is gone, of an unknown kind, or of another file | `conversion_record_missing`, `conversion_record_unsupported`, `conversion_record_mismatch` |
| `incompatible` | The conversion failed | `conversion_failed` |
| `convertible` | A garment on a skeleton with other bones, for which a reviewed [mapping file](CONVERSION.md#skeletons-with-other-bones) was given with `--mapping` (rejected as before) | `conversion_required`, beside `skeleton_structure_mismatch` |
| `unknown` | Rig status missing or unrecognized | `rig_status_unknown` |
| `unknown` | Part has no fingerprints | `fingerprints_missing` |
| `unknown` | Target has no fingerprints or no deform bones | `target_fingerprints_missing` |
| `unknown` | Fingerprint algorithm versions differ | `fingerprint_version_mismatch` |
| `unknown` | Part and target agree on a fingerprint version this tool no longer computes (a workspace written before the algorithm changed); extract the assets again | `fingerprint_version_unsupported` |

`compatible` is never produced, and `convertible` accepts nothing: it says that [`convert`](CONVERSION.md) can go on, which is a command of its own. The gate reads that the file is reviewed and speaks of these two skeletons; whether its pairs agree with the arms and legs that were found, and whether every bone with weight is in it, `convert` checks. A `--mapping` file for a skeleton no given part is on, or for another target, is refused. A skeleton that matches in structure but not in bind pose is reported as `incompatible`, not `convertible`.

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

An accepted part gets `attachment_anchor: "skeleton"` and its world matrix as `local_transform`: a skinned part is placed by its binding to the shared skeleton, and the same bind pose means both were authored in the same space.

A rigid part has no binding. It is accepted only with an anchor a person gave in the file named by `--anchors` ([Assembly](ASSEMBLY.md#anchors-for-rigid-parts)): then `attachment_anchor` is `"bone"`, `anchor` is what was given, and `local_transform` is where that puts the part in the scene. The plan carries a warning, lists `anchored` among its accepted classes and gets another `assembly_id` for another anchor (a note does not count). Plans without anchors are judged as before and keep their IDs, so the policy version is unchanged.

The [pose requirement](#pose-requirement) is not asked of an anchored part. It answers whether the bones of two assets rest in one pose; a rigid part has no bones, and its place is given on the target's. The skinned parts planned with it still have to meet it. Every other requirement below applies.

### Bind pose

Equal bind-pose fingerprints settle it. When they differ, the gate reads the part's skeleton profile from its workspace (`skeletons/`) and compares every deform bone with the target's: origins within 0.0001 of the skeleton's height, axes, each made unit length, within 0.001. A hash cannot be tolerant: the same rig read from another file comes back moved by a few millionths, and some of its hundreds of values cross a grid line. Each plan entry says which way it went in `bind_pose_match`, with the distances when the rest transforms were compared. Without the profile the fingerprints alone decide, as in `same-skeleton-v1`.

### What a rejection says

The verdict is the reason codes. For those about the skeleton, `plan` and `run` also print where it differs, and the plan entry holds it in full (assembly plan 1.8):

- `skeleton_structure_mismatch`: `skeleton_difference` names the target's deform bones the part's skeleton lacks (`missing`), the ones only the part has (`extra`), and those under another deform parent (`reparented`). A renamed bone is one missing and one extra. No distance is measured then: the bones are not the same ones.
- `bind_pose_mismatch` alone: `bind_pose_match` has the largest distance (`position_error`, scene units), the bone it is at (`bone`), the target's height to compare it with (`target_height`) and `axis_error`.
- `skeleton_size` (since 1.12), on every skinned part whose skeleton could be compared, accepted or not: the height of its skeleton and of the target's in scene units, from the lowest to the highest deform bone, and the first as a multiple of the second (`ratio`). `skeleton_size_mismatch` puts it into words for a part that is rejected for its skeleton anyway, so that "twice as large" can be told from "another character". It rejects nothing by itself. The mark of 1.1 is uncalibrated; the ratio is what counts. Bones far away from the body are left out, such as a point for gunfire metres under the floor: those farther than six times the usual distance from the middle, behind a gap (more than twice as far as the bone before them). What lies nearer, a light above the head or a weapon on the back, counts, so the height of a game rig can be up to a tenth too large.

All need the part's skeleton profile in its workspace; without it only the codes are given. None of it changes what is accepted.

## Pose requirement

A part must come from an asset whose pose profile passed. This is the default and it stays the default.

| Reason code | Meaning |
|---|---|
| `pose_unknown` | The part has no pose profile |
| `pose_not_validated` | The profile's status is not `passed`. One that needs review can be approved by a person ([Approvals](#approvals)); a failed one cannot |
| `pose_not_target` | The profile passed but the pose is not `a_pose` |

A profile passes for a fully rigged humanoid that already rests in A-pose ([Pose Classification](POSE_CLASSIFICATION.md)), and for a T-pose asset converted to A-pose once `pose.accept_converted` is on ([Pose Conversion](POSE_CONVERSION.md)). A converted asset that nobody accepted is `pose_not_validated`, until a person approves that asset's conversion ([Approvals](#approvals)). Everything else is rejected.

A matching bind-pose fingerprint is not a substitute. It shows that two parts are bound to skeletons that rest in the same place; it does not show that the asset went through pose normalization, which is what the profile records.

### Experimental override

`--allow-unknown-pose` (or `compatibility.require_pose_profile: false`) skips the three checks above. It exists for development and technical validation, for example to exercise the assembler on rigs that are not humanoid.

- The plan records `policy.require_pose_profile: false` and `policy.experimental_override: true`, carries a warning, and gets a different `assembly_id`.
- `plan` and `assemble` print `EXPERIMENTAL`, and the assembled plan records `validation.pose_profiles: not_run`.
- A plan made this way is a diagnostic result. It is not a production assembly and must not be reported as one.

## Approvals

Two results can end as "needs review": a pose profile (a converted pose nobody accepted) and a segmentation. The gate rejects their parts with `pose_not_validated` and `segmentation_needs_review`. `approve` records that a person reviewed one of them and lets it pass:

```powershell
python -m modularcharacter approve <workspace> --subject pose --reviewer "<name>" --note "<what was looked at>"
python -m modularcharacter approve <workspace> --subject segmentation --reviewer "<name>"
python -m modularcharacter approve <workspace> --subject segmentation --withdraw
python -m modularcharacter approve <workspace> --subject pose --reviewer "<name>" --reviewed <run>/review/pose_source.png <run>/review/pose_converted.png
python -m modularcharacter approve <workspace> --subject pose --reviewer "test suite" --kind development
```

- `<workspace>` is the asset's job workspace (or its `segmentation` folder). The record is written to `approvals.json` there ([schema](../schemas/approvals.schema.json), version 1.1; 1.0 is still read): who, what kind of approval, when, the note, what review had flagged (the profile's warnings, or the segmentation's review reasons), and the SHA-256 of every file the decision was about: `pose-profile.json`, or the segmentation report with every part file and part record.
- **An approval holds for those files only.** `plan` hashes them again; when one differs or is gone, the approval does not apply and the part is rejected as before. Running `pose`, `extract` or `segment` again therefore ends an approval unless the result is byte for byte the same.
- **Only "needs review" can be approved.** A pose profile that failed, was rejected or does not rest in the target pose is refused, and so is a segmentation that failed, made no parts, has a part that did not keep what the source had, or carries one of `no_labelled_faces`, `optimization_failed`, `face_map_mismatch`, `boundary_cut_not_applied`, `separation_not_completed`, `unknown_part`. Exit code `2`, nothing written. In the gate an approval lifts `pose_not_validated` only for a profile with status `needs_review`, and `segmentation_needs_review` only when preservation passed; `pose_unknown`, `pose_not_target` and every other requirement are untouched.
- Nothing approves by itself: no score, band or setting writes this record. `--reviewer` is required. The name is free text and is not verified; the record shows what somebody claimed, not who they were.
- **An approval is a record of consent, not authentication.** `--kind` says who stands behind it, as stated by whoever ran the command: `human` (the default) for a person who looked, `delegated` for a tool or agent a person let decide, `development` for a stand-in entered while developing or testing, which is no sign-off. Nothing checks the kind either. It is carried as it was given: each approval in the plan has its `kind`, the plan warns of every kind other than `human`, and `export.json` repeats both. A plan or export that rests on a `development` approval says it is not a production result; `export` prints `DEVELOPMENT APPROVAL`. Approvals written before 1.1 have no kind and are reported as `unrecorded`, with a warning, not taken for a person's.
- `--reviewed` names the pictures that were looked at, such as the ones `run` draws when it stops at the gate ([Run](RUN.md)). The record keeps each picture's file name and SHA-256, and the hash of the file it was drawn of when a `pictures.json` beside the picture says so (`reviewed`). A picture of a segmentation that was drawn of a file other than the ones being approved is refused (exit code `2`): it shows an earlier result. For a pose this is not checked, because the pictures are of the model files and the approval is of the profile. The pictures are evidence of what was seen and do not decide whether the approval holds: that depends on `files` alone, so deleting a run folder ends no approval. Without `--reviewed` the list is empty, and the record says nothing about what was looked at.
- An approval changes no result. The pose profile and the segmentation report still say `needs_review`. The plan records the approvals it rests on (`policy.approvals_used`, and `approvals` on each part accepted through one), carries a warning, and gets a different `assembly_id` than a plan the checks alone would have made. Assembly plan schema 1.2 adds these fields, 1.3 the `kind` of each approval.
- One approval per subject and asset. A new one replaces the old; replaced and withdrawn approvals stay in `superseded`.
- A program records the same approval with `decide <run> <request ID> --decision approve`, bound to the request `reviews` listed; `reject` and `request-changes` are written to `review-decisions.json` in the workspace ([schema](../schemas/review-decisions.schema.json), 1.0), are never read by the gate, and withdraw an approval of the same files that stood ([ComfyUI Extension](COMFYUI_EXTENSION.md#recording-a-decision)).
- `approve` does not write over a change somebody else made to `approvals.json` between its reading and its writing: it writes nothing and ends with exit code `1`.
- This is not the experimental override. `--allow-unknown-pose` skips the pose checks for every part and marks the plan as a diagnostic; an approval is a person's decision about one reviewed result, and the default policy stays as it is ([issue #4](https://github.com/devforgood/ModularCharacter/issues/4)). `pose.accept_converted` is the other way to accept a conversion: a setting for a whole run, recorded in the profile, where an approval is per asset and names its reviewer.
- What `validate` sends to review is approved per check, with `--subject validation`, and recorded beside the plan, not in the asset's folder: [Validation](VALIDATION.md#approving-a-check-that-needs-review).

## Determinism

The same parts, target, policy and approvals give the same plan, byte for byte apart from the tool version. Parts are listed in part ID order. `assembly_id` is derived from the policy version, the pose requirement setting, the target profile ID, the part IDs, the IDs of the approvals used and the anchors.

## Limits

- The gate trusts the part records and the target profile. It checks that part files match their recorded hash, not that a file's content matches its record; the assembler fingerprints each part file's armature again.
- Part records keep `compatibility.class: unknown`. Compatibility is relative to a target, so the verdict lives in the plan.
- Missing or duplicate categories (two bodies, no head) and two garments for one place are not checked. That belongs to [assembly](ASSEMBLY.md#garment-slots). One part file under two part IDs is refused (exit code `2`, no plan), unless anchors place the copies.
- Unrigged and rigidly attached parts are rejected unless an anchor was given. Whether an anchor names the right place is not judged.
- The gate assembles nothing; [`assemble`](ASSEMBLY.md) builds a planned plan. Seams and intersections are checked by [`validate`](VALIDATION.md).
- Three real rigs saved again as `.blend`, GLB and FBX, and with their armature's scale applied, were the same skeleton; six other characters, two of them on the same bones, were not ([results](REAL_CHARACTER_RESULTS.md#skeleton-identity-with-fingerprint-v2)). Rigs exported by other tools than Blender were not tried (KI-20).
