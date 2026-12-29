# Converting a Garment

`convert` fits a piece of clothing of one character to the skeleton of another. It scales a copy of the garment, stands it where the target character stands, and **replaces the author's skin weights** by weights taken from the surface of the target's body. The result is a new asset. It never passes by itself: a person has to look at it and approve it.

Implemented in `src/modularcharacter/convert_cli.py`, `scripts/blender_convert.py` and `src/modularcharacter/core/conversion/`. Why it works this way, and what is planned beyond it, is in the design, [Converting a Part to Another Skeleton](CONVERTIBLE.md); this page is what exists.

## Run

```powershell
python -m modularcharacter convert <garment workspace> --part <part ID> `
    --target <target workspace> --body <part ID of the target's body>
python -m modularcharacter approve <derived workspace> --subject conversion `
    --reviewer NAME --reviewed <derived workspace>\review\conversion_poses.png
python -m modularcharacter plan <derived workspace> <target workspace> --target <target workspace>
```

| Option | Meaning |
|---|---|
| `--check` | Measure what a conversion would rest on and convert nothing. `--output FILE` writes the measurements as JSON |
| `--propose-mapping FILE` | For skeletons with other bones: draft a [mapping file](#skeletons-with-other-bones) and convert nothing. Needs no Blender and never writes over a file |
| `--mapping FILE` | The mapping file a person went through |
| `--fit-limbs` | Also [fit the limbs](#fitting-the-limbs) to the target's joints. The same as the setting `fit_limbs` |
| `--scale FACTOR` | Scale by this factor instead of the ratio of the skeletons' heights |
| `--again` | Convert again although the same conversion is there and unchanged. That ends its approval, because the new file has another hash. A conversion made before `convert` drew pictures (record version 1.0) gets them this way |
| `--config`, `--output-root`, `--blender` | As everywhere |

Exit codes: `0` converted and waiting for review (or checked), or the same conversion was there already; `1` the conversion failed; `2` the garment is not one that can be converted, or bad input.

`plan` and `assemble` never convert anything, and no setting makes them. `run` converts the garments its command line names with [`--convert`](RUN.md#converting-a-garment-in-a-run), and stops for the same review.

## What is converted

- a part of the category `clothing` that is skinned, against a part of the category `body` that lies on the target skeleton;
- whose skeleton has the **same bones under the same parents** as the target's (equal structural fingerprints) and rests in other places, or for which a person says in a [mapping file](#skeletons-with-other-bones) which bone answers to which;
- where both parts meet every other [requirement of the gate](COMPATIBILITY.md#requirements): a passed or approved A-pose, equal unit scale and coordinate system, unchanged part files.

Refused, with the reason: a garment that is on the target skeleton already; a garment on one bone alone (that is a rigid part, for which there are [anchors](ASSEMBLY.md#anchors-for-rigid-parts)); a mirrored object; a garment that is a converted part itself (convert the one it was made from).

## Skeletons with other bones

The transfer needs no such file: the weights come from the target's body and are for the target's bones. The file says what becomes of the garment's own bones, so that nothing its author made is dropped unsaid and the two skinnings can be compared.

```powershell
python -m modularcharacter convert <garment workspace> --part <part ID> `
    --target <target workspace> --body <part ID of the target's body> --propose-mapping mapping.json
# go through mapping.json, then
python -m modularcharacter convert ... --mapping mapping.json
```

```json
{
  "schema_version": "1.0",
  "source_skeleton_profile_id": "skeleton-<id>",
  "target_skeleton_profile_id": "skeleton-<id>",
  "reviewed_by": "<name>",
  "bones": [
    {"source": "Bip01-Spine", "target": "Spine"},
    {"source": "Ribbon1", "target": null, "policy": "drop", "note": "hangs from the collar"}
  ]
}
```

(`schemas/bone-mapping.schema.json`.)

- **A person says it.** `reviewed_by` is empty in a draft, and such a file is refused. Nobody verifies the name.
- Several bones may go to one: twist bones to the limb they belong to, four fingers to the one of a mitten.
- `null` says that a bone has no counterpart and needs `"policy": "drop"`. Its vertices then follow the body like all others, which is the finding `bone_dropped`, with their number.
- Every bone with weight in this garment has to be listed. One that is left out refuses the conversion and is named.
- The file is for these two skeletons and no others. It is refused where both have the same bones: there each answers to the one of its name.
- **What the pose profiles found of arms and legs has to agree**, for a file and for equal bones alike: the left upper arm to the left upper arm, and nothing of an arm to a leg or to the other side. Where the pairs are right and are refused all the same, the pose profile took other bones for limbs, such as those of a skirt. Nothing overrides that, because where the garment is placed is measured from the same bones.

[`run --mapping`](RUN.md#converting-a-garment-in-a-run) takes the same file, and `plan --mapping` says which garments it makes [`convertible`](COMPATIBILITY.md#compatibility-class), without letting any pass.

**The draft** pairs the upper arms, forearms, thighs and calves that were found on both, and goes on from there by the hierarchy and by how the bones lie to each other. `role`, `distance` (shares of the height) and `names_equal` say what a guess rests on; they are ignored when the file is read, and no pair is made because of a name. Go through all of it. On real characters with ordinary rigs it had 98 of 100 bones of the trunk and the limbs right and 82 of 100 of the fingers; on game rigs with hundreds of helper bones it was often wrong ([results](REAL_CHARACTER_RESULTS.md#a-garment-on-a-skeleton-with-other-bones)).

## Fitting the limbs

One scale for a whole garment leaves it beside the arms and legs of a character with other proportions: its knees at the other's thighs, its sleeves ending above the hands. With `--fit-limbs` the scaled garment is also **turned and made longer or shorter between the joints**, before the weights are taken. It is off unless asked for, because it changes the shape the author made.

- The joints are those the pose profiles found on both characters: shoulders, elbows, wrists, hips, knees, ankles. All twelve have to be known. No bone of the target has to answer to one of the garment's, so a mapping file plays no part in it.
- Each upper arm, forearm, thigh and calf goes from joint to joint of the target; the trunk from the middle of the hips to the middle of the shoulders; what hangs on a collar bone takes the shoulder to the target's.
- Hands and feet keep their size: a hand turns with the forearm, a foot is only moved. So do the neck and the head. Bones of a skirt that rest below the hips are fitted from the hips to the ankles.
- **Only length and direction change, not width.** A sleeve too narrow for the other's arm stays too narrow, and a heel that stands on the ground may no longer do so.
- A vertex between two of these goes by the author's weights, as it would if the skeleton were moved. Shape keys, custom normals and the recorded open edges go with it.

`fit` in the record says how long each segment became and how far it was turned, and the finding `limbs_fitted` tells the reviewer. It is refused where a joint is missing or two limbs point 90 degrees or more apart.

**Use it where the proportions differ, and compare.** On a stout guard it turned stockings that could not be worn into some that follow his legs; between two guards of nearly one build it was better in some figures and worse in others ([results](REAL_CHARACTER_RESULTS.md#fitting-the-limbs)). Both conversions can stand side by side: they have different IDs.

## What is done

1. **Scale and place.** One uniform scale, the target skeleton's height over the garment's. The scaled skeleton stands on the target's ground, with the middle between its hip joints over the target's. Nothing is fitted to the body's shape, unless `--fit-limbs` asks for [the limbs](#fitting-the-limbs).
2. **Weights.** Every vertex takes the weights of the nearest place on the body's surface, blended between the three corners of the triangle it lies on, cut to `max_influences` bones and made to sum to 1 again.
3. **Bind** to a copy of the target's armature, save, and read the file again: vertices, faces, normals, UVs, colour attributes, shape keys and materials have to be the source's through the recorded scale, offset and fit, and the weights the ones that were written.
4. **Try it.** The garment is moved on the skeleton, bone by bone and in the compound poses of [validation](VALIDATION.md), beside the body. The garment **as its author made it** goes through the same bends and poses on its own skeleton, so that each figure has something to be compared with.
5. **Draw it**, for the person who reviews it.

The source workspace and the target's are only read; the hashes of both part files are checked again afterwards.

## What it writes

A derived asset, `<output_root>/asset-<16 hex>`, with `conversion.json` (`schemas/conversion-record.schema.json`), the part and its record, the target's skeleton profile, `character.json`, `manifest.json` and `review/conversion.blend`, in which the garment stands on the body and can be posed, with a copy beside it that is coloured by its distance from the body (and, in a second colour attribute, by what changed). The 16 digits are a hash of the inputs: both part files, the target's skeleton profile, the settings, the given scale, the content of the mapping file where there is one, and the algorithm's version (`weight-transfer-v1`). The same inputs therefore lead to the same folder, and a second run finds the first one's result and leaves it and its approval alone.

A failed conversion keeps its record with the reasons and no part file. It cannot be approved. It fails when the file does not hold the garment or the target's skeleton, when a vertex has no weight or its weights miss a sum of 1, when weight lies on a bone that does not deform, or when a vertex does not follow the skeleton.

## Reviewing it

`convert` draws these sheets into `review/`. The record lists them with their hashes and says what each shows; they judge nothing.

| Picture | Shows |
|---|---|
| `conversion_rest.png` | The garment on the body: front, side, back |
| `conversion_distance.png` | How far each vertex was from the body: white near, yellow at the inner mark, red beyond the outer one |
| `conversion_changes.png` | What follows something else than the author's: red the opposite side, magenta a leg for an arm or the other way, yellow a limb for the trunk or the other way, blue a rigid piece that bends now, green a vertex of a bone the target does not have. Only when there is any |
| `conversion_bones.png` | Each vertex in the colour of the bone it follows most: the author's front and back, then the transferred front and back. With a mapping file, a bone of the garment has the colour of the one it answers to, and black where there is none |
| `conversion_poses.png` | The four compound poses. Top row: as the author made it; middle: converted; bottom: converted, on the body |
| `conversion_bend.png` | The single bend that tears the converted garment most, author's left, converted right, whole and close. Only when one does |

`comparison` in the record holds the same as figures: which bones tear the garment with the author's weights, with the transferred ones, and only with the transferred ones; and in each compound pose how many edges change their length by too much under both. **Start there and with `conversion_poses.png`.** The author's row is the measure, not a limit: a garment that tears as much as the original did is no worse for the conversion. The two skeletons rest a little differently, so the bends are alike and not the same.

An approval names what was looked at (`--reviewed`): the pictures, or `conversion.blend` where Blender could not draw. A vertex under another surface shows in no picture; the `.blend` is there for that.

**The approval covers the crossing with the reference body too.** An assembly of exactly these two files on this skeleton is not asked about it again, unless they cross farther or in a larger area than in the conversion ([`approved_pair`](VALIDATION.md#intersections)). It covers nothing else: another body, the garment's other neighbours, tears and open edges are reviewed as in any assembly.

`reviews --workspace`, `reviews --plan` and `decide` know a conversion as the subject `conversion`, and so does the ComfyUI extension ([Review requests](COMFYUI_EXTENSION.md#review-requests)). A conversion can be rejected or sent back there as well; that is a record and undoes nothing.

## What the findings mean

None of them decides anything, and the marks are not calibrated.

| Finding | Meaning |
|---|---|
| `scale_large` | Scaled by `size_ratio_band` or more, or by its inverse or less |
| `limbs_fitted` | The shape was changed between the joints: the limb whose length changed most, the one turned most, and how far a vertex moved |
| `off_the_body`, `far_vertices` | Vertices farther from the body than the two `distance_marks`. The farther away, the less the nearest place on the body has to do with the garment |
| `inside_the_body` | Vertices behind the body's surface |
| `body_ends_under_garment` | More than 5 % of the vertices are nearest to an open rim of the body: there is no body under the garment there, and they got the weights of the rim |
| `opposite_side`, `arm_against_leg`, `limb_against_trunk` | The limb a vertex follows most is another one than the author's. The last is common at hips and shoulders where nothing is wrong |
| `bone_dropped` | Vertices followed a bone the mapping file gives no counterpart; they follow the body now |
| `rigid_pieces_bend` | Connected pieces that followed one bone alone, such as buckles and plates, now bend |
| `modifier_kept` | A modifier was kept as it is; a length in it was not scaled |
| `tears_when_bent`, `tears_in_poses` | Edges change their length by more than validation allows |
| `bends_against_author`, `poses_against_author` | The same beside the author's skin weights: how many bones tear the garment under each, and the poses in which more edges change too much than before |
| `no_pictures` | Blender could not draw here |
| `crosses_the_body` | Garment and body cross at rest. The approval of the conversion accepts it |
| `poses_not_measured` | Why the poses were not tried |

## In the gate and the export

A converted part is on the target's skeleton by its fingerprints, but it is never `exact`. Its class is `converted`, accepted only with a conversion record that holds for exactly this file and a standing approval of it. The reason codes are in [Compatibility Gate](COMPATIBILITY.md#compatibility-class). The plan warns that the weights are not the author's, and also when the body they were taken from is not in the plan or has changed. Approvals the garment rested on where it came from are listed with the plan's.

`export.json` lists `conversions` and gives every mesh a `skinning`: `author`, `transferred`, or `anchor`.

## Settings

Section `conversion` of the configuration file; recorded in every conversion and part of its ID.

| Setting | Default | |
|---|---|---|
| `method` | `nearest_surface` | the only one |
| `max_influences` | 8 | bones a vertex may follow |
| `min_weight` | 1/255 | smaller weights are dropped |
| `distance_marks` | 0.02, 0.05 | shares of the height; choose what a finding says |
| `size_ratio_band` | 1.1 | both ways |
| `fit_limbs` | false | [fit the limbs](#fitting-the-limbs) to the target's joints. Recorded only where it is on, so that conversions made without it keep their IDs |

## Limits

- **It can look wrong where the author's garment did not.** On two real characters the converted mesh tore at 12 and 10 of the bones turned one by one, the original at none and 2 ([results](REAL_CHARACTER_RESULTS.md#the-first-conversions)).
- **Nothing makes a garment wider or narrower.** One scale puts the knees of long stockings above a stout character's; [`--fit-limbs`](#fitting-the-limbs) brings them to his, and the stockings still lie inside his thicker legs.
- Blender keeps a custom normal in 16 bits, so where `--fit-limbs` had to turn one it can be up to 0.0056 off its direction (0.3 degrees; on the guard 16 of 9,195 were more than 0.001 off).
- Weights come from whatever is nearest. Skirts, capes, shoulder plates and anything far from the body follow the wrong thing or bend.
- Which open edges are the garment's own is carried over from the workspace it came from (`intersection-baseline.json`), so [`seams`](VALIDATION.md#seams) does not ask about its sleeves and hems. A conversion made before that has no such record, and neither has one whose source has none; `--again` writes it, and ends the approval.
- Two converted garments were imported into Unreal Engine 5.9, and their weights arrived whole ([results](UNREAL_VERIFICATION.md#converted-garments)). Not tried there: animation clips, and a garment with 8 bones on a vertex.
