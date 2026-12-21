# Assembly

`assemble` builds one character file from the parts of an assembly plan. It is the same-skeleton MVP: every part is already skinned to the same skeleton, so assembling means putting the meshes on one copy of that skeleton. Nothing is fitted, retargeted, welded or cut.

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

## What it does

1. Checks that every planned part file still has the SHA-256 the plan recorded.
2. Orders the parts: `body`, `head`, `hair`, `clothing`, `accessory`, then by part ID.
3. Imports the part files in that order into an empty scene.
4. Keeps the armature of the first part as the shared skeleton, named `Skeleton`. Each later mesh is re-bound to it and that part's own copy of the armature is deleted.
5. Names every mesh object after its part ID.
6. Exports the scene without animation.
7. Reads the written file again and compares every mesh with `geometry.triangulated` of its part record: triangles, and open and non-manifold edges after welding by position ([Extraction](EXTRACTION.md#part-file-format)). A part whose record is older than part schema 1.2 has no such numbers and is not compared.

Meshes stay separate objects on one skeleton, which is the form Unreal's shared-skeleton and Leader Pose setups expect.

## Checks during assembly

Each of these stops the run:

- A part file does not contain exactly one mesh and one armature.
- The assembled file, read again, does not hold a part as it was extracted. The plan becomes `failed` and the file is removed.
- The armature in a part file is not the target skeleton. It is measured again from the imported file — structure exactly, bind pose within the [file round-trip tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file) — so a plan edited by hand cannot bring in a part on another skeleton.
- The mesh is not deformed by the armature in its file, or has vertices without weight on it.
- More than one armature remains at the end, or the shared skeleton is no longer the target skeleton.

A failed run keeps no output. The plan is updated to `status: failed` with the reason under `error`; running `assemble` again retries it.

## What the plan records afterwards

The plan file is updated in place:

| Field | Content |
|---|---|
| `status` | `assembled` |
| `output` | file name, format and SHA-256 of the assembled file |
| `assembly` | order, Blender version, the shared skeleton's fingerprints, and for each part the mesh object it became with vertex, polygon and weighted-vertex counts |
| `validation` | check results, below |

| Check | Result |
|---|---|
| `shared_skeleton` | `passed`: one armature that is the target skeleton |
| `weight_integrity` | `passed`: every vertex of every part has weight on the skeleton |
| `categories` | `passed`, or `needs_review` with `category_findings` when there is no body, or more than one body, head or hair |
| `pose_profiles` | `passed` when the plan required passed pose profiles; `not_run` for an experimental override plan |
| `seams`, `intersections`, `pose_deformation` | `not_run` until [`validate`](VALIDATION.md) is run on the plan |

Category findings do not stop the assembly. A character without hair or with layered bodies can be intended.

## Limits

- **No fitting.** Parts are placed where they were authored. A shirt from one character is not adjusted to another character's body; if the bodies differ in shape, the meshes intersect or leave gaps, and nothing reports it.
- **`assembled` means the file was built, not that it looks right.** Run [`validate`](VALIDATION.md) for structure, weight, pose and intersection checks.
- **Skinned parts only.** Unrigged and bone-parented parts never pass the gate.
- **Materials are not merged.** Two parts with a material of the same name keep both; Blender renames the second (`Skin.001`).
- **Under the default policy only parts of assets with a passed pose profile reach this stage**: fully rigged humanoids already in A-pose ([Pose Classification](POSE_CLASSIFICATION.md)). A plan made with the experimental `--allow-unknown-pose` override can also be assembled; the run prints `EXPERIMENTAL`, records `validation.pose_profiles: not_run`, and is a diagnostic result, not a production assembly.
- **Fingerprints must survive the part file format.** A part file is exported and imported again before its armature is compared with the target. The comparison allows the small numeric change a file round trip causes; a real rig whose bone orientation an exporter changes beyond that fails with "bind pose differs" rather than proceeding (KI-20).
- Tested on generated fixtures and Blender 4.5.18 only. Import into Unreal is not tested.
