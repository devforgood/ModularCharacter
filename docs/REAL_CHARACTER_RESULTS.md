# Results on Real Characters

**Status: measurements from eight sample files, run once on 2026-12-21 with Blender 4.5.18. Partial pass. No sample is an approved automatic assembly, and no limit was changed because of them.** The sample files are not in the repository; they are third-party characters. What Unreal does with any of the output is untested ([KI-21](KNOWN_ISSUES.md)).

The purpose of this page is to hold the numbers that limits will later be calibrated against. Decisions taken from them are in [Known Issues](KNOWN_ISSUES.md) KI-20, KI-23 and KI-24.

## Samples

All are FBX. Every readable one has a 65-bone humanoid rig stored at armature scale 0.01 and no shape keys.

| Sample | Meshes | Vertices | Rest pose | Read |
|---|---|---|---|---|
| A | 1 (1 material) | 8,094 | T-pose | yes |
| B | 2 | 24,746 | T-pose | yes |
| C | 1 | 16,211 | arms 17.8° below horizontal | yes |
| D | 6 (body, hair, eyelashes, shirt, pants, shoes) | 31,440 | T-pose | yes |
| E, F, G, H | — | — | — | no: FBX 6.1 |

Blender imports FBX 7.1 and newer. The four FBX 6.1 files used to fail inside Blender with a traceback; `inspect`, `pose` and `extract` now refuse them before Blender starts and say why (exit code 2).

## Pose

| Sample | Classified | T-pose to A-pose conversion | Worst edge | Edges over 1.5 | 99% of edges within | Where |
|---|---|---|---|---|---|---|
| A | `t_pose`, 1.0 | `needs_review` | 4.62 | 55 of 22,604 (0.24%) | 1.11 | upper arms and shoulders; 53 shortened |
| B | `t_pose`, 1.0 | checks passed | 1.05 | 0 of 49,898 | 1.05 | — |
| C | `other`, 0.64 | not attempted | — | — | — | — |
| D | `t_pose`, 1.0 | `needs_review` | 11.44 | 55 of 59,073 (0.09%) | 1.38 (shirt) | shirt sleeves (53); hair (2) |

- Sample B is the first real character whose conversion passes every check. The runs had `pose.accept_converted: true`, so its profile became `passed` and the default gate accepted it without `--allow-unknown-pose`. With the setting at its default (off) a converted asset stays `needs_review` until someone has looked at it.
- Sample D's worst edge is in the hair: 2 of its 13,736 edges, one weighted to an arm bone. The shirt is the mesh that actually folds, with a worst edge of 1.88. The worst edge alone does not tell these apart, which is why the distribution is now recorded.
- Sample C rests between the T-pose and A-pose ranges. Conversion from such a pose is not implemented, so it can only be assembled with the diagnostic override.
- Surface area changed by less than 1% in every mesh. Enclosed volume changed by up to 21% (sample D's body), but that mesh is open, so the figure is not a measure of volume loss.

## Assembly, validation, export

Samples A, C and D were assembled only with `--allow-unknown-pose`, and A, B, C and D were exported only with `--allow-unvalidated`. Every part was given the category `body` by one catch-all rule, so `categories` needs review wherever there is more than one part.

| Sample | Parts | `assemble` | `validate` | Bend test: worst edge | Edges over 4 | Open boundary edges |
|---|---|---|---|---|---|---|
| A | 1 | ok (override) | `needs_review` | 17.91, shoulder | 1 of 24,023 | 1,302, all in the source mesh |
| B | 2 | ok | `needs_review` | 6.28, shoulder | 5 of 44,085 | 0 |
| C | 1 | ok (override) | `needs_review` | 8.20, finger | 6 of 50,192 | 276, all in the source mesh |
| D | 6 | ok (override) | `needs_review` | 17.51, head | 6 of 29,348 | 7,413 in four parts, all in the source mesh |

- In every sample the bend test is tripped by a handful of edges out of tens of thousands, while 99% of edges change by a factor of 1.24 or less. Whether those few edges are damage or tight joints has not been judged by eye.
- No open edge was created by the pipeline: every assembled mesh has exactly as many as its part had when extracted, and none came from a material split.
- Parts intersect in samples B (9,422 face pairs: a joint mesh inside a surface mesh) and D (363: body and eyelashes).
- Export read-back passed for every file. Base colour and normal textures are connected in the FBX files. Specular and glossiness textures are written to `textures/` but not connected, and the manifest lists each one.

Front, side and back pictures of the source, the A-pose asset, the assembled file and the exported FBX were made with `tools/render_views.py` and compared by eye: same proportions, textures present, arms lowered in the A-pose files. That is a spot check by one reader, not a quality verdict.

## Skeleton identity

Sample B's file was imported into Blender and saved again as FBX and as GLB, and both copies were run through the pipeline.

| Compared with sample B | Largest bone offset | Quantized values that differ | Gate |
|---|---|---|---|
| B saved again as FBX | 0.000001 | 0 of 780 | accepted |
| B saved again as GLB | 0.000007 | 2 of 780 | **rejected**, `bind_pose_mismatch` |
| A (same bone names, other character) | 0.071 | 439 of 780 | rejected |
| C (same bone names, other character) | 0.325 | 683 of 780 | rejected |
| D (other bone names) | — | — | rejected, `skeleton_structure_mismatch` |

- The gate rejects the same rig when it comes from a GLB copy, over a difference four orders of magnitude smaller than the difference between two characters. This confirms the weakness recorded in KI-20. The gate is unchanged: it still requires equal fingerprints.
- Samples A, B and C share a structural fingerprint and differ in bind pose, as they should: same bones, different proportions.

## Not checked

- Import into Unreal Engine, and animation.
- Whether the edges over the limits are visible defects.
- Customization parameters on these characters, beyond sample A's generated shoulder and hip width (2.21 and 2.56 against a limit of 2.0).
- Splitting a single mesh into head, body and clothing (Phase 3).
