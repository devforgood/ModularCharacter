# Converting a Garment

`convert` fits a piece of clothing of one character to the skeleton of another. It scales a copy of the garment, stands it where the target character stands, and **replaces the author's skin weights** by weights taken from the surface of the target's body. The result is a new asset. It never passes by itself: a person has to look at it and approve it.

Implemented in `src/modularcharacter/convert_cli.py`, `scripts/blender_convert.py` and `src/modularcharacter/core/conversion/`. Why it works this way, and what is planned beyond it, is in the design, [Converting a Part to Another Skeleton](CONVERTIBLE.md); this page is what exists (its stage 1).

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
| `--scale FACTOR` | Scale by this factor instead of the ratio of the skeletons' heights |
| `--again` | Convert again although the same conversion is there and unchanged. That ends its approval, because the new file has another hash. A conversion made before `convert` drew pictures (record version 1.0) gets them this way |
| `--config`, `--output-root`, `--blender` | As everywhere |

Exit codes: `0` converted and waiting for review (or checked), or the same conversion was there already; `1` the conversion failed; `2` the garment is not one that can be converted, or bad input.

`plan` and `assemble` never convert anything, and no setting makes them. `run` converts the garments its command line names with [`--convert`](RUN.md#converting-a-garment-in-a-run), and stops for the same review.

## What is converted

- a part of the category `clothing` that is skinned, against a part of the category `body` that lies on the target skeleton;
- whose skeleton has the **same bones under the same parents** as the target's (equal structural fingerprints) and rests in other places. Other bones need a mapping a person gives, which is not implemented;
- where both parts meet every other [requirement of the gate](COMPATIBILITY.md#requirements): a passed or approved A-pose, equal unit scale and coordinate system, unchanged part files.

Refused, with the reason: a garment that is on the target skeleton already; a garment on one bone alone (that is a rigid part, for which there are [anchors](ASSEMBLY.md#anchors-for-rigid-parts)); a mirrored object; a garment that is a converted part itself (convert the one it was made from).

## What is done

1. **Scale and place.** One uniform scale, the target skeleton's height over the garment's. The scaled skeleton stands on the target's ground, with the middle between its hip joints over the target's. Nothing is fitted to the body's shape.
2. **Weights.** Every vertex takes the weights of the nearest place on the body's surface, blended between the three corners of the triangle it lies on, cut to `max_influences` bones and made to sum to 1 again.
3. **Bind** to a copy of the target's armature, save, and read the file again: vertices, faces, normals, UVs, colour attributes, shape keys and materials have to be the source's through the recorded scale and offset, and the weights the ones that were written.
4. **Try it.** The garment is moved on the skeleton, bone by bone and in the compound poses of [validation](VALIDATION.md), beside the body. The garment **as its author made it** goes through the same bends and poses on its own skeleton, so that each figure has something to be compared with.
5. **Draw it**, for the person who reviews it.

The source workspace and the target's are only read; the hashes of both part files are checked again afterwards.

## What it writes

A derived asset, `<output_root>/asset-<16 hex>`, with `conversion.json` (`schemas/conversion-record.schema.json`), the part and its record, the target's skeleton profile, `character.json`, `manifest.json` and `review/conversion.blend`, in which the garment stands on the body and can be posed, with a copy beside it that is coloured by its distance from the body (and, in a second colour attribute, by what changed). The 16 digits are a hash of the inputs: both part files, the target's skeleton profile, the settings, the given scale and the algorithm's version (`weight-transfer-v1`). The same inputs therefore lead to the same folder, and a second run finds the first one's result and leaves it and its approval alone.

A failed conversion keeps its record with the reasons and no part file. It cannot be approved. It fails when the file does not hold the garment or the target's skeleton, when a vertex has no weight or its weights miss a sum of 1, when weight lies on a bone that does not deform, or when a vertex does not follow the skeleton.

## Reviewing it

`convert` draws these sheets into `review/`. The record lists them with their hashes and says what each shows; they judge nothing.

| Picture | Shows |
|---|---|
| `conversion_rest.png` | The garment on the body: front, side, back |
| `conversion_distance.png` | How far each vertex was from the body: white near, yellow at the inner mark, red beyond the outer one |
| `conversion_changes.png` | What follows something else than the author's: red the opposite side, magenta a leg for an arm or the other way, yellow a limb for the trunk or the other way, blue a rigid piece that bends now. Only when there is any |
| `conversion_bones.png` | Each vertex in the colour of the bone it follows most: the author's front and back, then the transferred front and back |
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
| `off_the_body`, `far_vertices` | Vertices farther from the body than the two `distance_marks`. The farther away, the less the nearest place on the body has to do with the garment |
| `inside_the_body` | Vertices behind the body's surface |
| `body_ends_under_garment` | More than 5 % of the vertices are nearest to an open rim of the body: there is no body under the garment there, and they got the weights of the rim |
| `opposite_side`, `arm_against_leg`, `limb_against_trunk` | The limb a vertex follows most is another one than the author's. The last is common at hips and shoulders where nothing is wrong |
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

## Limits

- **It can look wrong where the author's garment did not.** On two real characters the converted mesh tore at 12 and 10 of the bones turned one by one, the original at none and 2 ([results](REAL_CHARACTER_RESULTS.md#the-first-conversions)).
- Weights come from whatever is nearest. Skirts, capes, shoulder plates and anything far from the body follow the wrong thing or bend.
- Which open edges are the garment's own is carried over from the workspace it came from (`intersection-baseline.json`), so [`seams`](VALIDATION.md#seams) does not ask about its sleeves and hems. A conversion made before that has no such record, and neither has one whose source has none; `--again` writes it, and ends the approval.
- **No converted part has been imported into Unreal Engine.** What it does with one is unverified.
