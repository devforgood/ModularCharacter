# Converting a Part to Another Skeleton (design)

**Status: stages 0 to 4 are done, a check of stage 3 on real parts of two assets apart; what exists is described in [Converting a Garment](CONVERSION.md).** The project owner settled questions Q1, Q2 and Q3 as recommended on 2026-12-28 ([section 13](#13-questions-for-the-owner)), and the gate says since then how large both skeletons are ([Compatibility Gate](COMPATIBILITY.md#what-a-rejection-says)). On 2026-12-29 the owner also asked for limbs to be fitted, which this design had left out ([section 8](#8-fit)). What stage 3 left open, approved crossings between other parts, was built on 2026-12-30. Stage 5 does not exist yet ([section 11](#11-stages)). It is the design asked for by [issue #34](https://github.com/devforgood/ModularCharacter/issues/34): a way for a garment that was skinned to one skeleton to be worn on another, by giving it the skin weights of the body it is to be worn on. It answers the questions the [measurement of 2026-12-24](REAL_CHARACTER_RESULTS.md#parts-of-different-characters-on-one-skeleton) left open, and lists what the project owner has to decide before code starts ([section 13](#13-questions-for-the-owner)).

**Written on 2026-12-24 against the pipeline of that day, and checked against main on 2026-12-28.** The measurements of [section 2](#2-what-was-measured-for-this-design) were not made again. What changed in between and bears on this page:

- More than 8 bones on a vertex is now a check of its own in validation, `bone_influences`, which ends `needs_review` and which a person can approve ([Validation](VALIDATION.md#approving-a-check-that-needs-review)). Where [section 6.3](#63-what-is-measured-and-reported) reports influences, a converted part meets that check like any other part.
- Completing a body that is missing under its clothes has its own work and its own records under issue #38 ([Body Reconstruction](BODY_RECONSTRUCTION.md)). The finding of [section 2.1](#21-how-far-a-garment-lies-from-another-characters-body), that a garment takes wrong weights where the reference body is not there, is a reason to convert onto a completed body once one exists; this page still completes nothing itself.
- Unreal Engine 5.9 has been run on exports since ([Unreal Verification](UNREAL_VERIFICATION.md)), and two real characters reached an export on the owner's approvals. No converted part existed when this was written; two have been imported since ([stage 4](#11-stages)).
- `run --part` chooses parts and a rejection by the gate names the bones that differ ([Roadmap](ROADMAP.md#order-of-work)), which the 2026-12-24 measurement listed as missing.

Words used here: the **garment** is the part to be converted; the **source skeleton** is the one its author skinned it to; the **target skeleton** is the one of the character it is to be worn on; the **reference body** is the body part of the target character whose weights the garment receives.

## 1. Summary of the decisions

| | Decision | Section |
|---|---|---|
| 1 | Conversion is a command of its own, `convert`, that a person gives for one part and one target. `plan`, `assemble` and `run` never convert anything by themselves, and no setting makes them. | [3](#3-the-path) |
| 2 | The result is a new derived asset with its own workspace, part file, part record and conversion record. The source part file is read and never written; its hash is checked before and after. | [3](#3-the-path) |
| 3 | The garment is bound to the **target character's skeleton**, not to a canonical one. A canonical skeleton would later be one more target of the same mechanism. | [13](#13-questions-for-the-owner), Q1 |
| 4 | The gate never calls a converted part `exact`. It gets the class `converted`, which is accepted only with a conversion record whose hashes hold and a person's approval of that conversion. | [3.4](#34-what-the-gate-does-with-it) |
| 5 | Size is brought together by one uniform scale inside the conversion, measured from the two skeletons and recorded. Extraction does not change sizes. The gate reports the size ratio. | [4](#4-what-is-measured-before-anything-is-transferred) |
| 6 | The transfer itself needs no bone correspondence: the weights come from the reference body and are already in the target's bones. A correspondence is needed for what the garment's own bones say, and there a person's mapping file is the authority; landmarks check it, a proposal helps to write it, names decide nothing. | [5](#5-bone-correspondence) |
| 7 | First method: weights of the nearest point of the reference body's surface. No proxy, no heat weights, no filling in. | [6](#6-the-transfer) |
| 8 | A conversion ends `needs_review` or `failed`. The first implementation never ends `passed`. Failures cannot be approved. | [7](#7-acceptance-and-review) |
| 9 | An approval is of the converted file, and through the record of the pair garment and reference body. It is given once and holds in every assembly that uses that file. A crossing between two part files that a person accepted is kept as a baseline of that pair. | [7.3](#73-what-an-approval-is-bound-to), [7.4](#74-a-baseline-of-a-pair-of-part-files) |
| 10 | Fit is measured and reported, not corrected, but for the length and direction of the limbs where a person asks for it (since 2026-12-29). Other shape fitting, automatic rigging and completing a body are not part of this. | [8](#8-fit) |
| 11 | `layer_follow` is not adopted. Hidden body faces can be measured and exported as metadata later, as its own work. Rigid parts stay with anchors. | [9](#9-side-topics) |

## 2. What was measured for this design

Measured on 2026-12-24 with Blender 4.5.18 on the six characters of [Results on Real Characters](REAL_CHARACTER_RESULTS.md#parts-of-different-characters-on-one-skeleton), numbered as there, from the workspaces that measurement left. Two small scripts that only read were written for it and are not in the repository. **None of these are figures of the pipeline, nothing was converted or assembled, and no person looked at a picture.** All parts are the A-pose copies the pipeline made from T-pose files with `pose.accept_converted: true`; nobody reviewed those conversions. Unreal Engine was not run.

### 2.1 How far a garment lies from another character's body

For a garment of one character and the body part of another: the garment was scaled by the ratio of the skeleton heights (lowest to highest joint), stood on the same ground, and the middle between its hip joints put over the body's. For every garment vertex the distance to the nearest point of the body's surface was taken, as a share of the target skeleton's height. "Inside" is a vertex behind the body's surface by the face normal there. "Other limb" is explained below.

| Garment | Body | Scale | Vertices | Median | 90 % within | 99 % within | Farthest | Farther than 0.02 | Farther than 0.05 | Inside | Other limb |
|---|---|---|---|---|---|---|---|---|---|---|---|
| top of 1 | **its own body** | 1 | 2,183 | 0.028 | 0.081 | 0.109 | 0.125 | 61 % | 27 % | 18 % | 12.2 % |
| bottom of 1 | **its own body** | 1 | 2,340 | 0.032 | 0.083 | 0.096 | 0.106 | 67 % | 35 % | 37 % | 11.7 % |
| shoes of 1 | **its own body** | 1 | 3,252 | 0.031 | 0.077 | 0.091 | 0.093 | 66 % | 27 % | 42 % | 0 % |
| outfit of 2 | body of 1 | 2.074 | 3,465 | 0.021 | 0.085 | 0.114 | 0.131 | 52 % | 28 % | 22 % | 8.7 % |
| outfit of 2 | body of 6 | 1.024 | 3,465 | 0.013 | 0.047 | 0.078 | 0.117 | 31 % | 8.8 % | 14 % | 3.1 % |
| clothing cut from 5 | body of 6 | 1.034 | 6,298 | 0.013 | 0.035 | 0.050 | 0.059 | 32 % | 1.1 % | 17 % | 15.4 % |
| top of 1 | body of 6 | 0.494 | 2,183 | 0.018 | 0.041 | 0.059 | 0.065 | 44 % | 4.8 % | 15 % | 12.4 % |
| bottom of 1 | body of 6 | 0.494 | 2,340 | 0.011 | 0.023 | 0.032 | 0.035 | 18 % | 0 % | 32 % | 8.0 % |
| shoes of 1 | body of 6 | 0.494 | 3,252 | 0.008 | 0.020 | 0.026 | 0.029 | 10 % | 0 % | 10 % | 0 % |

What this shows:

- **A character's own clothes lie farther from its own body than from another character's.** The first three rows are the control: character 1 as its author made it. Half of its top is more than 0.028 of the height from its own body (about 5 cm on an adult), a quarter more than 0.05. The reason is the body, not the clothes: of character 1's body surface, 0.3 % and 0.6 % lie in the two tenths of its height where hips and upper thighs are (character 6: 7.3 % and 11.3 %), and next to none lies near the centre line at chest height (0.0 % and 0.4 % of the area within 0.12 of the height from the centre line, against 1.3 % and 12.4 % for character 6). **The author left out the body under the clothes.** The measurement of 2026-12-24 found the same for character 2 by eye. A limit on "distance to the body" that this character's own outfit fails cannot be the test of whether a garment lies on a body.
- **Weights taken from a body that is not there are the weights of whatever is nearest.** "Other limb" compares, for each garment vertex, the limb its author weighted it to most (left arm, right arm, left leg, right leg or trunk, found by the [pose classifier](POSE_CLASSIFICATION.md) from positions and hierarchy, without names) with the limb the nearest body point is weighted to most. On character 1's own body, 213 of the top's 2,183 vertices that its author put on the trunk are nearest to an arm, and 111 of the bottom's vertices are nearest to the opposite leg. Neither would be right for a garment.
- **On a whole body (character 6) the garments of others lie closer:** medians of 0.008 to 0.018, and three of five garments have no vertex or 1 % of vertices farther than 0.05.
- **"Other limb" does not fall to zero where nothing is wrong.** A vertex at the hip that its author gave mostly to the pelvis and the body gives mostly to the thigh counts, though both are sound. Of the bottom of 1 on body 6, 176 of the 188 disagreeing vertices are of that kind (trunk against leg) and 7 are a leg against the opposite leg. The figure has to be split by kind before it says anything ([section 6.3](#63-what-is-measured-and-reported)).
- A sixth to two fifths of the vertices lie inside the body in every row. A uniform scale does not make another character's garment fit.

Not measured: a garment on its own body where that body is whole. None of the six has one (5's body part is what shows outside its clothes, 6 has no clothes).

### 2.2 Which bones correspond, without names

A simple matcher was tried on the skeleton profiles: the roots are matched, then at each matched pair the children are matched one to one by the nearest joint, each skeleton scaled to its own height. Names were read only afterwards, to score it: the six rigs come from one tool and share names, so the names are the answer key here.

| Skeletons | Bones | Matched | Right by the key | Wrong | Without counterpart | Upper arms, forearms, thighs, calves |
|---|---|---|---|---|---|---|
| 1 and 2 | 67 and 67 | 67 | 55 | 12, all fingers | none | 8 of 8 |
| 5 and 6 | 65 and 65 | 65 | 25 | 40, fingers and what hangs on them | none | 8 of 8 |
| 1 and 6 | 67 and 65 | 65 | 53 | 12, fingers | two eye bones of 1 | 8 of 8 |
| 4 and 1 | 69 and 67 | 67 | 31 | 36 | the two sleeve bones of 4 | 8 of 8 |
| 3 and 1 | 69 and 67 | 44 | 30 | 14 | 25 of 3, 23 of 1 | 6 of 8 |
| 3 and 4 | 69 and 69 | 8 | 1 | 7 | 61 and 61 | 0 of 8 |
| 6 and its GLB copy | 65 and 65 | 65 | 65 | 0 | none | 8 of 8 |

- The pose classifier found both upper arms, forearms, thighs, calves and a spine of three bones on all seven skeletons.
- **Matching by structure and position is not reliable enough to decide anything.** It confuses fingers on every pair, and one extra pair of bones near the root (the ribbon bones of 3) derails everything below it. It can draft a mapping for a person to correct. It cannot be one.
- The limbs, which are what the classifier's landmarks describe, came out right wherever the matching got that far.

### 2.3 What the reference projects do

Read on 2026-12-24 at the commits the issue names ([section 14](#14-sources)). None of the three puts a garment that was rigged for one skeleton onto another. All three skin one character mesh, clothes included, by copying weights from a stand-in surface: a template body posed into the character, or a closed remesh of the character itself with heat weights. None reports a distance limit or a fit measure for the copy, and the one with pass limits has them for unweighted vertices, weight sums, influences, left-right difference, volume change and edge stretch in test poses. So there is no verified garment fitting to take over, as the issue says, and no figure to borrow for "close enough".

## 3. The path

### 3.1 The command

```powershell
python -m modularcharacter convert <garment workspace> --part <part ID> `
    --target <target workspace> --body <part ID of the reference body> `
    [--mapping bones.json] [--scale <factor>] [--check]
```

- It is the only way a conversion happens. `plan` compares records and does not open Blender; it will not start a conversion, propose one as accepted, or accept an unconverted part because one would be possible. `run` calls `convert` since stage 3, and only by naming the part and the target on the command line of that run, never by a setting that applies to every run.
- There is no `conversion.enabled` setting. A `conversion` section of the configuration file holds the method's settings only ([section 6.4](#64-settings)).
- `--check` measures the preconditions of [section 4](#4-what-is-measured-before-anything-is-transferred) and writes nothing but a report to the terminal and, with `--output`, to a file. It is how a person finds out what a conversion would rest on.
- One part and one target per call. A converted part is converted for one target skeleton and one reference body.
- Exit codes as elsewhere: `0` converted (the result still needs review), `1` the conversion failed, `2` bad input or a precondition that refuses.

### 3.2 What it writes

A derived asset, as [pose conversion](POSE_CONVERSION.md) writes one:

```text
<output_root>/asset-<derived>/
    manifest.json        derived_from: the garment's asset; stage `conversion`
    conversion.json      the conversion record (below)
    parts/part-<derived>-<8 hex>.blend    the garment, scaled, bound to a copy of the target's armature
    parts/part-<derived>-<8 hex>.json     its part record
    skeletons/skeleton-<target profile ID>.json    profile kind `converted`
    pair-baseline.json   garment against reference body, at rest (section 7.4)
    review/conversion.blend   for a person; nothing reads it back
```

- The derived asset ID is `asset-` and 16 hex digits of a hash over: the conversion algorithm's version, the SHA-256 of the garment's part file, the SHA-256 of the reference body's part file, the target skeleton's profile ID, the SHA-256 of the mapping file or none, and the settings. The same inputs give the same ID and the same workspace; any other input gives another. A `.blend` does not hash the same twice, so the ID cannot come from the output.
- **The source is not written.** `convert` loads the garment's part file into an empty scene, works on what it loaded, and saves under the derived asset. It hashes the garment's and the reference body's part files before it starts and after it has saved, and fails when either changed.
- **The derived part keeps everything but its binding**, and its size by the recorded scale. After saving, the file is read again and compared with the source part as `segment --separate` compares its parts with their source: vertex and face counts, positions (through the recorded scale and offset), UVs, custom normals, colour attributes, materials, shape keys. A difference fails the conversion and the output is removed.
- A failed conversion keeps `conversion.json` with the reasons and no part file.

**The conversion record** (`conversion.json`, a new schema) holds everything needed to say afterwards that the author's skinning was replaced, by what and from what:

| Field | Content |
|---|---|
| `conversion_id`, `algorithm_version`, `tool_version`, `blender_version` | What made it |
| `status`, `reasons` | `needs_review` or `failed`, with the sentences |
| `source` | Garment: asset ID, part ID, part file SHA-256, skeleton profile ID and both fingerprints, pose profile ID with its status and any approval it rested on (ID and kind) |
| `target` | Target skeleton profile ID and both fingerprints; reference body: asset ID, part ID, part file SHA-256; the target asset's pose profile likewise |
| `author_skinning` | `replaced`. Per source deform bone that carried weight in this part: how many vertices, the sum of their weights, and what the mapping says of the bone. This is the list of what the author's skinning was |
| `method`, `settings` | The method's name and every setting, defaults included |
| `scale`, `offset` | The factor, where it came from (`skeleton_height` with both heights, or `given`), and the translation applied |
| `mapping` | The mapping file's name and SHA-256 and who reviewed it, or how the bones were taken to correspond without one |
| `preconditions`, `measurements`, `trial` | Sections [4](#4-what-is-measured-before-anything-is-transferred), [6.3](#63-what-is-measured-and-reported) and [7.1](#71-the-tests) |
| `output` | The converted part's ID and file SHA-256 |

### 3.3 Skeleton profile and fingerprints

The converted garment is bound to a copy of the target's armature, so the skeleton in its file **is** the target skeleton: same deform bones, same hierarchy, same rest transforms. Its fingerprints are the target's, and by the rule of [Skeleton Fingerprint](SKELETON_FINGERPRINT.md#profile-id) so is its profile ID.

- The derived workspace gets its own profile record with `profile_kind: converted` (a value the schema has had from the start and no code writes), `source_asset_id` the derived asset, and two new optional fields: `converted_from` (the source skeleton's profile ID) and `conversion_id`.
- **The fingerprints do not say that a part was converted, and must not be made to.** A fingerprint describes a skeleton. Changing it for a converted part would make the same skeleton two skeletons and break the shared-skeleton assembly the conversion exists for. That a part was converted is said by its part record (`rig.conversion`, which the part schema already has as an empty object) and by the conversion record, and the gate reads both.
- The part record: `rig.status: skinned`, the target's profile ID and fingerprints, `rig.conversion` with the conversion ID, method, and the IDs and hashes of the source part and the reference body; `source_asset_id` the derived asset; provenance naming the part it was made from. `compatibility.class` stays `unknown` as on every part record, because the verdict belongs to a plan.
- **Pose profile.** Both assets must have a pose profile the gate would take today ([section 4](#4-what-is-measured-before-anything-is-transferred)). The converted part rests on the target's bones, so its record carries the target asset's pose profile ID, status and label, and the gate checks the pose requirement for it against the target asset's workspace, approvals included. The source's profile, and an approval it rested on, are in the conversion record. Nothing here is an override of the pose requirement, and `--allow-unknown-pose` has no counterpart in `convert`.

### 3.4 What the gate does with it

For a part that was **not** converted nothing is loosened: another skeleton is `incompatible` with `skeleton_structure_mismatch` or `bind_pose_mismatch` as today. `convertible` was not produced in the first stage. A class in a plan has to rest on what the gate can check from records, and whether a part can be converted depends on measurements that need Blender. From the stage that brings mapping files ([section 11](#11-stages)) the gate may give `convertible`, still rejected, with a new reason code `conversion_required`, when a reviewed mapping from the part's skeleton to the target exists; that tells a person the next step and accepts nothing.

For a part whose record has `rig.conversion`:

| Class | When | Reason code |
|---|---|---|
| `converted` (accepted) | The conversion record is in the part's workspace and describes this part file by its SHA-256 and this target skeleton; the skeleton comparison that gives `exact` holds; the record's status is `needs_review` and an approval of the conversion stands for the files as they are | none |
| `converted` (rejected) | As above, and nobody approved it | `conversion_needs_review` |
| `unknown` | The record is missing, is of a version this tool does not read, or does not describe this file | `conversion_record_missing`, `conversion_record_unsupported`, `conversion_record_mismatch` |
| `incompatible` | The record's status is `failed` | `conversion_failed` |
| as for any part | It was converted for another skeleton than the plan's target | `skeleton_structure_mismatch` or `bind_pose_mismatch`, as today |

- **A converted part is never `exact`**, although its fingerprints equal the target's. The gate looks at `rig.conversion` before it compares fingerprints.
- `converted` joins `exact` and `anchored` as an accepted class, as `anchored` did: plans without a converted part are judged as before and keep their IDs, so the policy version stays `same-skeleton-v2`. The `assembly_id` of a plan with a converted part includes the conversion IDs.
- Every other requirement applies to a converted part unchanged: category, weights, coordinate system, unit scale, pose, file hash.
- A plan warns when a converted part is planned without its reference body. The skeleton is right either way; how the garment sits on another body of the same skeleton was not looked at by anybody. Whether that should reject is question Q9.
- A limit that exists today stays: the gate trusts part records. A record edited by hand to drop `rig.conversion` would be taken for `exact`, as a record edited to claim another fingerprint is today.

### 3.5 What the plan and the export record

- **Assembly plan** (next minor version): on a converted part, `conversion` with the conversion ID, method, source part ID and SHA-256, reference body part ID and SHA-256, mapping SHA-256, and the approval it was accepted through with its kind; `policy.conversions_used`; a warning sentence per converted part: "Skin weights of part X are not its author's: they were taken from body Y by method M." A conversion or an approval of kind `development` is marked as today's approvals are, and the plan says it is no production result.
- **Export manifest** (next minor version): `conversions`, one entry per converted part with the same fields and the conversion's algorithm and tool versions; on each exported mesh `skinning: author` or `skinning: transferred`; the warning repeated. `export` prints it, as it prints approvals.
- `validated` keeps its meaning: what `validate` found. A converted part does not make an export unvalidated by itself, as a part accepted through a pose approval does not; the manifest says separately what was converted and who approved it.
- What Unreal Engine does with a converted part was unverified until `tools/verify_unreal.py` had been run on one ([stage 4](#11-stages)).

## 4. What is measured before anything is transferred

`convert` measures these first and `convert --check` reports them without converting. "Refuses" is exit code `2`: nothing is written and nothing can be approved.

| | Measured | Result |
|---|---|---|
| Records | Both part files have the SHA-256 of their records; the garment is `skinned` with full weights; the reference body is a part of category `body`, skinned, with full weights, and is `exact` for the target skeleton by the gate's own comparison | refuses otherwise |
| Coordinate system, unit scale | Equal and known, as the gate requires | refuses otherwise |
| Pose | Both assets have a pose profile the gate would accept: `passed` and `a_pose`, or `needs_review` with a standing approval | refuses otherwise. A profile accepted through an approval is named in the record with the approval's kind |
| Rigid by weights | The share of the garment's vertices that are weighted to one bone alone | refuses when the whole part is on one bone: such a part is hung on a bone a person names ([section 9.3](#93-rigid-parts)), not bent to a body |
| Size | Height of each skeleton, lowest to highest joint, and the ratio | recorded; decides the scale |
| Bind pose | With the garment's skeleton scaled and placed as the garment will be: for the limb joints the classifier finds on both, and for every bone pair a mapping gives, the distance as a share of the height | recorded; shown to the reviewer |
| Whether the garment lies on the body | The distances of section 2.1, after scale and placement: median, the 90 % and 99 % marks, the farthest, the shares farther than two marks, the share inside | recorded; findings above the marks; no limit refuses yet |
| Whether there is a body under the garment | The share of the garment's vertices whose nearest body point lies on an open edge of the body, and the body's surface area in the garment's height range against the garment's | recorded; a finding when the body ends under the garment |

**Size.** The six characters stand 0.162 to 3.687 scene units high under one `unit_scale` of 1.0. Three places could bring sizes together:

- *Extraction* could scale every asset to a common height. Rejected: it changes what the author made without anyone asking; it would move every bind pose, so every existing workspace would need a new fingerprint version; and it guesses that a character of twice the height is a matter of units and not a giant. [KI-4](KNOWN_ISSUES.md) already says source units cannot be recovered from the file.
- *The gate* could accept a part whose skeleton matches after scaling. Rejected: nothing matches after scaling (the closest pair is still 0.027 of the height apart), and a gate that scales would be a gate that converts.
- *The conversion* scales, and this is the decision: one uniform factor, target height over source height, applied to the derived copy of the garment before the transfer, recorded with both heights. A person can give the factor instead (`--scale`), recorded as `given`. No scale per axis and, unless a person asks with `--fit-limbs`, no scale per limb: that is fitting ([section 8](#8-fit)).

The gate **reports** size, and that part needs no conversion: every plan entry for a skinned part records the two heights and their ratio, which today hide inside `bind_pose_mismatch`. A reason code `skeleton_size_mismatch` is given beside `bind_pose_mismatch` when the ratio is outside a band around 1. It accepts and rejects nothing by itself, since the part is rejected already; it turns "bones rest in different places" into "this character is 2.07 times the size of the target". The band (0.9 to 1.1 as a start) is uncalibrated; the six give ratios of 1.02 and 1.03 for the pairs of like size and 2.07 and beyond for the others.

A factor far from 1 is recorded as a finding (`scale_large`), not refused. Character 4 at 0.162 would be scaled 11 to 23 times; that is very likely a matter of units, and a person should see it said.

**Placement.** After scaling, the garment is moved so that its skeleton stands on the target's ground and the middle between its hip joints lies over the target's. Both come from the classifier's landmarks. The translation is recorded. Without landmarks on either skeleton `convert` refuses: there is then no humanoid to speak of, and the pose requirement would not have passed.

**Why no distance limit refuses yet.** Section 2.1: a character's own clothes fail any limit that would mean something, because its body is missing under them. A limit has to be set on garments that reviewers accepted and rejected, and there are none. Until then the figures are recorded, the marks (0.02 and 0.05 of the height) only choose what the finding says, and the default verdict is `needs_review` whatever they are. They are labelled `uncalibrated-v1` as the pose thresholds are.

## 5. Bone correspondence

### 5.1 Where a correspondence is needed, and where not

The transfer takes weights from the reference body, and those are weights on the target's bones. **Nothing has to be said about which source bone is which target bone for the transfer to work**, and so no name and no guess enters the weights. This is the main reason to take the target character's skeleton, and its body, as the target.

A correspondence is needed for three things about the garment's own skinning:

1. **Bones the target does not have.** Characters 3 and 4 each have two bones the others lack (ribbons, sleeves). A garment vertex its author gave to such a bone will follow the body after conversion; the ribbon stops moving by itself. That has to be said, per bone, and a person has to have accepted it.
2. **The witness.** The author's weights are the only independent evidence of how the garment was meant to move. Comparing them with the transferred weights, bone by bone, needs to know which bone is which.
3. **Anything carried per bone later** (a canonical skeleton, animation).

### 5.2 Who decides

| Source | Role |
|---|---|
| Equal structural fingerprints | The source and target skeletons have the same deform bones under the same names in the same hierarchy. This is the project's existing rule for "the same bones", and it is not names alone: the hierarchy is hashed with them. For such a pair (1 with 2, 5 with 6) the correspondence is the identity and no mapping file is needed. It is still checked against the landmarks |
| A person's mapping file | **The authority** wherever the structures differ. `convert` refuses such a pair without one |
| Landmarks of the pose classifier | **A check, never a source.** They name twelve joints and give eight limb bones and a spine. A mapping, or an identity by fingerprint, that puts a bone the classifier finds as the left upper arm onto anything but the target's left upper arm is refused |
| A proposal by structure and position | **A draft for a person.** `convert --propose-mapping` writes a mapping file with every pair it would guess and the evidence for each. Section 2.2 is why it is no more than that |
| Bone names | **Shown, never used.** The draft has a column that says whether two names are equal after what Unreal would strip, because a person reading it wants to know. No code path takes a pair because of it |

The mapping file (a new schema, written by a person like the anchors file):

```json
{
  "schema_version": "1.0",
  "source_skeleton_profile_id": "skeleton-<id>",
  "target_skeleton_profile_id": "skeleton-<id>",
  "reviewed_by": "<name>",
  "bones": [
    {"source": "Bone07", "target": "Bone07"},
    {"source": "Ribbon1", "target": null, "policy": "drop", "note": "hangs from the collar"}
  ]
}
```

- Both profile IDs are required, and a file for other skeletons is refused, as an anchors file for another target is.
- `reviewed_by` is required and is free text nobody verifies, as a reviewer's name is. A draft from `--propose-mapping` has it empty and is refused until a person fills it in. The draft's evidence columns (`role` from landmarks, `distance`, `names_equal`) are kept in the file and ignored when it is read.
- Every source deform bone that carries weight in the part being converted must be listed. A bone that is missing refuses the conversion: an unmapped bone is never dropped by leaving it out.
- The record keeps the file's name and SHA-256, and the derived asset ID depends on it.

### 5.3 Bones without a counterpart

A source bone mapped to `null` needs a `policy`:

- `drop`: its vertices take the body's weights like all others. The record lists the bone, its vertices and the weight they had on it; the conversion gets the finding "N vertices were weighted to a bone the target does not have; they now follow the body", and the review pictures mark those vertices.
- There is no policy that adds the bone to the target skeleton. A target with two more bones is another skeleton: another fingerprint, and every other part of that character stops being `exact`. Giving a target character extra bones for a garment is the same kind of work as the [cape and skirt bones](POSE_CONVERSION.md#cape-bones) of pose conversion, on the whole target asset, and is not part of this design.

For a pair with equal structural fingerprints there is no such bone by definition.

### 5.4 Parts that are not skinned

`convert` refuses a part whose rig status is not `skinned`. A part without weights has no skinning to replace and no shape that should bend with a body; it goes by an [anchor](ASSEMBLY.md#anchors-for-rigid-parts), as today ([section 9.3](#93-rigid-parts)).

## 6. The transfer

### 6.1 Candidates

| | Method | Verdict |
|---|---|---|
| A | **Nearest surface.** For each garment vertex, the nearest point of the reference body's surface; the weights of that face's corners blended by where the point lies in it | **First.** One step, deterministic, every vertex can say where its weights came from and from how far. Wrong where the body is far or missing, and says so by the distance |
| B | **Nearest surface, kept only where it can be trusted, the rest filled in over the garment.** A match counts when it is close and the two surfaces face the same way; vertices without one get weights spread from their neighbours along the garment's own surface. Known from the literature on skin weight transfer for garments ([section 14](#14-sources)) | **Second**, as a named method of its own, after A has figures on real garments. The filled share is reported and such a result is never passed without a person |
| C | **Distribution over a bone family.** Weights from a body with fewer bones are split among the target bones that cover one source bone's region, by distance to each bone (the MIT reference does this from a template body to a rig with twist bones) | **Not needed here.** The reference body already has the target's bones, twist bones included. It would be needed with a template body or a canonical skeleton |
| D | **Stand-in and heat.** A closed remesh of body and garment together, automatic weights on it from the bones, copied back by nearest surface (two of the references) | **Later, and it is automatic rigging.** It does not use the body's authored weights at all, so it is the candidate for a target whose body is missing under the garment. It needs its own measures: whether the remesh lost a piece, whether the heat solve covered it. A way to choose between D and A is to run both and compare what the test poses do to each, which the pipeline can already measure |
| E | **Keep the author's weights, move the bones.** Where the bones correspond one to one, pose the garment's own skeleton onto the target's joints, bake, and bind to the target by the mapping | **Not for the first stages.** It preserves the author's skinning, which speaks for it, but it changes the garment's shape by bones: it is fitting. One reference notes that turning the trunk bones of a template threw hips and shoulders 15 to 44 cm off. It belongs to [section 8](#8-fit), where the half of it that moves the shape was built since |

Method A is written with the pipeline's own surface queries (the ones the crossing measurement uses), not with Blender's data transfer modifier: the distance, the face and the side are needed for every vertex, and the result must not depend on a modifier's defaults.

### 6.2 What method A does

1. Load the garment's part file and the reference body's part file into an empty scene. Scale and place the garment ([section 4](#4-what-is-measured-before-anything-is-transferred)); the scale is applied to the mesh data so the object carries none.
2. For each garment vertex find the nearest point on the body's surface and blend the weights of the corners of that face.
3. Keep the `max_influences` largest weights of each vertex, drop weights under `min_weight`, and make the rest sum to 1. How many weights and how much weight each step took is counted and reported.
4. Remove the garment's own armature and vertex groups, bind the mesh to a copy of the target's armature, and write the weights.
5. Save, read again, and compare ([section 3.2](#32-what-it-writes)).

Nothing is smoothed, filled in or corrected. A vertex far from the body gets the weights of the nearest point all the same; the record says how far it was, the picture shows it, and a person judges it. Leaving such vertices unweighted would only move the question to a later stage that fails on unweighted vertices.

Step 3 is not "silently fixing" an asset: these weights are the pipeline's own, made here, and the limits are settings that are recorded. The author's weights of other parts are still never cut ([Validation](VALIDATION.md#what-an-engine-will-change)).

### 6.3 What is measured and reported

All in `conversion.json` under `measurements`, and the main ones in the finding sentences:

| Figure | Meaning |
|---|---|
| `transfer_distance` | The distribution of section 2.1 for the vertices as transferred: median, 90 %, 99 %, farthest, shares beyond each mark, share inside the body |
| `far_vertices` | Count and share beyond the outer mark, and the bones they were given to, most first |
| `unweighted_vertices` | Vertices without weight after step 3. Must be 0 |
| `influences` | Bones per vertex before the cut: the largest number and the count of vertices at each number; how many vertices lost a weight to `max_influences` and the largest weight lost. Unreal keeps 8 by default ([issue #21](https://github.com/devforgood/ModularCharacter/issues/21), [KI-21](KNOWN_ISSUES.md)) |
| `small_weights` | Weights dropped under `min_weight`, and the largest sum dropped on one vertex |
| `author_bones` | The table of [section 3.2](#32-what-it-writes): what the author's skinning was |
| `limb_agreement` | Author's limb against transferred limb per vertex (section 2.1), split by kind: **opposite side** (left against right), **arm against leg**, **limb against trunk**. With a mapping, also per bone: the share of each vertex's weight that sits on corresponding bones before and after |
| `dropped_bones` | Section 5.3 |
| `rigid_pieces` | Connected pieces of the garment that the author had on one bone alone (buckles, plates), and how many of them now bend: more than one bone with weight over a small share |
| `weight_symmetry` | Left against right, as [validation](VALIDATION.md#compound-poses) measures it, for the author's weights and the transferred ones |
| `preservation` | The comparison after reading the file again |

### 6.4 Settings

The `conversion` section of the configuration file, every value recorded in each conversion and part of the derived asset ID:

| Setting | Start value | Note |
|---|---|---|
| `method` | `nearest_surface` | The only one at first |
| `max_influences` | 8 | Unreal's default limit |
| `min_weight` | 1/255 | One step of a weight stored in 8 bits |
| `distance_marks` | 0.02, 0.05 of the height | Choose what a finding says. Uncalibrated; refuse nothing |
| `size_ratio_band` | 0.9 to 1.1 | For `scale_large` and the gate's `skeleton_size_mismatch`. Uncalibrated |

### 6.5 What fails and what is reviewed

**Fails (`failed`, exit code `1`, never approvable, no part file kept):**

- a vertex without weight, a weight that is not a finite number, or weights that do not sum to 1 within `validation.weight_sum_tolerance` after step 3;
- a weight on a bone that is not a deform bone of the target;
- the file read again is not the garment: a count, a position, a UV, a normal, a material or a shape key differs beyond the recorded scale;
- the source part file or the reference body's file changed while it ran;
- the armature in the output is not the target skeleton by the gate's comparison;
- the follow test of [section 7.1](#71-the-tests) fails.

**Refuses (exit code `2`, before anything is done):** the preconditions of section 4, a missing or unreviewed mapping where one is needed, a mapping the landmarks contradict.

**Needs review: everything else, always.** Far vertices, vertices inside the body, limbs that disagree, dropped bones, rigid pieces that bend, a large scale, a tear in a test pose. Each is a finding with its figures. No figure makes a conversion pass.

## 7. Acceptance and review

### 7.1 The tests

`convert` puts the converted garment and the reference body on the target skeleton in memory and measures them the way [`validate`](VALIDATION.md) measures an assembly, with the same code and the same settings:

- **Follow.** Every root bone shifted; a vertex that lags fails the conversion.
- **Bend.** Each weighted bone turned by `bend_degrees`; a torn mesh by the [tear limits](VALIDATION.md#folds-and-tears) is a finding and a picture.
- **Compound poses.** The four poses, with the crossings of garment and body in each beside those at rest.
- **Crossing at rest** of garment and body, with faces, area, reach and bones.

And once more **on the garment as its author made it**: the source part on its own skeleton, read only, in the same bend test and the same four poses, which the classifier finds on its skeleton as on the target's. That gives each figure a reference of its own: the largest change of an edge, the edge-change marks and the tear counts of the author's skinning beside those of the transferred one, pose by pose.

- This comparison is the main thing a reviewer is given, because it does not rest on a limit nobody has calibrated. The compound poses are still [measured and not judged](VALIDATION.md#compound-poses); they stay so here.
- A garment that deforms no worse than its author's skinning in every test is not thereby passed. Whether that could become a rule is question Q7.
- `validate` runs on the real assembly afterwards as on any other, and nothing in it is skipped or loosened for a converted part.

### 7.2 Verdict and pictures

`conversion.status` is `needs_review` or `failed`. The first implementation has no `passed`.

`convert` writes `review/conversion.blend` and, where Blender can render, a sheet of pictures listed in the record with their hashes and the hash of the file they were drawn of:

| Picture | Shows |
|---|---|
| Rest, front, side and back | The garment on the reference body, textured |
| Distance | The garment coloured by transfer distance: white near, yellow at the inner mark, red beyond the outer |
| Limbs | Vertices whose limb changed, coloured by kind; vertices of dropped bones; rigid pieces that now bend |
| Bones | The garment coloured by the bone each vertex is weighted to most, beside the same picture of the source part under the author's weights |
| The four compound poses | Garment and body in each pose, and the source part in the same pose on its own skeleton beside it |
| Worst bend | Only when a mesh tears: as `validate` draws it |

They are evidence of what was looked at and decide nothing. A vertex under another surface does not show in a picture; the `.blend` is there for that.

### 7.3 What an approval is bound to

```powershell
python -m modularcharacter approve <derived workspace> --subject conversion --reviewer "<name>" --reviewed <picture> [...]
```

- A third subject beside `pose` and `segmentation`, in the derived asset's `approvals.json`, with the same rules: only `needs_review` can be approved, `--reviewer` is required, `--kind` is carried, an approval changes no result, and `decide` records the same thing for a program. **Pictures are required**, as for a tear: a conversion is not approved unseen.
- **The files it holds for:** `conversion.json`, the converted part file and its part record. The conversion record holds the SHA-256 of the garment's source part, of the reference body's part file and of the mapping file, so the approval is of that garment, on that body, by that method, with those settings; converting again with anything changed gives another derived asset that nobody approved.
- **It is given once.** Every plan that takes the converted part is accepted through the same approval, whatever else is in the plan.
- When the reference body's part file changes later (the target is extracted again), the converted part is still the file that was approved, and it still fits the target skeleton if that did not change. The gate then warns that the body it was converted against is no longer the file in the workspace. Whether that should reject is part of Q9.
- `reviews` and `decide` gain the subject `conversion` with scope `asset` ([ComfyUI Extension](COMFYUI_EXTENSION.md#review-requests)). That is a later stage, and until then a conversion is approved with `approve` from a terminal.

**How the number of reviews grows.** A conversion is reviewed once per garment and reference body. With *G* garments and *B* bodies to wear them that is at most *G × B* reviews, and each is of one garment on one body, not of a whole character. What is avoided is a review per assembled file: today one two-asset assembly needed four approvals, and the same two parts with a third part would need its own. The honest reading of *G × B* is that it is small only when *B* is small: a project that settles on few target bodies reviews each garment a few times. That is also what a canonical body would give, and why Q1 does not close that door.

### 7.4 A baseline of a pair of part files

Today a crossing between parts of different assets is always reviewed, because a [baseline](VALIDATION.md#intersections) is of one asset. The same 587 face pairs pass from one asset and need review from two. Proposed:

- A **pair baseline** is a record of how two part files cross at rest: the SHA-256 of each file, the target skeleton's profile ID, and the figures a baseline holds for a pair today (faces, area, reach per part, face pairs). Its ID is a hash of the two file hashes, sorted, and the profile ID.
- It is written by whoever measures the pair first: `convert` for the garment and its reference body (`pair-baseline.json` in the derived workspace), and `validate` for any two parts of different assets that cross (beside the plan).
- **It counts only when a person approved it.** For a converted garment the approval of the conversion is that approval: the reviewer saw the garment on the body, crossings included, and the approved files include the pair baseline. For other pairs, approving `intersections` of an assembly can record each crossing pair it covered as an approved pair baseline (`approve --subject validation --check intersections --keep-pairs`), kept in `<output_root>/pair-baselines/`.
- `validate` gets one more origin: `approved_pair`, when both part files are the files of an approved pair baseline, on the same skeleton, and the crossing exceeds it by no more than `intersection_growth_tolerance` in area and reach. No review. A pair that crosses more, or one file of which changed, is reviewed as today.
- **This loosens no limit and sets no threshold.** It says that a crossing a person already accepted between these two files is not asked about again in the next assembly that contains them. A threshold on area or depth that would let unseen pairs pass is a separate question, and the approved and rejected pair records are the data to set one from later (Q4).

**As built on 2026-12-28, for a converted garment and its reference body only.** There is no `pair-baseline.json`: the conversion record already holds the crossing, both file hashes and the skeleton's profile ID, and the approval is bound to that record. `assemble` reads it there and names the approval in the plan, so conversions approved earlier count as well. The same surface twice is still a finding for such a pair.

**As built on 2026-12-30, for other pairs of different assets** ([Keeping an approved crossing](VALIDATION.md#keeping-an-approved-crossing)): `approve --subject validation --check intersections --keep-pairs`, `decide --keep-pairs` and a box in the ComfyUI panel. It differs from the proposal in three points. `validate` writes no unapproved pair baseline beside the plan, because its measurements are in the plan already. Kept pairs are looked up by `validate` and not copied by `assemble`, so taking an approval back counts without assembling again. And `export` refuses a plan that was validated on an approval that no longer stands.

Not covered: `seams` and `pose_deformation` approvals stay per assembled file. Both are properties of one mesh on one skeleton and could be keyed on a part file the same way; that is left for when pair baselines have been used. For a converted part's open edges, the seam baseline of its source part applies through the recorded scale and offset, so open edges the author's asset has are still told from edges the pipeline opened.

## 8. Fit

**What goes wrong.** Nearest-surface weights are right where the garment lies on the body like a second skin and the body is there. They are wrong where the garment stands off (a skirt takes the weights of the legs and splits between them), where it lies nearer to another limb than its own (a sleeve beside the trunk, section 2.1), and where the body under it does not exist. Different proportions make all three worse, and section 2.1 shows a sixth to two fifths of the vertices inside the other body after scaling.

**What is measured to tell,** all in [section 6.3](#63-what-is-measured-and-reported): the distance distribution and the share inside; the limb agreement by kind, where *opposite side* and *arm against leg* are the kinds that are almost never right; the body's surface under the garment; and the comparison of the test poses with the author's skinning. None of them is a verdict yet.

**A measure of fit for every assembly.** Today a generated outfit 1.3 times too large passes every check, because it encloses the body and nothing crosses. The distance distribution of section 2.1 needs no conversion: `validate` can record, for each `clothing` part and the `body` of the plan, the distances of the garment's vertices to the body and the share inside (`measurements.fit`). **Recorded, not judged**, like the compound poses, until real garments say what is normal. On the generated 1.3 times outfit it would show a garment that touches the body nowhere. Section 2.1 is the warning that goes with it: on a body that is missing under its clothes the figure is large for a sound character.

**In scope for the first implementation:** one uniform scale, one translation, method A, the measurements, the review.

**Fitting the limbs, added on 2026-12-29 at the owner's wish.** `convert --fit-limbs` moves the scaled garment between the joints of the target before method A takes the weights: the shape by the bones, as in method E, the weights still from the body. What was decided:

- *Off by default*, recorded, and part of the ID only where it is on. The review stays as it is.
- *Joints, not bones.* The twelve landmarks exist on both sides whatever the bones are called, so no pairing is needed and a wrong pair in a mapping file cannot bend the garment.
- *Along the limb only.* A scale across it would guess at the body's girth from its bones, which say nothing of it.
- *The trunk goes from hips to shoulders as one piece* and is not bent joint by joint, which is what threw hips and shoulders off in the reference.
- *One matrix for all vertices at one place*, or the seams of an unwelded mesh would open.

**Explicitly not in scope**, and not claimed by anything this design adds:

- changing the garment's shape to the body: shrinking onto it, cages, registration, simulation, scaling across a limb, keeping the author's weights through a move of the bones (the rest of method E);
- automatic rigging: weights from stand-ins or heat (method D), a skeleton for a part that has none;
- filling in weights where the transfer is not trusted (method B) until it is added as its own method;
- completing a body under clothes ([issue #38](https://github.com/devforgood/ModularCharacter/issues/38));
- carrying shape keys of the body to the garment ([Numeric Customization](CUSTOMIZATION.md) names that as its own hard problem);
- adding bones to a target for a garment's ribbons or sleeves.

The reference projects have no garment fitting that was verified (section 2.3), so there is nothing to adopt, and this page records their approaches as ideas only.

## 9. Side topics

### 9.1 `layer_follow`

The idea, from the MIT reference: where one cloth layer lies a few millimetres under another, their weights come from slightly different places and the under layer shows through when the character moves; so the under layer's vertices are given the weights of the layer that covers them.

**Not adopted.** It changes the weights of one part according to another part that happens to be in the same assembly. A part would then no longer be one file with one hash: the same shirt would be skinned differently under each jacket, and every baseline, approval and record that is bound to a part file would stop meaning what it says. For parts of the same skeleton it also overwrites an author's skinning that the hybrid policy keeps by default, to remove a defect nobody has measured here.

If it is ever wanted, the form that keeps the principles is the one of this page: an explicit command, a derived copy of the under layer for one named cover, the same record ("skinning replaced, from which part, by which method"), `needs_review`, an approval. Before that, the need has to be shown: the compound poses already record the crossings of every pair of parts in each pose beside those at rest. Two garments converted from the same body take their weights from nearly the same places, which is the situation `layer_follow` was written to create; whether that is enough is something the first conversions will show.

### 9.2 Body faces hidden under a garment

Wanted in Unreal to hide the parts of a body a garment covers, so that skin does not show through in motion. **Measured and exported as metadata; no face is deleted, in any file.**

- *What is measured:* for each face of the body part in an assembly, whether it can be seen from outside past the other parts. The MIT reference decides that by rays from the face in many directions (64 over a sphere; from the centre and from points near the corners; seen when any ray leaves the model). A face is `hidden` only when it is hidden at rest **and** in each compound pose; a face under a skirt is hidden at rest and seen in a crouch.
- *What is written:* beside the export, one record per body mesh: the SHA-256 of the exported file it describes, per triangle whether it is hidden and by which part, and a summary by limb. The export manifest names the record. A body in the export is whole, always.
- *What it does not handle:* transparent materials (the reference refuses them, for good reason), and faces seen only through gaps a ray misses. What Unreal does with the record (a section to hide, a mask in a material) is not designed here and is **unverified**.
- *Relation to issue #38.* The two are opposite halves. #38 **makes** body surface where the source has none, and offers as an optional output a body with the regions an outfit hides removed. This measurement says which faces those are, and would be what that output is cut by; it removes nothing itself. In the other direction, this design depends on #38: section 2.1 shows that a body without surface under its clothes gives wrong weights, so a completed body is the better reference body, and until one exists the bodies that are whole (character 6 of the six) are the ones a conversion can rest on. And #38's step "preserve or reconcile skin weights" for the regions it adds is a weight transfer from a template to new surface; it should use the transfer and the record of this page, with the completed body as the part whose skinning is, in those regions, not its author's. **The line:** this design never creates or removes geometry; #38 never changes the skinning of a garment.

This is work of its own, after conversion, and should have its own issue.

### 9.3 Rigid parts

A part without weights is placed by an [anchor](ASSEMBLY.md#anchors-for-rigid-parts) a person writes: a bone and a transform. That exists, and it already covers a rigid part from another character, because the anchor names a bone of the target and its transform may scale. Three small additions, none of which guesses a bone:

- `convert --check` and a rejected `plan` report the size ratio, so a person knows what scale the anchor's transform needs.
- A **skinned** part that is on one bone alone (a helmet its author skinned to the head) is refused by `convert` ([section 4](#4-what-is-measured-before-anything-is-transferred)) with the sentence that says what to do: `convert --rigid-bone <target bone>`, which scales and places the part as any conversion does and binds all of it to the one bone a person named. It is recorded as a conversion with method `rigid_bone` and reviewed like one.
- A *suggestion* of the nearest bone to the part's middle (the second MIT reference attaches rigid parts that way when no bone is given) may be printed with the refusal. It is never applied: "no name, shape or former parent is taken for an anchor" stays as it is.

Rigid pieces **inside** a skinned garment (a buckle on a belt) are measured ([section 6.3](#63-what-is-measured-and-reported), `rigid_pieces`) and shown. Giving each such piece one bone again is a step for a later method, recorded when it is done.

## 10. How the owner's principles are kept

| Principle | How |
|---|---|
| The original asset is never changed | `convert` reads part files and writes a new derived asset. Source hashes are checked before and after; a change fails the conversion |
| Nothing is silently fixed | Every change is one of four recorded things: the scale, the translation, the replaced weights, the cut to `max_influences` and `min_weight` with counts. Nothing is smoothed, filled or repaired. Dropped bones are listed and need a `policy` a person wrote |
| Names alone never decide compatibility | The weights come from a surface, not from a name table. Limbs come from landmarks. Where bones must correspond, equal structural fingerprints (names with hierarchy, the existing rule) or a person's file decide, and landmarks can refuse both. A proposal by structure is a draft; equal names are a column in it |
| A Pose Profile is required by default | Both assets must have a profile the gate takes. `convert` has no override |
| Thresholds are calibrated on real data, not loosened to pass | No limit of `validate` or the gate changes. The new marks choose wording only and are labelled uncalibrated; no figure passes a conversion |
| Fail closed | Missing record, missing mapping, missing landmarks, unknown version: refused or rejected. A converted part without its record is `unknown` |
| Uncertain results are `needs_review`, approvals are bound to file hashes | Every conversion is `needs_review`; the approval names the converted file, its record and, through the record, the source part, the body and the mapping by hash |
| Hard failures are never approvable | `failed` conversions keep no part file and `approve` refuses them, as it refuses a failed pose profile |
| Do not claim what is not implemented | This page is marked as a design; the documents that describe the pipeline keep saying `convertible` is not produced until code does |
| Local-first | Blender and Python on the machine. No model, no service |
| Unreal results are unverified unless run | Said in sections 3.5 and 9.2; a stage of the plan below is the run that would verify it |

## 11. Stages

Each stage is testable on generated assets ([`tests/conftest.py`](../tests/conftest.py), `tests/blender/make_fixture.py`) and names the real figures it should be checked against. The six real characters stay outside the repository.

**Stage 0: say what differs (no Blender). Done on 2026-12-28.** The bones that differ were named since 2026-12-24, except those under another parent, which a fault left out until now. As built: plan schema 1.12, `skeleton_size` on the entry; the band is the same both ways (1.1 and 1/1.1, not 0.9); bones far from the body do not count for the height. Checked on 39 skeleton profiles of real characters ([results](REAL_CHARACTER_RESULTS.md#what-the-gate-says-of-other-skeletons)); the workspaces of the six characters behind section 2 were not all there any more, so the figures named below were not made again. The plan was: the gate records both skeleton heights and their ratio on every skinned plan entry, gives `skeleton_size_mismatch` beside `bind_pose_mismatch`, and for `skeleton_structure_mismatch` names the bones only one side has. *Tests:* records only, no Blender. *Real check:* the 30 pairs are rejected as before; 1 with 2 says 2.07; the pairs with 3 and 4 name the ribbon and sleeve bones. Useful without anything that follows.

**Stage 1: the smallest conversion. Done on 2026-12-28.** Where it differs from the plan or settles what the plan left open:

- A second run with the same inputs finds the first result and keeps it and its approval; `--again` converts anew.
- `approve --subject conversion` asks for `--reviewed`. No pictures are drawn yet, so the review `.blend` itself can be named.
- A converted garment is not converted again, and mirrored objects are refused.
- The approvals the garment rested on before are listed with the plan's.
- The derived workspace also has a `character.json`, so that every command reads it as any other.
- `size_ratio_band` is one number for both directions, as in stage 0.
- The seam baseline of the garment was not carried over; it is since stage 3.
- The real check below was not made on the pairs it names, whose workspaces are gone. It was made on [another pair with equal bones](REAL_CHARACTER_RESULTS.md#the-first-conversions), so the figures of section 2.1 were not made again.

The plan was: `convert` and `convert --check` for a skinned `clothing` part whose skeleton has the **same structural fingerprint** as the target and another bind pose; uniform scale; method A; the conversion record; the derived workspace; `rig.conversion`; the gate's class `converted` with its reason codes; `approve --subject conversion`; the plan's and the export manifest's fields. No mapping file, no pair baseline, no pictures beyond the review `.blend`, not in `run`.

- *Fixtures:* one new generated humanoid with the bones of `humanoid_a` and other proportions and size, with an outfit box; `humanoid_a` as the target with its body.
- *Tests:* the source part file has the same hash afterwards; the converted part's fingerprints are the target's; every weight is on a target deform bone and sums to 1; a garment vertex placed exactly on a body face has that face's blended weights (the boxes make this exact); positions equal the source's through the recorded scale; `plan` rejects with `conversion_needs_review`, accepts after an approval with class `converted` and a warning, and never says `exact`; an edited conversion record ends the approval; `export` writes `skinning: transferred`; a part on one bone is refused; a failed conversion cannot be approved.
- *Real check:* the four ordered pairs that share bones (1 with 2, 5 with 6). The distances should reproduce section 2.1 where the same garment and body were measured (outfit of 2 on body of 1: median 0.021, 28 % beyond 0.05; clothing of 5 on body of 6 is not a same-structure pair with 6's bones of another count — it is: 65 and 65 — median 0.013, 1.1 % beyond 0.05). The garments of 1 on the body of 2 should report that the body ends under them. Then the first thing nobody has yet: what such a garment looks like in the four poses.

**Stage 2: other structures. Done on 2026-12-28.** The mapping file, its schema, `--propose-mapping`, the check against the landmarks and `drop` are as in [section 5](#5-bone-correspondence). What the plan left open, or where it differs:

- Several source bones may go to one target bone, for twist bones and for hands with fewer fingers.
- For equal structures a mapping file is refused, not only unnecessary.
- The draft starts at the limbs the landmarks give and goes on by the hierarchy, comparing the bones below a pair as they lie to that pair, with the limbs turned and sized alike; bones of a spine can be skipped on both sides. Pairing by place alone was right for 62 of 100 bones that share a name on ordinary rigs, this for 91.
- The generated garment with two extra bones on a sleeve also has every bone renamed. The check on real characters was made on [other ones](REAL_CHARACTER_RESULTS.md#a-garment-on-a-skeleton-with-other-bones); the workspaces of section 2 are gone.

- `convertible` with `conversion_required` is given only where `plan --mapping` names the file: the gate does not look for one. It stands beside the reasons that were there, and a garment with equal bones, which needs no file, stays `incompatible`.
- `run --mapping` was not in the plan. A file finds its garments by the skeleton it names.

The plan was: the mapping file and its schema, `--propose-mapping`, the landmark check, `policy: drop`, `convertible` with `conversion_required` in the gate. *Fixtures:* `humanoid_a_plain` (no clavicles) exists; one with two extra bones on a sleeve is added. *Real check:* the proposal against section 2.2 (limbs 8 of 8 where it gets that far; fingers wrong; 3 derailed), the two extra bones of 3 and 4 reported with their vertices, and the remaining 26 pairs.

**Stage 3: review that scales. Most of it was done on 2026-12-28, before stage 2:** the test of the author's skinning beside the transferred one, the pictures, and `reviews` and `decide` for the subject `conversion`. It came first because nobody could tell from the first conversions how much worse than the original they were. As built: the comparison is `comparison` in the conversion record (1.1); vertices of dropped bones are not in a picture, because nothing drops bones before stage 2; pictures are asked for, and where none could be drawn the review `.blend` can be named. `approved_pair` for a converted garment on its reference body needs no file of its own ([section 7.4](#74-a-baseline-of-a-pair-of-part-files)), and `measurements.fit` is [recorded](VALIDATION.md#fit). The open edges of the source part go with the garment (`carried_over` in the derived asset's `intersection-baseline.json`). `run --convert GARMENT=BODY` names a conversion on the command line of a run ([Run](RUN.md#converting-a-garment-in-a-run)). Approved pairs of other parts were built on 2026-12-30. **Still open:** the real check of them, below.

The plan was: the test of the author's skinning beside the transferred one, the pictures, `reviews` and `decide` for the subject `conversion`, the pair baseline and `approved_pair`, `measurements.fit` in `validate`, and `run` with a conversion named on its command line. *Real check:* the 587 face pairs of character 5 from two assets pass after one approval of the pair and are not asked about in a second assembly; the generated 1.3 times outfit shows in `fit`.

**Stage 4: an Unreal run. Done on 2026-12-28** on two converted garments: the weights arrive whole, within 0.0005 cm in 16 bits, and 8 bits cost what they cost the original ([results](UNREAL_VERIFICATION.md#converted-garments)). None had 8 bones on a vertex, so the limit itself was not met. The plan was: one converted export through `tools/verify_unreal.py`: that the weights arrive, what 8 influences and 8 bits do to them. Until then every document says unverified.

**Stage 5, each on its own decision:** method B (filling in), rigid pieces, method D and choosing between methods by test poses, `--rigid-bone`, hidden body faces (section 9.2, own issue).

## 12. Schemas and versions

By the rule of [Architecture §7.2](ARCHITECTURE.md#72-schema-versions): an optional field raises the minor version in the commit that writes it.

| Schema | Change | Stage |
|---|---|---|
| `assembly-plan` | 1.8: bones that differ; 1.12: sizes and ratio per part. Later minor: `parts[].conversion`, `policy.conversions_used`, the class `converted`; 1.14: the origin `approved_pair`, `measurements.fit`; 1.15: `convertible`, `bone_mappings`; 1.17: `validation.approved_pairs` | 0, 1, 2, 3 |
| `conversion-record` | new, 1.0; 1.1: `comparison`, `pictures`, `trial.author`; 1.2: `mapping`, `measurements.dropped_bones`, the finding `bone_dropped`; 1.3: `fit`, `measurements.fit`, the finding `limbs_fitted` | 1, 2, 3, fit |
| `review-decisions` | 1.1: the subject `conversion` | 3 |
| `part` | next minor: the fields of `rig.conversion` spelled out (the object exists and is empty today) | 1 |
| `skeleton-profile` | 1.1: `converted_from`, `conversion_id`; the first writer of `profile_kind: converted` | 1 |
| `manifest` | next minor: the stage `conversion` and what it was derived from | 1 |
| `approvals` | next minor: the subject `conversion` | 1 |
| `export-manifest` | next minor: `conversions`, `skinning` per mesh | 1 |
| `bone-mapping` | new, 1.0, written by a person | 2 |
| `pair-baseline` | new, 1.0; only for pairs without a conversion ([section 7.4](#74-a-baseline-of-a-pair-of-part-files)), not built | 3 |
| `validation-approvals` | next minor: the pairs an approval of `intersections` kept | 3 |
| what `reviews` prints | next version: the subject `conversion` | 3 |
| `run-report` | 1.11: a conversion stage; 1.12: `bone_mappings` | 2, 3 |

Unchanged: fingerprint algorithm v2 and the gate's policy version (plans without a converted part keep their IDs), the `intersection-baseline` of an extracted asset (1.3 adds only `carried_over`), every limit of `validate`. `convert` gets its own algorithm version (`weight-transfer-v1`), part of every derived asset ID.

## 13. Questions for the owner

Each with a recommendation. Q1 to Q5 are the questions the measurement of 2026-12-24 left; the design above assumes the recommended answers, and the first three had to be settled before stage 1 starts. **Q1, Q2 and Q3 were decided by the project owner on 2026-12-28, each as recommended.** Q5 was built on 2026-12-29. **Q4 was decided on 2026-12-30, as recommended,** and built. Q6 to Q11 are open.

**Q1 (decided as recommended). Retarget to the target character's skeleton, or to a canonical one?**
*Recommendation: the target character's.* A canonical skeleton does not exist ([KI-17](KNOWN_ISSUES.md)); there is no canonical body to take weights from; and it would mean converting every body as well, which replaces the skinning of the parts that least need it. With the target's skeleton the garment is the only thing changed, the gate's existing comparison does the rest, and no bone table is needed for the weights. The cost is one conversion per garment and body. A canonical skeleton, if the project gets one with a body of its own, is then one more target for the same command, so this choice does not rule it out.

**Q2 (decided as recommended). A uniform scale step first?**
*Recommendation: yes, inside `convert`, as its first step, recorded.* Without it no garment of 1 or 4 comes near another body. It is one number, measured from the skeletons or given by a person, and it is the only change of shape the first implementation makes.

**Q3 (decided as recommended). Normalize size at extraction, or report it at the gate?**
*Recommendation: report it at the gate (stage 0); do not normalize at extraction.* Normalizing changes the author's asset unasked, would need a new fingerprint version and a new extraction of everything, and guesses that size is units. If a source really is in other units, `unit_scale` is the field for it and finding it out is [KI-4](KNOWN_ISSUES.md).

**Q4. Thresholds, or a baseline keyed on a pair, for crossings between assets?**
*Decided on 2026-12-30 as recommended, and built ([section 7.4](#74-a-baseline-of-a-pair-of-part-files)).*
*Recommendation: the pair baseline with a person's approval, now; thresholds later, from those records.* There is no data to set a threshold from: nobody has yet judged a crossing between two real assets. The pair baseline needs none and stops the same question from being asked per assembly. Every approved and rejected pair is then a data point.

**Q5. A slot check on `subcategory`?**
*Built on 2026-12-29 at the owner's word ([Assembly](ASSEMBLY.md#garment-slots)), as recommended but for two things. It is a check of its own, `garment_slots`, and not a `categories` finding: nobody can approve `categories`, so a shirt under a jacket could never have been exported. And garments of one asset are not asked about.*
*Recommendation: yes, small, and apart from this design.* `subcategory` is free text set by name rules today. Give it a fixed list of slots in the configuration (top, bottom, footwear, gloves, headwear, …); two planned parts with the same slot are a `categories` finding that **needs review**, not a failure, since a shirt under a jacket is two tops. Separately, the same part file twice in one plan (equal SHA-256) is certain and should fail. Both belong to assembly and are worth an issue of their own; a converted part keeps the subcategory of its source.

**Q6. A garment bone the target does not have: refuse, or drop with a review?**
*Recommendation: refuse unless a person wrote `policy: drop` for that bone in the mapping file.* That is section 5.3. The alternative, dropping by default with a finding, is easier to use and makes "the ribbon no longer moves" something a reviewer has to notice in a list.

**Q7. May a conversion ever pass without a person?**
*Recommendation: not in the first implementation.* Revisit when a few dozen conversions have been approved or rejected by a person who knows the assets; the candidate rule is "no worse than the author's skinning in every test pose, nothing far, no limb changed sides".

**Q8. What may an export of a converted part call itself?**
*Recommendation: `validated` keeps its meaning, and the manifest says `skinning: transferred` on the mesh, lists the conversion and its approval, and warns.* The alternative is that any converted part makes an export `validated: false`. That would treat a reviewed conversion more harshly than a reviewed pose conversion.

**Q9. A converted garment with another body than the one it was converted on (same skeleton), or after that body's file changed?**
*Recommendation: a plan warning, and the crossing with the new body is reviewed as any unseen pair.* The skeleton is right; only the fit is unseen, and `validate` and the pair baseline already send that to a person. Rejecting is the stricter choice and would force a new conversion for every body mesh on a shared skeleton.

**Q10. Limits on the weights the pipeline makes itself.**
*Recommendation: at most 8 bones per vertex and no weight under 1/255, as settings.* [Issue #21](https://github.com/devforgood/ModularCharacter/issues/21) leaves open what to do with an author's weights beyond 8, and that stays open: this is only about weights `convert` writes.

**Q11. Which bodies may be reference bodies while bodies are incomplete?**
*Recommendation: any, with the finding "the body ends under the garment" and the figures; and take the whole bodies first.* Two of the six characters have no body under their clothes. Refusing them outright needs a limit on "enough body" that has no data; reporting it does not. This is where [issue #38](https://github.com/devforgood/ModularCharacter/issues/38) meets this design.

## 14. Sources

Read on the public web on 2026-12-24, at the commits [issue #34](https://github.com/devforgood/ModularCharacter/issues/34) names. Ideas only were taken; no code of any of them is in this repository or on this page.

| Project | Licence | Read | Used here for |
|---|---|---|---|
| [raydeStar/reference-asset-compiler](https://github.com/raydeStar/reference-asset-compiler), commit `408c8e3` | MIT | `scripts/blender/skin_from_makehuman.py`, `scripts/blender/game_review_bind.py` (in part), `src/reference_asset_compiler/sleeve_hold.py`, `scripts/blender/visibility.py` with `scripts/blender/cull_unseen_faces.py`, `src/reference_asset_compiler/template_conform.py` (`carry_interior`), `scripts/anim/clip_retarget.py` (head of the file) | Nearest-surface copy from a posed template body and the split over bone families (method C); stand-in with heat weights and the check for pieces a remesh lost (method D); `layer_follow` ([9.1](#91-layer_follow)); rays for hidden faces ([9.2](#92-body-faces-hidden-under-a-garment)); rigid pieces by size and share; a bone map as a file for animation; the note on trunk bones under method E |
| [SifuInTheShell/Effigy](https://github.com/SifuInTheShell/Effigy), commit `e0eb0c0` | MIT | `steps/rig_skin.py`, `nearest_bone` in `steps/_rig.py` | Rigid attachment to a named bone, and the nearest bone as a suggestion ([9.3](#93-rigid-parts)); pass limits on test poses as an example of what such limits cover |
| [gofQ/b2ue](https://github.com/gofQ/b2ue), commit `02544ee` | **GPL-3.0** | `b2ue/humanoid.py` | **The idea only, in our own words, and no code:** make weights two ways and keep the one that a test pose stretches less. It is named under method D. Nothing of this project may be copied or paraphrased closely into the repository, whose licence is Apache-2.0 |

Method B follows an approach published for skin weight transfer onto garments (transfer where the match is close and faces the same way, fill the rest in over the garment's surface; Abdrashitov and others, "Robust Skin Weights Transfer via Weight Inpainting", SIGGRAPH Asia 2023). **It is cited from memory and was not read again for this page**; whoever implements method B reads the paper first and checks the licence of any code that comes with it.

## 15. Limits of this document

- Nothing was converted. Sections 2.1 and 2.2 measure what a conversion would start from, on six characters of one rigging tool, by scripts that are not pipeline code and that nobody but the model that wrote this page has run.
- The distances of section 2.1 are after one particular placement (ground and hip middle). Another placement gives other figures.
- All six rest in T-pose as given and were converted to A-pose by the pipeline with `pose.accept_converted: true`. No character that rests in A-pose as given, no rig from another tool, and no garment modelled apart from a whole body it was made for has been measured.
- No picture was looked at for this page. That character 1's body is missing under its clothes is read from where its surface area lies, not seen.
- The marks, the band and the default settings in sections 4 and 6.4 are starting values chosen by reasoning.
- Unreal Engine: nothing here was run in it.
