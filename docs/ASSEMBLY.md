# Assembly

`assemble` builds one character file from the parts of an assembly plan. It is the same-skeleton MVP: parts are already skinned to the same skeleton, so assembling means putting the meshes on one copy of that skeleton. A rigid part without skin weights, such as a helmet, a scabbard or a buckle, is attached to the bone a person names in an [anchor](#anchors-for-rigid-parts). Nothing is fitted, retargeted, welded or cut.

## Run

```powershell
python -m modularcharacter extract hero.fbx
python -m modularcharacter extract outfit.fbx
python -m modularcharacter plan data\output\asset-<hero> data\output\asset-<outfit> --target data\output\asset-<hero>
python -m modularcharacter assemble data\output\assemblies\assembly-<id>\assembly-plan.json
```

- Only a plan with status `planned` is assembled ([Compatibility Gate](COMPATIBILITY.md)). A rejected plan is refused before Blender starts.
- Part files are looked up in `<output_root>/<source asset ID>/`. Pass `--workspace <dir>` for workspaces that live elsewhere.
- The output is written beside the plan as `<assembly_id>.blend`. `--format fbx|glb` or `assembly.export_format` changes the format. This file is what `validate` and `export` read. A `.blend` stores the meshes as they are; GLB stores triangles only ([Extraction](EXTRACTION.md#part-file-format)). The files for delivery are written by [`export`](EXPORT.md).

Exit codes: `0` assembled, `1` the assembly failed, `2` bad input (no such plan, plan not planned, part file missing or changed, Blender not found).

## Anchors for rigid parts

Nothing in a part without skin weights says where it belongs, so a person has to. Without an anchor the gate rejects such a part (`not_rigged`, or `rigid_attachment_unsupported` when it was parented to a bone where it came from) and nothing is assembled. No name, shape or former parent is taken for an anchor.

```powershell
python -m modularcharacter plan data\output\asset-<hero> data\output\asset-<helmet> --target data\output\asset-<hero> --anchors anchors.json
```

```json
{
  "schema_version": "1.0",
  "target_skeleton_profile_id": "skeleton-<id>",
  "anchors": [
    {
      "part_id": "part-<id>",
      "bone": "Head",
      "space": "bone",
      "transform": [[1, 0, 0, 0], [0, 1, 0, 0.12], [0, 0, 1, 0], [0, 0, 0, 1]],
      "note": "crown of the head"
    }
  ]
}
```

- `target_skeleton_profile_id` is the target's, from its `character.json` (`skeleton_profiles`). A plan for another target refuses the file: a bone of the same name rests elsewhere there.
- `part_id` is in the asset's `character.json` and in the output of a rejected `plan`. It depends on the source file, so an anchor holds for that file only.
- `bone` is a deform bone of the target skeleton. Another bone could be missing from an export.
- `transform` is a row-major 4x4 that takes the part's own coordinates (`geometry.bounds_local` in its record, before the object's transform) to `space`, in scene units. It may move, turn and scale. One that mirrors, shears or flattens is refused.
- `space: bone` is the bone's frame at rest: origin at the bone's head, Y along the bone, X the bone's own X, all axes of unit length whatever the armature is scaled by. `space: scene` is the scene with the skeleton at rest. For a part that already lies in its place in its own file, that is `transform.matrix_world` of its part record, copied.
- `run --anchors FILE` takes the same file ([Run](RUN.md#anchors-in-a-run)).
- `note` is optional. Every other entry is required and nothing is filled in. An unknown entry, a second anchor for a part, or an anchor for a part that is not in the given workspaces is bad input (exit code `2`).
- An anchor for a skinned part is rejected (`anchor_not_applicable`): its weights place it.
- At least one skinned part must be planned, because the shared skeleton comes from one.

The file format is [`schemas/attachment-anchors.schema.json`](../schemas/attachment-anchors.schema.json). The plan keeps each anchor as it was given (`parts[].anchor`), where it puts the part in the scene (`parts[].local_transform`), and the name and hash of the file (`anchor_source`).

`assemble` puts the mesh there and binds every vertex to the bone with weight 1. From then on it is a skinned mesh like the others, so validation, FBX export and Unreal's shared-skeleton setup need no special case. The mesh data is not changed: the place is in the object's transform.

## What it does

1. Checks that every planned part file still has the SHA-256 the plan recorded.
2. Orders the parts: `body`, `head`, `hair`, `clothing`, `accessory`, then by part ID.
3. Imports the part files in that order into an empty scene.
4. Keeps the armature of the first part as the shared skeleton, named `Skeleton`. Each later mesh is re-bound to it and that part's own copy of the armature is deleted.
   Anchored parts come after the skinned ones, whatever their category: the mesh is freed of what it was parented to, put in its place and bound to its bone. Vertex groups named like bones of the skeleton are removed first, because with an armature they would become weights; the plan lists them (`attachment.dropped_vertex_groups`).
5. Names every mesh object after its part ID.
6. Exports the scene without animation.
7. Reads the written file again and compares every mesh with `geometry.triangulated` of its part record: triangles, and open and non-manifold edges after welding by position ([Extraction](EXTRACTION.md#part-file-format)). A part whose record is older than part schema 1.2 has no such numbers and is not compared. An anchored part is compared with the part as it was placed: shape, position and binding to its one bone.

Meshes stay separate objects on one skeleton, which is the form Unreal's shared-skeleton and Leader Pose setups expect.

## Body candidate

A plan bound to body reconstruction evidence (`run --body-reconstruction`, [Run](RUN.md#body-reconstruction-review-in-a-run)) names a source mesh and a candidate mesh. The assembler takes the difference between the two and moves the vertices of the body part by it. Weights, UVs, materials and every face stay. Only positions can be carried over, so nothing here fills a surface the body never had.

- The two files (`.obj`, `.fbx`, `.glb` or `.blend`) hold one mesh each, with the same vertices and faces in the same order; only positions differ.
- The source mesh is the part: exactly one skinned part of the asset has its faces in the same place (world coordinates, within the weld tolerance). Vertices the part's file split or reordered are found by place. A part converted to another pose lies elsewhere; take the source mesh from the part file.
- Vertices that lie in one place move together, and the part has no shape keys.

Anything else fails the assembly. `assembly.parts[].body_candidate` in the plan records both hashes, how many vertices moved and the longest move; there is no limit on it, a person sees the figure. Validation then examines the moved body like any other. Moved open edges are not where the asset had them, and the seam check says so. The export still waits for the approval of the regions.

## Checks during assembly

Each of these stops the run:

- A part file does not contain exactly one mesh and one armature.
- The assembled file, read again, does not hold a part as it was extracted. The plan becomes `failed` and the file is removed.
- The armature in a part file is not the target skeleton. It is measured again from the imported file — structure exactly, bind pose within the [file round-trip tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file) — so a plan edited by hand cannot bring in a part on another skeleton.
- The mesh is not deformed by the armature in its file, or has vertices without weight on it.
- The plan's `local_transform` of an anchored part is not what its anchor gives (exit code `2`, before Blender starts).
- An armature deforms the mesh of an anchored part, its file does not hold the coordinates its record describes, or a vertex ends more than 0.0001 scene units from its place.
- A body candidate does not fit ([above](#body-candidate)).
- More than one armature remains at the end, or the shared skeleton is no longer the target skeleton.

A failed run keeps no output. The plan is updated to `status: failed` with the reason under `error`; running `assemble` again retries it.

## What the plan records afterwards

The plan file is updated in place:

| Field | Content |
|---|---|
| `status` | `assembled` |
| `output` | file name, format and SHA-256 of the assembled file |
| `assembly` | order, Blender version, the shared skeleton's fingerprints, and for each part the mesh object it became with vertex, polygon and weighted-vertex counts; for an anchored part also `attachment`: its bone and its bounds in the scene |
| `validation` | check results, below |

| Check | Result |
|---|---|
| `shared_skeleton` | `passed`: one armature that is the target skeleton |
| `weight_integrity` | `passed`: every vertex of every part has weight on the skeleton |
| `categories` | `passed`, or `needs_review` with `category_findings` when there is no body, or more than one body, head or hair |
| `garment_slots` | `passed`, or `needs_review` when garments of different assets take one place on the body, [below](#garment-slots); `garment_slot_parts` lists who is where. Assembly plan 1.16 |
| `pose_profiles` | `passed` when the plan required passed pose profiles; `not_run` for an experimental override plan |
| `seams`, `intersections`, `pose_deformation` | `not_run` until [`validate`](VALIDATION.md) is run on the plan |

Category findings do not stop the assembly. A character without hair or with layered bodies can be intended.

### Garment slots

Two shirts on one character are a mistake; a jacket over a shirt is not. Names cannot tell which it is, so a person decides.

`assembly.garment_slots` in the [configuration](../config/pipeline.example.yaml) lists places on the body (`top`, `bottom`, `footwear`, `gloves`, `headwear`) and the subcategories that take each. A `clothing` or `accessory` part is put in every slot that lists its `subcategory`, in upper or lower case; a dress takes `top` and `bottom`. A list you write replaces the built-in one as a whole.

- **Garments of different assets in one slot** make the check `needs_review`, with a finding that names the parts and their subcategories. A person can [let it pass](VALIDATION.md#approving-a-check-that-needs-review), unlike two bodies.
- **Garments of one asset** are not asked about: a left and a right boot, or a jacket over a shirt, are as the asset was given. A converted garment counts as one of the asset it was converted from.
- **Clothing in no slot is not judged**, and the plan says so: it is listed as `unplaced`, and `assemble`, `validate` and `run` name it when there is a garment of another asset. The check still passes. Nothing sets a subcategory by itself; give it with a [category rule](EXTRACTION.md#categories).

`validate` judges this again from the plan with its own configuration, so an assembly from before the check is judged too. No shape is looked at: a shirt whose subcategory says `boots` is taken at its word.

## Limits

- **No fitting.** Parts are placed where they were authored. A shirt from one character is not adjusted to another character's body; if the bodies differ in shape, the meshes intersect or leave gaps. [`validate`](VALIDATION.md#fit) reports crossings and records how far a garment lies from the body, which no check judges. Between different skeletons a garment is [converted](CONVERSION.md) first.
- **`assembled` means the file was built, not that it looks right.** Run [`validate`](VALIDATION.md) for structure, weight, pose and intersection checks.
- **An anchor is taken at its word.** That the part ends up there and follows its bone is checked. That it is the right bone and place is not; look at the result.
- **One bone per rigid part.** A part hung between two bones, or one that should swing, is not covered.
- **A character with an unskinned accessory in its own file is only partly rigged**, so its pose needs review and its skinned parts are still rejected by the default policy ([Pose Classification](POSE_CLASSIFICATION.md)). An anchor changes nothing about that.
- **Materials are not merged.** Two parts with a material of the same name keep both; Blender renames the second (`Skin.001`).
- **Under the default policy only parts of assets with a passed pose profile reach this stage**: fully rigged humanoids already in A-pose ([Pose Classification](POSE_CLASSIFICATION.md)). A plan made with the experimental `--allow-unknown-pose` override can also be assembled; the run prints `EXPERIMENTAL`, records `validation.pose_profiles: not_run`, and is a diagnostic result, not a production assembly.
- **Fingerprints must survive the part file format.** A part file is exported and imported again before its armature is compared with the target. The comparison allows the small numeric change a file round trip causes; a real rig whose bone orientation an exporter changes beyond that fails with "bind pose differs" rather than proceeding (KI-20).
- The automated tests use generated fixtures only, with Blender 4.5.18, and 5.3 by hand; anchors were tried with no real prop. Assemblies of real characters were exported and [imported into Unreal](UNREAL_VERIFICATION.md#results) by hand.
