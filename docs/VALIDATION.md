# Validation

`validate` opens an assembled character, measures it, poses it, and records a verdict for each check in the assembly plan. It changes nothing in the assembled file.

```powershell
python -m modularcharacter validate data\output\assemblies\assembly-<id>\assembly-plan.json
```

Exit codes: `0` every check passed and the plan is now `validated`; `1` a check needs review or failed, and the plan stays `assembled`; `2` bad input (no such plan, plan not assembled, assembled file missing or changed).

Measuring is done in Blender by `scripts/blender_validate.py`. Judging the numbers is done in `src/modularcharacter/core/validation/assembly.py`, which has no Blender dependency.

## Checks

A check **fails** when the file is not what the plan says, or would not work as a character. It **needs review** when the file is sound but a person should look.

| Check | Passes when | Otherwise |
|---|---|---|
| `structure` | One armature that is the target skeleton (structure exactly, bind pose within the [file round-trip tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file)); exactly the planned parts as meshes, each deformed by that armature and non-empty; no other objects | `failed` |
| `weight_integrity` | Every vertex has weight on the skeleton, and each vertex's weights add up to 1 within `weight_sum_tolerance` | `failed` for unweighted vertices; `needs_review` for sums off 1 |
| `bone_influences` | No vertex follows more than 8 bones, the number Unreal Engine keeps by default | `needs_review`, with how many vertices and the most bones on one. A person can [approve it](#approving-a-check-that-needs-review): the weights are sound, and whether the engine's cut shows depends on them and on the project's import limit. Weights are never cut or normalized. Assembly plan 1.9; before, it was part of `weight_integrity` and could not be approved |
| `engine_import` | The export writes one root bone, and no mesh is mirrored in the scene (its own scale and that of the armature together) | `failed` for several root bones: Unreal Engine keeps the first in the file and drops the others with everything below them. `needs_review` for a mirrored mesh: it is imported with its faces inside out, which shows or not by its material; a person can [approve it](#approving-a-check-that-needs-review). Both were [seen in Unreal 5.9](UNREAL_VERIFICATION.md#several-root-bones-and-mirrored-meshes), neither with a warning. Nothing is reparented or mirrored back. Which bones are written depends on `export.deform_bones_only`, so `export` judges this again with its own configuration and refuses what validation did not see. Assembly plan 1.11 |
| `materials` | Every face has a material; every image texture is packed or on disk | `needs_review` for a face without material; `failed` for a missing texture |
| `pose_deformation` | See below | `failed` or `needs_review` |
| `intersections` | No face of one part crosses a face of another, and no part is the surface of another a second time | `needs_review` |
| `seams` | Every open boundary edge of a part (after welding by position) lies where the asset as it was given has one, and no part has more or fewer than when it was extracted | `needs_review`; the finding says where the edges come from |
| `garment_slots` | No two garments of different assets take the same place on the body, by their subcategory and the [slots of the configuration](ASSEMBLY.md#garment-slots). Clothing without a slot is listed as not judged | `needs_review`; a person can [approve it](#approving-a-check-that-needs-review), for a jacket over a shirt is right. Assembly plan 1.16 |
| `attachments` | Only when a part has an [anchor](ASSEMBLY.md#anchors-for-rigid-parts): every such part is bound to its bone alone, with its whole weight; its bounds are where assembly put them; and with the bone and all bones above it turned at once, every vertex is where the bone takes it. All within `follow_tolerance` | `failed` |

Three results from assembly are carried along and count too: `shared_skeleton`, `categories` and `pose_profiles` ([Assembly](ASSEMBLY.md)). A plan is `validated` only when these and all the checks above are `passed`, and `attachments` where there is one. A plan assembled through the experimental pose override has `pose_profiles: not_run` and can never be validated.

### Pose deformation

Two tests, on the assembled file as imported:

1. **Follow.** Every root bone is shifted by the same offset. A vertex that is fully and correctly weighted moves by exactly that offset. A vertex that lags by more than `follow_tolerance` fails the check: it is not bound, or its weights do not add up.
2. **Bend.** Each deform bone that carries weight is turned by `bend_degrees` (30°) about its own X axis, one at a time. The bones side by side in the chains of a [cape](POSE_CONVERSION.md#cape-bones) or [skirt](POSE_CONVERSION.md#skirt-bones) are turned together, backwards, and reported as `cape_*_01`. If a mesh tears, the check needs review and names the bone and the mesh; `measurements.pose.torn_poses` lists every bone that tears one. Non-finite vertex positions fail it.

The check is `not_run` when the structure check failed.

### Compound poses

After the bend test, several bones are turned at once (`measurements.compound_poses`). **Nothing here is judged**: no check, finding or verdict depends on it. That is a decision taken on twenty-two real characters ([results](REAL_CHARACTER_RESULTS.md#the-compound-poses-on-real-characters)): with the limits of the bend test the poses would hold eleven, nine of which the bend test holds already, and the other two are sound. They found no damage of their own. The numbers are for the reviewer.

The bones are the ones the [pose classifier](POSE_CLASSIFICATION.md) finds from positions and hierarchy: upper arms and thighs, the bones that start at the elbows and knees, and the spine between the bone both legs hang from and the bone both arms hang from. No bone name is read. Where several bones share an elbow or knee (within 3% of the height), as twist, knee and sleeve bones do on game rigs, the one that carries the most bones is turned, a forearm with its hand or a calf with its foot. When what was found as arms hangs from the same bone as the legs, such as a pair of weapons at the belt, there are no poses and the reason says so. Forward is where the toes point. A turn is given as the limb lies at rest and is carried along by the bones above it.

| Pose | Turns |
| --- | --- |
| `arms_raised_elbows_bent` | upper arms 60° toward up, forearms 75° toward the front |
| `arms_forward` | upper arms 70° toward the front |
| `crouch` | thighs 70° toward the front, calves 100° toward the back |
| `spine_twist` | 40° about the vertical, shared equally by the spine bones |

For each pose the record holds the bones turned and by how much, every role the skeleton lacks (`skipped`; a pose with a skipped turn is another pose than its name says, and the record shows which), for each mesh the largest edge change and what the tear limits of [Folds and tears](#folds-and-tears) make of it, and every pair of meshes that cross in the pose, described as at rest, with `face_pairs_at_rest` beside it. When the classifier finds no arms or legs, `status` is `not_run` with its reason and there are no poses. The chains of a cape or skirt are not turned.

`measurements.weight_symmetry` compares left with right. Deform bones that mirror each other about the centre plane are paired by position; for each mesh and pair, the sum of the vertex weights on the left bone is set against the right one as `|left - right| / (left + right)`: 0 for the same on both sides, 1 for weight on one side only. The five most different pairs are listed. A garment worn on one side is as lopsided as a rig whose sides were confused; the figure cannot tell them apart.

### Fit

`measurements.fit` says how far each `clothing` part lies from the `body` at rest: per garment the distances of its vertices to the nearest surface of the body, as shares of the height (`smallest`, `median`, `p90`, `p99`, `largest`), how many vertices lie beyond the two [`distance_marks`](CONVERSION.md#settings), and how many lie inside the body. **Nothing here is judged.** An outfit far too large encloses the body, crosses it little or not at all, and passes every check; here it can be seen. A coat lies far from the body too, and so does every garment of a character whose body is missing under its clothes. With no body or several in the assembly, `status` is `not_measured` with the `reason`.

### Folds and tears

How many times longer or shorter an edge became does not separate damage from a fold: in sound characters very short edges change by factors of 15 to more than 10,000. An edge that changes by more than a factor of 1.5 (`validation.max_pose_edge_stretch`, `pose.max_edge_stretch`) is therefore only looked at. A mesh is **torn** when, with lengths as fractions of the skeleton's height,

- such an edge gains or loses more than `max_length_change` (0.03, about 5 cm on an adult), or
- farther than `far_distance` (0.25) from the joint that turned, where no fold is expected, one gains or loses more than `max_far_length_change` (0.0075), or
- more than `max_far_fraction` (0.5%) of the mesh's edges are such edges that far away.

The height is that of the skeleton without the bones that lie far from it (more than 6 times the median distance from its middle) and have nothing to do with the meshes: they move none, and neither end nor carry a bone that does. Game rigs hold points for shots or drones; on two of them one hung 22 metres under the floor, and against a height of 24 metres nothing could tear.

The settings are the `deformation` section of the configuration file and apply to pose conversion and to validation. The measurements they rest on are in [Results on Real Characters](REAL_CHARACTER_RESULTS.md#calibration-of-the-deformation-limits). Checked afterwards on seven more characters that took no part in setting them ([results](REAL_CHARACTER_RESULTS.md#the-limits-on-seven-more-characters)): of five meshes held for review, four were damaged by eye and one was a sound armpit fold on a low-polygon mesh, where edges are long; none of the conversions that passed showed damage. The limits were not changed for that case, and no rule for long edges was added: the sound fold changes its edges by more than the damage on a mesh just as coarse does, by every figure measured ([results](REAL_CHARACTER_RESULTS.md#long-edges)). When the median edge is at least 1.5% of the height, the finding says that the mesh is coarse and that only the picture can tell.

The worst pose is also described (`measurements.pose`):

| Field | Meaning |
|---|---|
| `tears` | The largest change of length and the counts behind the verdict |
| `edge_changes.over_limit_count`, `over_limit_fraction` | Edges over the factor, and their share of all edges |
| `edge_changes.percentiles` | The change factor that 50%, 90%, 99% and 99.9% of edges stay within |
| `edge_changes.edge_length_distribution.all` | The original edge-length percentiles, as fractions of skeleton height |
| `edge_changes.edge_length_distribution.over_limit` | The same percentiles for only the edges over the stretch-factor limit; useful for distinguishing long-edge folds from short-edge outliers |
| `edge_changes.shortened_over_limit`, `lengthened_over_limit`, `collapsed_count` | Which way the edges over the limit went |
| `edge_changes.over_limit_region` | Box around those edges, in the rest shape |
| `edge_changes.over_limit_by_label` | The bones those edges are weighted to most, with counts |
| `surface_area_ratio`, `volume_ratio` | Surface area and enclosed volume in that pose, relative to rest. The volume is meaningful only for a closed mesh |

The finding quotes the share and the 99th percentile. The edge-length distribution uses each edge's original length divided by skeleton height; it is descriptive context for long-edge false alarms, not a verdict rule. Apart from `tears`, none of these numbers changes a result.

When the bend test finds a tear, `validate` also writes `review/pose_deformation.blend` beside the plan and prints its path: the mesh that tears most, frozen in the pose that tears it, with a colour attribute `edge_change` (white where edges kept their length, yellow towards the limit, red over it). The plan lists it under `validation.review_files` with its hash. The file is for a person; nothing reads it back. Validating or assembling again deletes it.

### Seams

Open edges need review, except those the asset was given with: a sleeve, a hem or the neck of a body is open in a sound character. That is decided by place and not by count. Two meshes can have as many open edges in different places, so a count alone never passes.

**By place.** The baseline of an asset (below, `intersection-baseline.json`, since 1.2) holds for every part both ends of each open edge, and which of these edges the asset as it was given has open at the same place (`open_edges`). `compared_with` says what they were compared with: `source` when the parts were cut from that asset itself, `before_conversion` when they were cut from a copy in a converted pose and every vertex could be followed back to the asset, null when neither was possible (cloth cut free, faces cut along a boundary, a part changed after the conversion); then nothing passes. Two edges are at the same place when both ends lie within 0.0001 of the height of the parts of each other. `assemble` copies the records of the planned parts into `seam-baseline.json` beside the plan, which names the file and its hash (`assembly.seam_baseline`). `validate` finds the open edges of every assembled mesh and compares them with its part's (`seam_origins[].open_edges`):

| Figure | Meaning |
|---|---|
| `as_given` | Edges where the part has one that the asset as it was given has too |
| `opened_by_cut` | Edges where the part has one the asset does not have: opened by splitting by material or by segmentation |
| `not_in_part` | Edges where the part had none |
| `missing` | Edges of the part that the assembly does not have |
| `at_folds` | Open edges that end at an edge more than two faces use: the free side of a face folded onto others or of a fin, not the rim of an opening |

A garment that [`convert`](CONVERSION.md) fitted to another skeleton has such a record too (`carried_over`, since 1.3): the open edges of the part it was made from, moved by the scale and offset of the conversion, the tolerance scaled with them.

A mesh passes when it has as many open edges as its part had when extracted, all of them are `as_given`, none is missing and none is `at_folds`: origin `asset_as_given`. An open edge at a fold is the asset's own as well, but it is no opening, and a mesh that has one is reviewed whole. Everything else is reviewed as before, with these figures in the finding. A part an anchor placed is not where it was in its asset and is not compared. A plan assembled before this (schema 1.5 and earlier), or whose `seam-baseline.json` is not the file assembly wrote, is compared by count only.

On the one real character at hand (2026-12-24, body and clothing separated by shell labels from a copy in a converted pose): the body part has 426 open edges and the clothing part 876, the separation opened none, and all 1,302 lie where the asset has an open edge before its pose was converted (tolerance 0.000175). The body part passes. The clothing part does not: 8 of its 876 open edges end at one of the 30 edges where more than two faces meet, inside two clothing shells, so `seams` needs review for that part and the character is not exported. Before open edges at folds were held back, the same run passed validation and wrote an export, on development approvals of pose and segmentation; that showed the stages after validation work on this character and is no result to rely on.

When a mesh's open edges are sent to review, `validate` also writes `review/seams.blend` beside the plan and lists it under `validation.review_files` (check `seams`): a copy of every such mesh, white, with a bar along each open edge in the colour attribute `open_edges`. Blue is an edge the asset as it was given has too, yellow one it does not have or of which that is not known, red one that ends at a fold. The bars are thicker than the edges, and those at folds thickest, so that they show in a picture of the whole character; the counts per kind are on the mesh (`open_edges_asset`, `open_edges_other`, `open_edges_fold`). A mesh whose open edges all pass is not in the file. Like the other review files it is for a person, nothing reads it back, and validating or assembling again deletes it. On the real character above the 8 edges at folds are four on each upper arm, at the straps of the arm armour (looked at in the picture on 2026-12-24; whether they are sound is for a person who knows the asset, and nobody has approved them).

**By count.** Assembly also records how many open edges each part had when it was extracted, and validation compares (`seam_origins`):

| `origin` | Meaning |
|---|---|
| `none` | No open edges, as when extracted |
| `asset_as_given` | As many as when extracted, and by place all of them edges the asset as it was given has. No review |
| `source_mesh` | As many as when extracted, all already open in the source mesh |
| `material_split` | As many as when extracted, all opened by splitting the source mesh by material |
| `source_mesh_and_material_split` | Both |
| `changed_after_extraction` | A different number than when extracted: assembly or a file round trip changed the mesh |
| `unknown` | The plan does not record the part's count (assembled by an earlier version) |

### Intersections

Each pair of parts is tested with a bounding-volume tree for crossing faces, at rest. A part lying entirely inside another, such as a body under a looser garment, does not cross it and passes. Clothing that cuts through a body does not.

A count of crossing face pairs says little to the person who has to judge it, so each crossing pair of parts is also described (`measurements.intersections`, `in_a` and `in_b` for the two parts):

| Field | Meaning |
|---|---|
| `faces`, `area`, `area_share` | How many of the part's triangles cross the other part, their area, and its share of the part's surface |
| `bones` | The bones those triangles are weighted to most, up to five, with the number of triangles at each |
| `max_distance`, `median_distance` | How far the corners of the crossing triangles lie from the other part's surface. No crossing is deeper than its faces reach, so this bounds the depth from above; it is not the depth |
| `max_distance_ratio` | `max_distance` over `extent`, the height of the two parts together |

The finding quotes these, and `validate` writes `review/intersections.blend` beside the plan: the crossing parts at rest, with the corners of the crossing faces red in the colour attribute `intersection`. It is listed under `validation.review_files` like the bend test's file. **None of these figures changes the result by itself: a crossing needs review unless the asset its parts are from had it already** (the baseline, below). What share or depth could pass without a person is a limit to be set from real characters (issue #8), and none is set.

**The same surface twice.** One mesh from two files, or a whole character planned with the clothing that was cut out of it, crosses itself in part of its faces only, and reads like a garment that sits badly. So the surface two parts have in the same place is measured too (`same_surface` of the pair, with `faces`, `area` and `area_share` for each part): the triangles whose corners all lie on vertices of the other part and whose middle lies on its surface, within 0.0001 of the size of the two. When that is at least half of a part's area, a finding says which part is in which, also when no face crosses, and the check needs review. The half is not calibrated. A smaller share is recorded and not judged. Parts of one asset that one baseline describes are not judged by it: the asset was given so. A copy that was moved, scaled, posed or cut into other faces is not recognised.

**The baseline of an asset** ([issue #27](https://github.com/devforgood/ModularCharacter/issues/27)). Sound characters cross themselves: tight clothes, belts, hair on a collar. After `extract` has written the parts it reads them again and measures every pair of them the way `validate` measures an assembly, and writes `intersection-baseline.json` into the workspace: the SHA-256 of each part file measured, the pairs that cross with the figures above, and `measured_on`, which is `source` when the parts were cut from the asset as given and `derived_copy` when the pipeline changed a copy first (a converted pose, cloth given bones of its own). Of a pair, `a` is the part whose ID sorts first. If the measurement cannot be made the extraction still succeeds and no file is written. `segment --separate` writes the same record for the parts it makes, beside its report (`segmentation/intersection-baseline.json`); there `derived_copy` also covers parts cut from a mesh whose boundary faces were cut first (`--boundary-refine cut`). A baseline of a derived copy includes whatever the change before it did. On the one real character at hand the baseline of the body and clothing parts is the crossing `validate` found in their assembly, figure for figure (587 face pairs).

**What the baseline changes.** `assemble` copies into the plan what a baseline says of each pair of planned parts (`assembly.intersection_baselines`), and only when one baseline describes both parts as the files they are now: same asset, same SHA-256. Of parts of different assets only a converted garment and the body it was converted to have something like it: the crossing in the conversion record. It counts while the approval of that conversion stands, for exactly these two files on this skeleton, and the plan names the approval. `validate` then sorts every crossing it measures (`validation.intersection_origins`):

| `origin` | Meaning | Result |
|---|---|---|
| `source_asset` | The parts cross as they did in the asset as it was given | no review |
| `before_conversion` | They cross as when extracted from a copy in a converted pose, and the conversion added nothing to the crossing (below) | no review |
| `approved_pair` | A converted garment and its reference body cross as they did in the [conversion](CONVERSION.md) a person approved (`measured_on` `approved_pair`), or two parts of different assets cross as they did in an assembly where a person approved it and [asked to keep it](#keeping-an-approved-crossing) (`measured_on` `approved_in_assembly`, since assembly plan 1.17) | no review |
| `derived_copy` | They cross as when extracted, but were cut from a copy the pipeline changed first, and that change added to the crossing (`added_by_conversion` lists how) or what it added is not known | needs review |
| `increased` | On either part the crossing area or its reach exceeds the baseline by more than `intersection_growth_tolerance`, or the parts did not cross before; `growth` lists the figures | needs review |
| `no_baseline` | Parts of different assets, a part an anchor placed, a part file that is not the one measured, or no baseline | needs review |

This loosens no limit: a crossing that is new, larger or between assets and not approved is reviewed as before, and a crossing that shrank is not a finding. The number of face pairs is recorded on both sides and not judged, because a file format that writes the same mesh changes it by one: on a generated asset, across nine combinations of part format and assembly format, the faces, area and reach of each part were identical and the face pairs were 10 or 11. The tolerance (0.01, one percent) is therefore a margin for file round trips and is not calibrated on real characters. A plan assembled before baselines were recorded has none, and every crossing in it is reviewed.

**Before a pose conversion.** When the parts are cut from a copy whose pose the pipeline converted, the measurement is made a second time with every vertex of every part where the asset as it was given has it: the vertices of the parts are found in the copy by position, and the copy has the vertices of the original in the same order. The baseline then has `before_conversion` (the original's asset ID and SHA-256, `status`, `reason`), and every crossing pair has `before_conversion` (face pairs, and faces, area and reach per part, as the asset was given) and `added_by_conversion` (per part, the triangles that cross now and did not then: how many, and their area). `extract` does this by itself; `segment --separate` does it when `--converted-from` names the original file, which `run` passes. It is `not_measured`, with the reason, when the copy does not have the original's meshes and vertex counts, or a part has a vertex the copy does not have (a boundary that was cut), or one whose place in the original is ambiguous.

A crossing that is no larger than its baseline is then `before_conversion`, and not reviewed, when on both parts the area of the added triangles is at most `intersection_growth_tolerance` of the part's crossing area and the crossing reaches no farther than before the conversion by more than that tolerance. Otherwise it stays `derived_copy`. A crossing the conversion took away is not a finding.

Measured on the one real character at hand (a single mesh in T-pose, converted to A-pose, divided into body and clothing): before the conversion 854 face pairs (328 faces of the body, 434 of the clothing), after it 587 (244 and 282); the conversion added no crossing triangle to either part and the reach did not grow, so the crossing is `before_conversion`. On a generated asset whose band comes down with the arm, the conversion adds one triangle of the body to the crossing and it stays `derived_copy`. This compares triangles, not depth inside them: a conversion that pushes the same triangles deeper is seen only through their reach.

## Approving a check that needs review

Six checks ask a person to look, and a person can let each of them pass: `seams`, `intersections`, `pose_deformation`, `bone_influences`, `engine_import` and `garment_slots`.

```powershell
python -m modularcharacter approve <plan or its folder> --subject validation --check seams --reviewer "<name>" --note "<what was looked at>"
python -m modularcharacter approve <plan> --subject validation --check pose_deformation --reviewer "<name>" --reviewed <picture> [<picture> ...]
python -m modularcharacter approve <plan> --subject validation --check intersections --reviewer "<name>" --keep-pairs
python -m modularcharacter approve <plan> --subject validation --check seams --withdraw
```

- The record goes to `validation-approvals.json` beside the plan ([schema](../schemas/validation-approvals.schema.json), 1.3; 1.0 had no `bone_influences`, 1.1 no `engine_import`, 1.2 no `garment_slots`): who, what kind of approval (`--kind`, as for [approvals of a pose or a segmentation](COMPATIBILITY.md#approvals)), when, the note, the check, the sentences validation had written about it (`accepted`), and the SHA-256 of the assembled file and of `seam-baseline.json`.
- **It holds for that assembly and that finding only,** unless crossings are [kept](#keeping-an-approved-crossing). It applies while both files have those hashes, the check still needs review, and validation says of it word for word what was accepted. Validating again changes nothing when the result is the same. Assembling again makes another file, and the approval no longer applies; `run` therefore keeps an assembly it made before from the same parts under the same decisions ([Run](RUN.md)).
- **Only "needs review" of these six can be approved.** A check that failed or was not run cannot, and neither can any other check: `weight_integrity` (weights that do not add up to 1), `categories` (two bodies, say) and `pose_profiles` (a plan made with `--allow-unknown-pose`) keep a plan from being exported whatever was approved. Exit code `2`, nothing written.
- **A tear is not approved unseen.** `--check pose_deformation` needs `--reviewed` with the pictures that were looked at; their names and hashes are recorded. Of five torn meshes of real characters looked at, four were damaged ([results](REAL_CHARACTER_RESULTS.md#the-limits-on-seven-more-characters)). The other checks take pictures and do not require them. `run` draws the pictures when it stops at validation ([Run](RUN.md#the-review-page)); after `validate` alone there are only the review files, `.blend` files to open and look at, which `tools/render_views.py --color-attribute` draws.
- **The plan does not change.** The check still says `needs_review`, the plan stays `assembled` and is not `validated`. `export` takes it when every check that is not `passed` is one of the six and has an approval that applies; the export manifest then has `validated: false`, lists the approvals under `validation_approvals` with what each accepted, and carries a warning. An export that rests on a `development` approval is marked as no production export.
- One approval per check and assembly. A new one replaces the old; replaced and withdrawn approvals stay in `superseded`. Nothing approves by itself, and the reviewer's name is free text that nothing verifies.
- A program records the same approval with `decide <run> <request ID> --decision approve`, which also takes `reject` and `request-changes`. Those two are written to `review-decisions.json` beside the plan ([schema](../schemas/review-decisions.schema.json), 1.0), are never an approval, and withdraw an approval of the same check and state that stood ([ComfyUI Extension](COMFYUI_EXTENSION.md#recording-a-decision)).
- Two commands that write `validation-approvals.json` at the same moment do not undo each other: the one that finds the file changed since it read it writes nothing and ends with exit code `1`.

### Keeping an approved crossing

An approval is of one assembled file, so two parts of different assets that cross would be asked about in every assembly that has both. `--keep-pairs`, with an approval of `intersections`, keeps each crossing it covers as `<output root>/pair-baselines/<pair ID>.json` ([schema](../schemas/pair-baseline.schema.json) 1.0): both files by SHA-256, the skeleton profile, the crossing as measured, and whose approval it was, of what kind and in which assembly. The project owner decided on 2026-12-30 that such records come before any threshold.

- **Only when asked for, and only by a person's approval.** Without the option an approval means what it always did.
- **What counts later:** `validate` looks the pair up for parts of different assets. With the same two files on the same skeleton, and a crossing that exceeds the kept one by no more than `intersection_growth_tolerance` in area and reach on either part, the origin is `approved_pair` and nobody is asked. A larger crossing, a changed file or another skeleton is reviewed as before. The plan lists what it rested on in `validation.approved_pairs`, `validate` and `export` print it, and the export manifest names each approval (`approved_pairs`, 1.17). One that rests on a `development` approval is no production export.
- **What cannot be kept:** parts of one asset (its own baseline speaks for them), a part an anchor placed or whose vertices a body candidate moved (it is not where its file has it), and the same surface twice, which stays a finding whatever is on record. When none of the crossings can be kept, nothing is approved either and the exit code is `2`. The plan has to lie in an output root (`<output root>/assemblies/<id>/`, where `plan` and `run` put it).
- **It ends with the approval.** `approve --withdraw` in that assembly, or a later rejection there, ends the record; what it said stays in `superseded`. A plan validated on it before is refused by `export` until it is validated again. When the assembly is gone, removing the file does the same: the crossing is asked about again.
- **No limit follows from it.** Pairs nobody looked at are reviewed whatever is on record, and tears and open edges are still approved for each assembled file.

Tested on generated meshes. No real pair has been kept yet.

## Mesh attribute round-trip regression checks

The Blender round-trip test suite also fingerprints mesh attributes independently
of vertex and loop indices. It compares world-space UV corner data, split corner
normals, per-triangle material assignments, and per-position skin-weight
influences between the source, assembled file, and exported FBX. The comparison
uses quantized values to tolerate small floating-point differences and
position-based canonicalization so exporter vertex splitting and reordering do
not produce false failures.

These fingerprints are currently enforced by the Blender CI regression tests;
they are not yet part of the user's `validate` command or assembly-plan verdict.
A passing CI run therefore proves preservation for the checked fixtures, not
that every arbitrary third-party asset has been validated.

## What the plan records

`validation` gains a result for each check, `findings` (the sentences behind every result that is not `passed`), `limits` (the settings used), `result` (`passed`, `needs_review` or `failed`), and `measurements` with the raw numbers: per mesh the weight, boundary and material figures, the follow error of each mesh, the worst edge stretch with its bone and mesh, and the crossing face pairs of each pair of parts with where and how far they cross.

Assembling a plan again discards its validation. A validated plan can be exported ([Export](EXPORT.md)).

## Looking at the result

`tools/render_views.py` draws files from the front, side and back so that stages can be compared by eye:

```powershell
python tools\render_views.py --blender <blender.exe> --output views `
    source=Hero.fbx assembled=assembly-1234.blend export=export\SK_Hero.fbx
```

Each file gets three pictures and one sheet with the three side by side, at one scale, textures on and unlit.

With `--color-attribute edge_change` a review file is drawn in its colours instead, lit so that the shape shows, and gets a second sheet `<label>_detail.png` close on the vertices marked red:

```powershell
python tools\render_views.py --blender <blender.exe> --output views --color-attribute edge_change `
    bend=review\pose_deformation.blend
python tools\render_views.py --blender <blender.exe> --output views --color-attribute intersection `
    crossing=review\intersections.blend
```

An edge that lies under another surface does not show in a picture; open the `.blend` for those.
 The pictures show what Blender imports from each file. They judge nothing, they are not what Unreal will show, and nothing reads them back. Rendering needs a display driver; on a headless machine the tool fails instead of writing empty pictures.

## Configuration

The `validation` section of the configuration file sets `weight_sum_tolerance`, `follow_tolerance`, `bend_degrees`, `max_pose_edge_stretch` and `intersection_growth_tolerance`; the `deformation` section sets what counts as a tear.

## What an engine will change

Two numbers are measured for every mesh and decide no check, because nothing is wrong with the file: the weights are the ones the source had.

- `max_bone_influences` and `bone_influence_counts`: how many bones a vertex is weighted to, and how many vertices are weighted to each number of bones.
- `small_weight_count`: weights above 0 and below 1/255, one step of a weight stored in 8 bits.

Measured the same way:

- the skeleton's root bones, all of them and those an export with deform bones only would write (`measurements.skeleton`); a note says so when there is more than one, and more than one in the export fails the check `engine_import`;
- an armature or mesh that is mirrored (an odd number of negative scale axes) or scaled differently on each axis, and whether a mesh is mirrored in the scene (`mirrored_in_scene`), which its own scale does not tell when the armature is mirrored. Mirrored in the scene sends `engine_import` to review; different scales on the axes decide nothing, because Unreal Engine imported such a mesh correctly;
- bones, a mesh's materials or a mesh's morph targets that Unreal Engine would take for one name: it drops what stands before a colon, replaces characters a name cannot hold, and does not tell upper from lower case.

### Weights in 8 bits

Unreal Engine stores weights in 8 bits unless a mesh is imported with "Use High Precision Skin Weights". `validate` calculates what that costs, without Unreal: it stores the weights as the engine does and asks, in every pose of the bend test and in the compound poses, how far a vertex ends from where exact weights would carry it. The furthest of them is in `validation.unreal_import`:

- `largest_distance_cm`, with the `part_id` and the `pose`, and `limit_cm`: 0.1 cm, the limit the [Unreal check](UNREAL_VERIFICATION.md) holds a posed character to;
- `high_precision_skin_weights`: whether the distance is over the limit; `null` when nothing was measured. Then `engine_notes` has a sentence too, and `export` puts the answer into its manifest.

No check depends on it: it is a setting of the import and not a fault of the mesh. The calculation was within 0.0006 cm of what Unreal 5.9 did, in every pose of three characters ([record](UNREAL_VERIFICATION.md#weights-in-8-bits)). It covers precision only, not what is lost beyond 8 bones. A pose that bends further than these can move a vertex further.

`inspect` warns of the scale and the root bones of a source in its report as well.

They are in `validation.measurements.meshes`. Where a mesh has vertices on more than 8 bones, `validation.engine_notes` says so in a sentence, and `export` copies those sentences into the warnings of the export manifest. More than 8 influences on a vertex also makes the check `bone_influences` `needs_review`, because Unreal Engine keeps at most 8 by default and changes the deformation; a person can approve it. This is a review gate, not a repair: weights are never cut or normalized. Weights below 1/255 are counted only: whether losing them shows is what the [calculation](#weights-in-8-bits) tells. The ordinary pipeline fixture uses at most 3 influences per vertex; a dedicated 19-influence fixture tests the review gate, and the Unreal import sample is exported as unvalidated for that diagnostic only.

## Limits

- **The tear limits rest on few characters**: set on five, checked on seven and then on more ([results](REAL_CHARACTER_RESULTS.md#the-compound-poses-on-real-characters)). Dense sound characters stay at 0.025 or below; the least damaged mesh is at 0.033. One accepted character comes within 5% of the length limit.
- **A coarse mesh can be held for a sound fold**, and a skirt or cape with chains of bones for one chain turned alone, which no animation does. Both cost a look at the picture.
- **A joint that collapses is not caught.** Many short edges shrinking near the joint look like a fold to these limits. Surface area and volume are recorded for the reviewer.
- **Bending tests one bone at a time, about one axis, by one angle**, and only this decides. The four compound poses are measured and not judged: their angles are choices, [no limit separates](REAL_CHARACTER_RESULTS.md#the-compound-poses-on-real-characters) what they show from what the bend test shows, and they are not a walk or any animation. Neither looks for self-intersection or volume loss.
- **Intersections are judged at rest only**, between parts, not within a part. Crossings in the compound poses are recorded beside the count at rest; they are not compared with the source's own crossings in the same pose.
- **Compound poses need a skeleton the pose classifier reads as a humanoid**: a mirrored pair of arms and of legs. Any other rig gets none; of twenty-two real ones all were read. Fingers, neck, head and feet are never turned.
- **Left and right are compared as sums per bone pair.** Bones are paired about X = 0 by position, so a character that does not stand on the centre plane gets no pairs. Mirrored vertices are not compared.
- **The distribution figures are recorded, not judged.** No limit is set on area and volume change.
- **`seams` looks at each part's own open edges.** It does not measure whether the edge of one part meets the edge of its neighbour. An edge the asset was given with passes without a person looking at it, also when the author left it open by mistake, unless it ends at a fold: the check tells what the pipeline did from what it was given, not a sound mesh from a faulty one. Edges where more than two faces meet are counted and not judged by themselves. The tolerance for "the same place" is 20 to 450 times the offset seen on six real characters, 0.0000008 ([results](REAL_CHARACTER_RESULTS.md#the-baseline-tolerances-on-six-characters)); no case that is close and should not match has been tried.
- **The check reads the file through Blender's importer.** Unreal's import is checked apart from it, by hand and in an engine ([Unreal Import Verification](UNREAL_VERIFICATION.md)).
- **The bend test's cost grows with bones times vertices.** It has not been timed on a production character.
- The automated tests use generated fixtures and Blender 4.5.18. Runs on real characters were made by hand ([results](REAL_CHARACTER_RESULTS.md)).
