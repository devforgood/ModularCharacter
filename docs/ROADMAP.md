# Remote-first execution plan (2026-12-26)

This execution track is for periods when the project owner cannot run Blender or Unreal Engine locally. It prioritizes work that can be implemented and regression-tested through Python fixtures and GitHub Actions. It does **not** treat CI success as proof of visual quality or Unreal Editor compatibility.

## Operating rules

- Work in small, independently reviewable steps, normally one issue and one pull request at a time.
- Keep Blender tests split into the existing parallel groups: face, segmentation, pipeline, rig, texture, and assets. Keep `fail-fast: false`.
- For each step: inspect current code and issue acceptance criteria; implement; add focused unit/fixture tests; update docs; run available local static checks where possible; open a PR; verify all required CI jobs; then proceed.
- Do not remove tests, weaken assertions, or silently skip unavailable integration checks to obtain a green CI.
- Mark checks requiring a real Blender GUI, Unreal Engine 5.9 Editor, ComfyUI runtime, visual review, or licensed production assets as **owner-local verification pending**.
- Keep issues open while any acceptance criterion requiring owner-local verification remains incomplete.
- Report separately: code implemented, automated CI passed, and runtime/visual verification passed.

## Remote-first execution queue

| Order | Work | Issue | Remote work | Owner-local gate |
|---|---|---:|---|---|
| 0 | Confirm baseline after PR #40 and animation coverage PR #42 | — | PR #42 merged as `c9feaf5`; its PR CI passed Quality and all five Blender groups | Run the report against real AnimSequence assets in UE 5.9 (issue #36 remains open for this engine-level check) |
| 1 | Skeleton structural diagnostics | [#32](https://github.com/devforgood/ModularCharacter/issues/32) | Code, deterministic diagnostics, and pure tests are already on main; no further remote implementation is required for this slice | Done 2026-12-27: Unreal 5.9 keeps the first root only, so several roots are `failed` ([record](UNREAL_VERIFICATION.md#several-root-bones-and-mirrored-meshes)) |
| 2 | Explicit FBX axis/scale settings and manifest | [#26](https://github.com/devforgood/ModularCharacter/issues/26) | Make export settings explicit, serialize them, validate schema and add regression tests | Done 2026-12-27: named options and defaults give the same result ([record](UNREAL_VERIFICATION.md#named-fbx-options-and-the-exporters-defaults)) |
| 3 | Texture repaint quality metrics | [#30](https://github.com/devforgood/ModularCharacter/issues/30) | Implement measurable before/after diagnostics for detail loss, seams, stripes and UV overlap | Human visual calibration on real repaint samples |
| 4 | Skin/clothing texture contamination | [#35](https://github.com/devforgood/ModularCharacter/issues/35) | Improve UV-aware detection/repair tests and conservative review gates | Evaluate on genuinely contaminated licensed characters and human-approved repairs |
| 5 | Standalone ComfyUI Extension | [#37](https://github.com/devforgood/ModularCharacter/issues/37) | Implement adapter, workflow state persistence, approval gates, API/stand-in tests and install docs | Done 2026-12-27: pause, approve, reject, resume and stop in a real ComfyUI ([record](COMFYUI_RUNTIME_VALIDATION.md#record-2026-12-27)); left: the nodes for single steps, a second computer, other versions |
| 6 | Complete reusable body reconstruction | [#38](https://github.com/devforgood/ModularCharacter/issues/38) | Define interfaces, provenance, template fitting contracts, missing-region reports and synthetic fixtures | Judge reconstructed geometry/UVs and deformation on real characters |

## Blocked / parallel follow-up

- [#21](https://github.com/devforgood/ModularCharacter/issues/21) Bone influence diagnostics: code and CI are in place; done 2026-12-28: `validate` calculates what 8-bit weights cost and the manifest says which setting to import with; both settings were run in UE 5.9 ([record](UNREAL_VERIFICATION.md#weights-in-8-bits)). The issue is closed.
- [#8](https://github.com/devforgood/ModularCharacter/issues/8) Deformation threshold calibration: continue data analysis and add measurement tooling remotely, but do not relax thresholds without representative real-character review.
- [#13](https://github.com/devforgood/ModularCharacter/issues/13) and [#33](https://github.com/devforgood/ModularCharacter/issues/33) Segmentation: add reproducible fixtures and metrics where possible; real single-mesh body/clothing ground truth and visual review remain required.
- [#29](https://github.com/devforgood/ModularCharacter/issues/29) and [#31](https://github.com/devforgood/ModularCharacter/issues/31) Detection rules and additional views: improve deterministic tests remotely; keep calibration pending until measured against reference labels.

## Current baseline

- 2026-12-26: PR #55 merged as `193676ea4ba27efc3e65769496a3462c9e30c510`; Phase 3 rigid landmark registration now has arbitrary-axis rotation regression coverage and all six CI jobs passed. Phase 4 region displacement diagnostics are in progress; they summarize residual vectors only and do not deform meshes.

- 2026-12-26: PR #50 merged as `0fa52530d9129c22886ef8036ebc7472edb9bf5a`; body reconstruction Phase 1 assessment contract is on main. PR #52 merged as `0c1dfeb12b3f06fe8761d24ec3302afaf9eca68b`; Phase 2 hash-bound template profile metadata contract is on main and its Quality CI passed. PR #54 merged as `bbb3bc8c29109a36189d0fd4c57af6d50f50ce38`; cross-process run-lock contention is covered by a deterministic subprocess regression test, with Quality and all five Blender CI groups passing (6/6). Phase 3 rigid landmark registration initialization is under review in PR for source-to-template transform and residual reporting; it does not deform meshes or reconstruct geometry.

- 2026-12-26: PR #49 merged as `4a96dec14f5563acabbf7501d5883ee5cfad273e`; normalized edge-length distributions (p50/p90/p99/p999) are now reported for all edges and over-limit edges. CI passed Quality and all five Blender groups (6/6). This adds diagnostic context only; deformation thresholds and `needs_review` policy are unchanged. Issue #8 remains open for owner visual review of representative real-character reports before calibration.
- 2026-12-26: PR #40 merged as `daffc1a7f75c70e4e7dfefd2947739afd6dcd846`; PR #42 merged as `c9feaf5abf5c20da5ba5511e12ce874a55032e4e`.
- Main CI run [#183](https://github.com/devforgood/ModularCharacter/actions/runs/51869749817) passed Quality and all five Blender groups; PR #42 CI [#185](https://github.com/devforgood/ModularCharacter/actions/runs/51871269993) also passed all six jobs.
- The CI Blender version is 4.5.18. This result is not a substitute for the separate Blender 5.3/Unreal 5.9 checks documented in [Unreal Verification](UNREAL_VERIFICATION.md).

---

# Roadmap

Selected policy: **Hybrid Skeleton**, **Same-Skeleton First**, and **Rigged + Unrigged A-pose normalization**. Preserve source rigs by default; only explicit validated conversions target a versioned project canonical skeleton. MVP assembly accepts exact structural + bind-pose matches; since 2026-12-28 also a garment [converted](CONVERSION.md) to the target skeleton, once a person has approved that conversion.

Status: [x] implemented, [~] partially implemented, [ ] not started. An implemented item has code and tests; what was tried on real characters or in Unreal is said in its text. Last compared with the code on 2026-12-29.

## Order of work

Set with the project owner on 2026-12-24. The phases below stay the full checklist; this is the order the open items are taken in.

**Stage 1 — make what exists hold**
1. Close the issues whose work is on main, after checking each. Checked on 2026-12-24: #22 (atomic writes) met its conditions and is closed. Of the other six, whose code was on main with a condition still open, #21, #23, #26 and #32 are closed since; #29 and #31 stay open:
   - #21: vertices with more than eight bone influences now set the check `bone_influences` to `needs_review`, which a person can approve (decided with the project owner on 2026-12-27); weights are not truncated or renormalized. What storing weights in 8 bits costs is calculated since 2026-12-28 and decides the import setting in the export manifest, checked in Unreal 5.9 ([record](UNREAL_VERIFICATION.md#weights-in-8-bits)). Closed.
   - #23: Closed 2026-12-25 — `segment`, face, material and contamination commands and model processes keep logs; the run report names each stage's logs (schema 1.8). Timeout output is also preserved by `run_program`.
   - #26: the condition is met on 2026-12-27 — Unreal gives the same result with the options named and left out. Closed.
   - #29, #31: the rule file and the extra views exist; neither was measured on the four reference characters, and no rule value is set.
   - #32: tried in Unreal 5.9 on 2026-12-27 — several exported roots now fail the check `engine_import`, a mirrored mesh needs review. Closed.
2. Take one real character from `inspect` to `export`. Reached on 2026-12-27 with Eidos and girl2, on the project owner's approvals of the pose and of open edges at folds ([results](REAL_CHARACTER_RESULTS.md#a-game-rig-with-helper-bones-and-a-character-without-a-rig)); both were made ready by hand in a copy first. What follows is about the character tried before them. On 2026-12-24 open edges are compared by place with those the asset was given with ([Validation](VALIDATION.md#seams)): all 1,302 of the character's two parts are the asset's own, and the body part passes. 8 open edges of the clothing part end where more than two faces meet (30 such edges in two clothing shells), and those are held for review, so `run` still stops at `validate`. A person can now approve a check that validation sent to review ([Validation](VALIDATION.md#approving-a-check-that-needs-review)), so the way to an export is there; no person has looked at this character and approved it. Open: faces that meet in threes, which validation counts and does not judge. The separation's own check of what the parts kept passed.
   - Review by a person, in three steps (agreed 2026-12-24): (a) the record of an approval of a validation check — done; (b) one page per run that shows the stages, what each made, the pictures and findings to judge, and the command to approve — done (`runs/<run_id>/review.html`, [Run](RUN.md#the-review-page)); (c) a screen with approve, reject and request-changes, which writes the same records and lets the run resume — first ComfyUI slice built under issue #37: Core's JSON review interface, review panel and routes, gate node, pipeline nodes, stop/monitor and setup check. Tried in a real ComfyUI on 2026-12-27 ([record](COMFYUI_RUNTIME_VALIDATION.md#record-2026-12-27)); nodes for the single steps from `extract` to `export` exist since and have not been run in a ComfyUI. The pictures of open edges, crossings and tears are drawn when a run stops at validation; viewing in 3D in the browser comes later.
3. Calibrate the deformation and validation limits on what real characters measure ([issue #8](https://github.com/devforgood/ModularCharacter/issues/8)). Started on 2026-12-24 with the two baseline tolerances on six characters ([results](REAL_CHARACTER_RESULTS.md#the-baseline-tolerances-on-six-characters)): both stay, one of six characters passes validation. Open: a judgement by eye of what is held for review, the customization limits, a rule that is fair to long edges, a bend test of more than one bone.
4. Segmentation ([issue #13](https://github.com/devforgood/ModularCharacter/issues/13)), ended by two things: reference labels for a mesh with clothes and body in one surface, and one run of the mask propagation experiment ([issue #33](https://github.com/devforgood/ModularCharacter/issues/33)).
5. Fewer false suspicions of texture contamination ([issue #35](https://github.com/devforgood/ModularCharacter/issues/35)), and limits that tell a good repaint from a bad one with the measures of [issue #30](https://github.com/devforgood/ModularCharacter/issues/30). Neither is a stage of `run`, so they come after the path to an export.

**Stage 2 — the pipeline as a whole**
- Combine parts of different real characters. Measured on 2026-12-24 on six ([results](REAL_CHARACTER_RESULTS.md#parts-of-different-characters-on-one-skeleton)): the gate rejects all 30 pairs (`bind_pose_mismatch`, 26 of them `skeleton_structure_mismatch` too), so nothing was combined, and the stages after it were run only on one character from two assets, on development approvals. Since 2026-12-28 a garment can be converted to another character's skeleton (stage 3 below), which brings a common size, a measure of fit and an approved crossing with the body it was converted for. Since 2026-12-30 any crossing of parts of different assets can be approved once and kept ([Validation](VALIDATION.md#keeping-an-approved-crossing)); not tried on real parts yet. Open (KI-29): incomplete bodies. Two garments for one place go to review since 2026-12-29, by their subcategory ([slots](ASSEMBLY.md#garment-slots)). `run --part` chooses parts, and a rejection names the bones that differ; `validate` names a part that is there twice (2026-12-24).
- Animation in Unreal Engine 5.9: the bones an AnimSequence drives ([issue #36](https://github.com/devforgood/ModularCharacter/issues/36)), and the Unreal side of issue #24 run in an engine.
- Running a failed stage again, and recovery from a run that broke off: done for `run` on 2026-12-24. `resume` goes on after a failure or a kill in any stage, also when no report was written yet, and no Blender outlives a killed run ([Run](RUN.md#while-a-run-is-going)). A lock left by a killed process is taken over by the next command ([Run](RUN.md#lock-files)). Open: the single commands have no marker.

**Stage 3 — the wider goal**
- Weight transfer between different skeletons ([issue #34](https://github.com/devforgood/ModularCharacter/issues/34)): [`convert`](CONVERSION.md) does it for garments, by the design in [Converting a Part to Another Skeleton](CONVERTIBLE.md#11-stages). Always for a person to review.
   - Done from 2026-12-28 to 2026-12-30: stage 0 (the gate says how large both skeletons are and names every bone that differs), stage 1 (the same bones in other places), stage 2 (other bones, through a mapping file a person went through), stage 3 (comparison with the author's weights, pictures, `reviews` and `decide`, `run --convert`; since 2026-12-30 approved crossings of other parts, question Q4), stage 4 (two converted garments imported into Unreal 5.9), and fitting of the limbs on request (`--fit-limbs`).
   - Seen on three real characters ([results](REAL_CHARACTER_RESULTS.md#the-first-conversions)): the result follows the skeleton and tears in more bends than the original. Nobody has judged one for use.
   - Open: approved crossings tried on real parts, everything of stage 5, questions Q6 to Q11 for the owner, animation clips on a converted garment.
- Pose and rig for unrigged models.
- Fitting of garments: length and direction of the limbs only, see above; nothing fits a garment's width.
- Part swapping at runtime in Unreal.
- A look at Mutable.

**On hold** until the stages above call for them: face repair (issues #14 to #18), numeric customization (Phase 9), material refinement (issue #11).

## Phase 0 — Foundation
- [x] Repository, package structure, documentation, CI, and initial schemas.
- [x] Blender headless inspector and generated fixture tests.
- [x] Standard-library inspection core: topology diagnostics, hashing, report-to-character conversion.
- [x] Select repository license before accepting external contributions or redistributing fixtures. Apache-2.0, chosen by the project owner on 2026-12-24.

## Phase 1 — Inspection hardening
- [x] Import FBX, OBJ, GLB/glTF, and inspect BLEND startup scenes.
- [x] Generate schema-validated inspection reports and character records.
- [x] Report world transforms/quaternion mode, materials/textures, shape keys, actions, raw and welded topology.
- [x] Run Blender 4.5.18 fixture tests in CI.
- [~] Validate real rigged character assets. Eight were inspected by hand ([results](REAL_CHARACTER_RESULTS.md)); the automated fixtures are still synthetic (KI-14).
- [x] Record the axes and unit the source file states, read from the FBX file itself, and what its actions animate (KI-4).
- [ ] Expand Blender version matrix after selecting supported versions (KI-7). On Blender 5.3 (2026-12-22) seven tests of `tests/test_blender_segmentation.py` failed: the segmentation fixture adds a shape key that Blender 5 starts at value 1, so the render drew the mesh 1.1 times wider than the face map (silhouette mismatch 0.036, limit 0.005). Fixed: the fixture sets the key to 0, and the face map is drawn from the mesh as the render draws it, with shape keys and modifiers that keep the vertices; a test renders the fixture with its key on. The whole suite passes on 5.3.

## Phase 2 — Contracts and deterministic extraction
- [x] Character, part, skeleton-profile, pose-profile, and assembly-plan schemas, and a job manifest schema. Code writes all of them and tests validate what it writes; they still grow by minor versions.
- [x] Canonicalize part taxonomy and subcategories. Code and configuration accept the six canonical categories only.
- [x] Implement object-level extraction for already-separated meshes (`python -m modularcharacter extract`).
- [x] Implement material-assignment extraction for joined objects (`--mode materials`).
- [x] Preserve UV/material/transform/shape-key/weight/provenance data; checked by importing the extracted part files again.
- [x] Add topology and attribute-preservation fixtures (`tests/blender/make_fixture.py`, `tests/test_blender_extraction.py`).
- [x] Add validated pipeline configuration and a job workspace with manifest (`config/pipeline.example.yaml`).
- [x] Run extraction on real character assets: eight third-party samples, measurements in [Results on Real Characters](REAL_CHARACTER_RESULTS.md). Partial pass, nothing approved (KI-23).
- [x] Part files carry their textures in every format: FBX parts and FBX assemblies embed them (KI-19, 2026-12-23), `.blend` and GLB already did. Checked on generated assets.

## Phase 3 — Classification and segmentation
- [~] Deterministic object/material/vertex-group classifier. Only user-written name rules exist (`extraction.category_rules`); nothing is inferred.
- [~] Segmentation of a single mesh into body and clothing ([issue #13](https://github.com/devforgood/ModularCharacter/issues/13), [Segmentation](SEGMENTATION.md)). Phases 1 to 4 of five are done (the items below); Phase 1 is mesh analysis with raw and welded topology, a face graph, face labels from a file or vertex groups, label refinement by graph cut with protection of thin regions, boundary irregularity and IoU measures (`python -m modularcharacter segment`). Not validated or calibrated on real characters (KI-25). The order of what comes next across the project is in the [README](../README.md#roadmap-and-next-milestones).
- [~] Multi-view renders and projection of 2D masks to mesh surfaces (issue #13, Phase 2). Done: orthographic renders from 4, 8 or 10 directions with a pixel-to-face map, masks read from PNG files, fusion of the views into per-face probabilities that respects visibility. A local SAM 2 can draw the masks from point, box or seed-face prompts (optional, run in its own Python environment; measured on a painted generated mesh, tried on one view of one real character). A local Grounding DINO can turn words given per label into the boxes SAM 2 is asked about (optional; tried on one real character and judged by eye: gloves, boots, belt and hair found, the chest armour not, bare skin taken for trousers in one view). Not done: a measure of that against true labels.
- [ ] Evaluate replaceable local AI candidates on licensed character fixtures.
- [x] Boundary reconstruction (issue #13, Phase 3): the boundary is smoothed as a curve and the faces along it are cut in a derived copy, with checks of what the copy kept and rollback (`--boundary-refine cut`).
- [x] Separation into one part file per label (issue #13, Phase 4): open edges left open and counted apart from the source's, every part read again and compared with the source (names, transform, bones, positions, weights, shape keys, UVs, custom normals, colour attributes, materials) with rollback, part records with an extended `segmentation` object (part schema 1.3), a note in the job manifest (`--separate`).
- [x] Use of segmented parts in `plan` / `assemble`: `segment --job-workspace` puts the job's pose profile on the part records, `plan` reads the workspace's `segmentation` folder, and the gate rejects a part whose segmentation needs review (`segmentation_needs_review`). Run to the end on a generated box only.
- [~] Evidence for faces no view shows. An optional inference from shells (`--shell-evidence`) labels the hidden side of a piece whose seen side is nearly all one label; 3.4 % of the area on one real character. Nothing looks at hidden faces.
- [x] Labels given per shell: a list and a picture of every shell (`--list-shells`) and a label file per shell (`--shell-labels`). On one real character of 63 shells it gave a complete labelling, used since as the reference that model masks are measured against (clothing IoU 0.54 to 0.78).
- [x] For meshes built of shells, decide a shell's label from the masks instead of filling faces in from neighbours (`--shell-vote`): 35 of 63 shells decided on one real character, none wrongly; the rest left for a person.
- [x] A recorded way for a person to approve a segmentation or a converted pose that was sent to review: `approve` writes `approvals.json` with reviewer, note and the hashes of the files reviewed; the gate takes an approval only while those hashes hold, and only for "needs review" ([Compatibility Gate](COMPATIBILITY.md#approvals)). Nothing is approved automatically.
- [ ] A real approval by someone who knows the asset. With development test approvals the one real character taken through `segment --separate` was assembled and validated up to its seams (2026-12-24): its crossings are those the asset had before its pose was converted (issue #27) and its open edges lie where the asset has them, but 8 of them end at folds and stay in review.
- [x] Confidence score and bands for a segmentation (issue #13, section 8), uncalibrated; a result below the threshold needs review (`--confidence-threshold`).
- [~] Validation on real characters and calibration (issue #13, Phase 5). Reference labels from the authors' own objects on four real characters (`tools/segmentation_truth.py`, `data/ground_truth/segmentation/`), a scoring command (`segment-score`), and the automatic path measured with one fixed word list ([results](SEGMENTATION.md#정답-라벨과-채점), 2026-12-22): voting per raw shell (`--shell-unit raw`, added) is right on 76–98 % of what it labels, filling from neighbours on 67–83 %; bare skin is mostly not found by words; the confidence score does not separate good runs from bad. The shell vote's thresholds are now set from these four (at most 2.2 % wrong on each; leave-one-out within 3 % on two of four). The optional skin colour step (`--skin-colour`) was remade on 2026-12-24 ([results](SEGMENTATION.md#피부색---skin-colour-선택)): filling gets 6–23 % wrong with it and 13–33 % without on six characters, two of them unseen; next to no gain on generated characters, so it stays off. Generated characters mostly lacked hair: `--hair` finds it with a local CLIPSeg ([results](SEGMENTATION.md#머리카락---hair-선택)), off by default as well. Nova's reference was wrong about its bare belly and thighs and is corrected. The confidence score could not be calibrated: nothing a run knows of itself follows its error. No reference yet for a mesh with clothes and body in one surface.
- [~] Confidence thresholds, provenance, and review artifacts. A segmentation has a score with a threshold, part records say where their labels came from, and there are pictures and an approval for the review. The score could not be calibrated (see above).
- [ ] Test joined body/clothing, face/hair boundaries, and layered garments.
- [~] Face texture repair ([issues #14 to #18](https://github.com/devforgood/ModularCharacter/issues/14)). Done, from #15: where brows, eyes, irises, lips and skin lie on the mesh (`face regions`), and missing detail, material, normal, alpha and UV faults of them (`face diagnose`, [Face Repair](FACE_REPAIR.md), 2026-12-23); the detail limits are calibrated on ten characters. From #16: parts without detail are painted anew in a picture of the face by a local ComfyUI, with workflow contracts and a registry of approved models (`face repair`). From #17: the painting is carried into the textures of a checked copy of the asset (`face apply`). Open in #15: colour anomalies, telling smears from blur, a pixel-to-texel map. Open in #17: brows and lashes as geometry, more than one view. From #18: one command with bounded retries, before and after from three sides, the copy diagnosed anew, and a person's acceptance (`face run`, `face validate`); open: a measure of whether a painting is good. Run from start to end on four real characters on 2026-12-23: two painted and waiting for a person, one with nothing to repair, one with a covered face refused; a repaired copy was imported into Unreal ([results](FACE_REPAIR.md#runs-on-real-characters)). The owner approved SDXL base the same day. Next: brow colour, which nothing checks.
- [~] Skin painted on clothes and clothes on skin ([issue #35](https://github.com/devforgood/ModularCharacter/issues/35)). Phase 1 on 2026-12-23: `texture-contamination inspect` finds and masks suspects from face labels and says why it doubts them ([Texture Contamination](TEXTURE_CONTAMINATION.md), in Korean). Phase 2 the same day: every suspect is looked at in ten views, what no view shows or the views contradict becomes `ambiguous`, and each gets a picture; on four clean real characters false suspicions fell from six to two, both tattoos. Several stains at once hid one another (26 of 42 painted ones missed); a stain no longer counts as evidence for its own colour, and 12 of 42 are missed, 7 of 25 on two characters kept out of the tuning, with no more false suspicions. Repeated UVs and stains that cover most of a garment are still missed. Phase 3 the same day: `texture-contamination repair` fills small regions in a copy with clean surface of the same kind from beside them, across UV seams, treats roughness and metallic by themselves, leaves normal maps alone, and checks that nothing else changed; it refuses shared texels and regions without a fitting donor. On five characters with painted stains 11 of 37 suspects were repaired (16 share their texels with another place, 10 had no donor); of the ten looked at closely eight look natural, one bad one was flagged and one was not. Phase 4 the same day: `texture-contamination inpaint` has the approved image model paint what has no donor, in a close-up computed from the texture, and `repair --inpainted` lays the kept paintings that fit on a copy. Run for real on three such regions of two characters: a flower pattern was continued well, two plain ones got invented ornaments and were rejected; the check does not notice a pattern that breaks off. Not run on a truly contaminated character. Open: calibration on real ones. Phase 5 on 2026-12-24, on four generated characters of two designs, judged from pictures by the AI model that developed it and not by a person: these meshes have an unseen inner wall, and what the views show is now compared by itself. Of ten clear places of contamination 8 are suspected with automatic labels (2 before) and 5 with corrected ones, but only about a third of the suspicions are contamination; the rest are normal materials and wrong labels. Six clean characters have 6 false suspicions (4 before). Thresholds were compared and left as they are. `repair` cleaned two of nine real places well, filled five with traces left and refused two. Not verified: `inpaint` on real contamination, other generators, a person's judgement; UDIM is not supported.

## Phase 4 — Pose normalization
Pose normalization is an asset-level stage that runs before extraction in the pipeline, although it is implemented after it. When it lands, extraction takes the derived A-pose asset as input.
- [x] Run extraction on the derived asset and record `pose_profile_id` on parts.
- [ ] Decide whether a converted skeleton should be comparable with a natively A-pose one (bone orientation is part of the bind-pose fingerprint, KI-20).
- [x] Derive the asset-level rig class from per-part rig status ([mapping](POSE_NORMALIZATION.md#2-input-classes)); recorded as `stages.extraction.rig_status` in the manifest. Based on weight coverage only.
- [x] Implement rig-status classifier: rigged, unrigged, partial, invalid, unknown. The inspector counts weighted vertices per mesh and the pose stage derives the asset's class from the report. Hierarchy is not verified.
- [~] Rigged route: semantic joint mapping, current-pose estimation, non-destructive A-pose transform. Arms and legs are found from hierarchy and geometry without bone names ([Pose Classification](POSE_CLASSIFICATION.md)); an asset in T-pose, or between it and A-pose, is converted in a derived copy ([Pose Conversion](POSE_CONVERSION.md)). Other poses are not converted. Limb weights on cloth far from the limb can be removed, and a cape or skirt cut free and given bones of its own, on request. Cloth bones are also given to an asset already in A-pose, and to a coat open in front (2026-12-22), with boots and trousers that took a share of the skirt's weights given back to the legs.
- [~] Calibrate the pose thresholds and confidence rule on licensed real characters. The deformation limits are calibrated on five characters ([results](REAL_CHARACTER_RESULTS.md#calibration-of-the-deformation-limits)); the angle thresholds are not (KI-23). Checked afterwards on seven more characters (Mixamo downloads, 2026-12-22, [results](REAL_CHARACTER_RESULTS.md#the-limits-on-seven-more-characters)): four of five meshes held for review were damaged by eye, one was a sound fold on a low-polygon mesh, none that passed was damaged; the limits stayed. Looked at with the compound poses on twenty-two characters (2026-12-28, [results](REAL_CHARACTER_RESULTS.md#the-compound-poses-on-real-characters)): the limits stay, compound poses stay unjudged, no rule for long edges separates sound from damaged. The arms and legs of all nine game rigs among them are found since 2026-12-28; five were not before. Open: the customization limits, which are still factors, and the angle thresholds.
- [x] Define derived-copy bake policy for reference/rest-pose changes and bind-data updates: the pose is baked into meshes, shape keys and the rest pose of a derived `.blend` with its own asset ID and a new skeleton profile; animation is dropped.
- [ ] Unrigged route: landmark/region estimation adapter with per-joint confidence and provenance.
- [ ] Implement joint-aware mesh deformation and attribute-preservation tests.
- [ ] Evaluate local auto-rig and weight-generation backends separately; verify code/model/dataset licenses.
- [~] Add symmetry, distortion, self-intersection, weight, and representative-deformation validation. Arm symmetry, edge stretch, weight/attribute preservation and the crossings of a mesh with itself that the conversion added are checked; deformation in representative poses is not.
- [~] Emit pose-profile records and manual-review artifacts for low-confidence/unsupported cases. Profiles are written with `needs_review` and reasons; `run` draws the asset as given and as converted when it stops for a pose review; otherwise there are no review artifacts beyond the profile and, for a torn mesh, `review/pose_conversion.blend`.
- [~] Validate both routes on licensed real character fixtures. The rigged route was tried on real characters ([results](REAL_CHARACTER_RESULTS.md#pose)), none of which can be a fixture here; the unrigged route does not exist.

## Phase 5 — Hybrid skeleton profiling
- [x] Specify and implement fingerprint algorithm v1: deform hierarchy + quantized world-space rest transforms ([Skeleton Fingerprint](SKELETON_FINGERPRINT.md)).
- [x] Add fixtures for exact rigs, renamed/reordered bones, changed bind pose, and missing bones (`tests/test_fingerprint.py`, `tests/test_blender_skeleton.py`).
- [x] Preserve source skeleton and weights as the default path. Every armature gets a source profile; part files keep their armature and weights unchanged.
- [~] Check fingerprints of real rigs across export formats and Blender versions (KI-20). Fingerprint v2 (issue #7): three real rigs saved again by Blender 5.3 as FBX, GLB and `.blend`, and with their armature scale applied, are the same skeleton for the gate; six other characters are not. Not checked: other Blender versions, rigs written by other tools.
- [~] Define versioned canonical skeleton profile and explicit mapping format. The mapping format exists (`schemas/bone-mapping.schema.json`, 2026-12-28) and goes from one character's skeleton to another's. There is no canonical skeleton: the owner decided on 2026-12-28 to convert to the target character's ([Q1](CONVERTIBLE.md#13-questions-for-the-owner)).
- [~] Implement opt-in mapping, transform conversion, weight transfer, and deformation tests. Done for skinned clothing (`modularcharacter convert`, [Converting a Garment](CONVERSION.md)); other categories are refused.
- [x] Keep converted rigs out of MVP assembly until independently validated. The gate takes a converted garment only with a conversion record that holds for its file and a person's standing approval of it.

## Phase 6 — Same-skeleton assembly MVP
- [x] Implement fail-closed compatibility report and rejection reasons (`modularcharacter plan`, [Compatibility Gate](COMPATIBILITY.md)).
- [x] Accept exact fingerprint matches only. Since 2026-12-28 an approved converted garment is the one exception, under its own class `converted`.
- [x] Pose profile requirement: decided in issue #4. Required by default; `--allow-unknown-pose` is an experimental override only.
- [x] Define attachment anchors and deterministic assembly order. Skinned parts are placed by the shared skeleton, rigid ones by an anchor a person gives (`plan --anchors`, `run --anchors`, [Assembly](ASSEMBLY.md#anchors-for-rigid-parts)); without one they stop the plan. Generated props only.
- [~] Assemble head/hair/body/clothing from separate source assets (`modularcharacter assemble`, [Assembly](ASSEMBLY.md)). Works for skinned parts of separate assets on generated fixtures. On real characters: one character from two assets, and converted garments on another character's body, on development approvals. Head and hair of different real characters were not combined.
- [x] Preserve separate meshes and shared skeleton binding.
- [~] Validate categories, transforms, seams, intersections, materials, and pose deformation (`modularcharacter validate`, [Validation](VALIDATION.md)). The tear limits are set on real characters, few of them; four compound poses are measured and not judged. Transforms and seam matching between parts are not checked.
- [~] One command from file to export with one report (`modularcharacter run`, [Run](RUN.md)): extract, plan, assemble, validate, export; stops for review, never relaxes the gate, reuses an unchanged extraction so approvals keep holding. With a label file it also divides a single-mesh character (`--segment-labels`, `--segment-shell-labels`) and reuses an unchanged segmentation; with words (`--segment-words`) local models label the shells their masks agree on and the run stops for a person to name the rest (34 of 73 shells decided on the real character at hand). The one real character at hand reaches validation this way with development approvals and stops there, for 8 open edges at folds (2026-12-24). When the run stops for open shells it leaves a file to complete and a picture of every shell. Named materials can be refined first (`--refine-material`, the numbers of a profile; the later stages work on the refined copy). Rigid parts are placed by an anchor file (`--anchors`), and named garments are converted to the target's skeleton (`--convert`, `--mapping`). Material repainting and baking, face repair and Unreal are not stages of it yet.
- [x] Publish reproducible sample output and automated tests: a generated character of five parts from two files, built by one command and compared with a published record ([The Sample Character](SAMPLE.md)). No real character is part of it.

## Phase 7 — Unreal Engine 5.9
- [~] FBX export/import presets and naming conventions. `modularcharacter export` writes part and combined FBX files with fixed settings and `SK_<Name>_<Category><NN>` names ([Export](EXPORT.md)). The files import into Unreal 5.9 with default settings; no import preset exists.
- [~] Validate shared Skeleton + Leader Pose first. Skinned vertices match Blender for posed bones ([results](UNREAL_VERIFICATION.md#results)); with animation only the cloth was measured.
- [ ] Use Copy Pose only for independent animation/physics requirements.
- [ ] Evaluate Skeletal Mesh Merge as a later optimization.
- [~] Add UE import/animation smoke-test project. `unreal/` and `tools/verify_unreal.py` import exports and compare them with Blender ([Unreal Import Verification](UNREAL_VERIFICATION.md)). `tools/try_cape.py` simulates cape and skirt bones in a scripted motion. It plays animation clips too. Not in CI.
- [ ] Prototype Unreal Mutable as an optional assembly/customization backend and compare it with the separate-mesh path ([proposal](UNREAL_MUTABLE.md)); not a dependency until its acceptance criteria pass.

## Phase 8 — Cross-skeleton expansion
- [ ] Admit approved `compatible` profile aliases after deformation validation.
- [~] Add `convertible` cross-skeleton retarget/weight-transfer workflows. `convert`, and `convertible` in a plan that is given a mapping file, for garments only ([issue #34](https://github.com/devforgood/ModularCharacter/issues/34)). Open: stage 5 of the [design](CONVERTIBLE.md#11-stages), and a converted garment that a person accepts for use.
- [~] Add proportion-aware deformation and garment fitting. `convert --fit-limbs` fits length and direction of arms, legs and trunk ([Fitting the limbs](CONVERSION.md#fitting-the-limbs)); it helped on another build and was no clear gain on a similar one. Width is not fitted.
- [ ] Improve seam repair, occlusion, and automated review.

## Phase 9 — Numeric customization (proposal)
Design and scope are decided in [Numeric Customization](CUSTOMIZATION.md); the first three items are done and the fourth is started; nothing applies a parameter yet. The first implementation is limited to humanoid characters.
- [x] Test that shape keys survive extraction, pose conversion, assembly and export unchanged (generated assets, Blender only).
- [x] Common parameter catalog, and a per-asset deformation profile that maps existing shape keys to it by rules (`modularcharacter parameters`, [Customization Parameters](PARAMETERS.md)). Generated assets only.
- [x] Carry the deformation profile into the export manifest, by exported mesh and morph target name, and check the names in the exported files ([Export](EXPORT.md#customization-parameters)).
- [~] Bone-driven body parameters. `shoulder_width` and `hip_width` are generated from a humanoid rig as bone translations, measured in Blender and held for review ([Customization Parameters](PARAMETERS.md#bone-driven-body-parameters-experimental)). Not applied in any engine; height and build are missing.
- [ ] Generated and transferred morph targets with checks and review.
- [x] Presets, and a Blender preview of an exported character with a preset applied, checked for edge stretch and new intersections (`modularcharacter customize`, [Customization Parameters](PARAMETERS.md#presets-and-preview)).
- [ ] Baking a customized character as a skinned derived copy.

## Material refinement (issue #11)
- [x] Inventory, five PBR profiles, baking, validation command ([Material Refinement](MATERIAL_REFINEMENT.md)).
- [~] Repaint through a local ComfyUI. Run once against a real server with SDXL base on a real character (2026-12-22): runs, keeps everything outside the mask, damages small details (KI-26); every repaint needs review; a real-server test (`-m comfyui`) beside the stand-in tests.
- [~] A measure that can judge a repaint; keeping details out of the mask. What a repaint did is measured (lost detail, lines, repeated motifs, seams; [measures](MATERIAL_REFINEMENT.md#what-a-repaint-did), [issue #30](https://github.com/devforgood/ModularCharacter/issues/30)) to point a reviewer at places; no limit judges it, and details are not kept out of the mask.

## ComfyUI extension (issue #37)
A thin client of the commands: it approves nothing by itself ([ComfyUI Extension](COMFYUI_EXTENSION.md)).
- [x] Review panel, review gate, pipeline nodes, stop and resume, setup check. Run in a real ComfyUI on 2026-12-27 by a script ([record](COMFYUI_RUNTIME_VALIDATION.md#record-2026-12-27)); no person has used the panel yet.
- [~] Nodes for the single steps from `extract` to `export`, with their own review gate. Automated tests only; never run in a ComfyUI (checklist items 30 to 42).
- [ ] Texture and rigging nodes, packaging for distribution, and a try from a second computer and on other ComfyUI versions.

## Body reconstruction (issue #38)
Works on data it is given and creates no missing surface yet ([Body Reconstruction](BODY_RECONSTRUCTION.md)).
- [x] Contracts for the assessment report and the body template, and rigid registration by landmarks.
- [~] Region-aware fitting. Given displacements are applied to a copy in Blender and its geometry is checked. One displacement for each incomplete region is worked out from paired landmarks and fades out over the surface (`body_region_solve.py`). `modularcharacter body-fit` does it from files to a candidate mesh and a report ([Body Fit](BODY_FIT.md)); generated meshes only. Open: rotation and scale of a region, finding landmarks and regions on a character, measuring the candidate's regions for the approval.
- [x] A template with regions and landmarks: `modularcharacter body-template` makes it from the CC0 base mesh of MakeHuman ([Body Template](BODY_TEMPLATE.md)).
- [x] Approval of regions bound to file hashes, in `run` and in the ComfyUI panel; an open one blocks the export.
- [ ] Completing missing regions, with UVs, materials and rig.
- [ ] A try on real characters.

## Definition of done
Every phase requires reproducible inputs/configuration, automated tests or documented validation, structured diagnostics, sample outputs, known limitations, and license review. Syntax checks alone are not end-to-end validation.


## Latest integration update — 2026-12-27

- PR #81 merged to `main` as `4842fca179ae4647916f2ba5727522b350a738e9`. It integrates body-region geometry validation, hash-bound approval persistence, export blocking, run-level review decisions, and ComfyUI review-panel support.
- PR #81 CI passed all six parallel jobs: Quality, Blender face, segmentation, pipeline, rig, and assets.
- PR #79 remains closed without merge; its run/ComfyUI documentation was superseded by the more complete `docs/BODY_REGION_REVIEW_RUN_INTEGRATION.md` included in PR #81.
- Automated CI uses fixtures and the ComfyUI stand-in. Real Blender/ComfyUI runtime and visual acceptance remain owner-local verification pending.
