# Production Readiness: Assessment and Plan

Assessment written on 2026-12-22, against the brief "ModularCharacter — Production Pipeline Completion". It records what exists, what has been checked and how, what is missing, and the order the remaining work is done in. The [Roadmap](ROADMAP.md) stays the item-by-item checklist; this page measures the project against the brief's Definition of Done and is updated when an item changes level.

## Levels

Each capability is given the highest level it has reached:

| Level | Meaning |
|---|---|
| none | No code. |
| implemented | Code exists and runs. |
| tested | Automated tests on generated fixtures, or on mocked integrations, pass. |
| verified | Run on real third-party characters, or with the real external tool (Blender, a local model, ComfyUI, Unreal), and the result was measured or looked at. |
| production-ready | Verified on several real characters with limits calibrated on them, failure paths tested, and nothing in the stage that passes without its checks. |

Test kinds are kept apart, as the brief asks: generated fixtures (`tests/blender/make_*.py`), real assets (never in the repository; recorded in [Results on Real Characters](REAL_CHARACTER_RESULTS.md) and [Segmentation](SEGMENTATION.md)), mocked integrations (`tests/fake_comfyui.py`, stand-in SAM 2 processes), real AI inference (`-m sam2`, needs a local model), and Unreal (`tools/verify_unreal.py`, needs UE 5.9).

## Environment on 2026-12-22

| Tool | State |
|---|---|
| Blender 5.3.0 | present; the whole suite passes on it (868 passed, 4 skipped for want of a model, 2026-12-22 before this work) |
| SAM 2.1 small, Grounding DINO tiny | installed locally on 2026-12-22 (`.venv-sam2` on the existing torch 2.7.0+cu126; checkpoint hashes match [Segmentation](SEGMENTATION.md)); GTX 1060 6 GB; `-m sam2` tests pass |
| ComfyUI | a local install with SDXL base and other checkpoints exists; the material path has not yet been run against it |
| Unreal Engine 5.9 | installed build present; `unreal/` project used by `tools/verify_unreal.py` |
| GitHub | issues are readable; this environment has no GitHub CLI or token, so issue comments are drafted in the commit messages and docs instead of posted. Changes go straight to `main` at the owner's request, without pull requests. |

## Stage by stage

| Stage | Level | Evidence | Missing for production |
|---|---|---|---|
| Inspect | verified | eight third-party samples inspected; schema-validated reports | the stated axes and unit read from third-party files (KI-4); a Blender version matrix (KI-7) |
| Pose (rigged) | verified | T/A classification and T→A conversion on real characters; deformation limits calibrated on 5 characters and checked on 7 more (#8) | angle thresholds uncalibrated; self-intersection added by a conversion is told on generated meshes only, without a calibrated limit; representative-animation validation; poses other than T/A |
| Pose (unrigged) | none | — | landmark estimation, auto-rig evaluation (MIA runs locally for the game, not wired here) |
| Segment | verified in part | scored against reference labels on four real characters; shell-vote thresholds calibrated on them (at most 2.2 % of the labelled area wrong, 29–57 % labelled; leave-one-out within 3 % on 2 of 4); the optional skin colour step cuts what filling gets wrong on six of six, two of them unseen | bare chests and legs of generated characters (their hair is found with the optional `--hair`); no self-assessed signal predicts the error, so every real run needs review; a reference for one-surface meshes |
| Extract | verified | eight real samples; attribute preservation checked by reading parts again | categories from name rules only; one part per object or material (KI-19) |
| Plan (gate) | verified | fingerprint v2 recognises the same rig across formats and scales; fail-closed reasons | canonical skeleton, cross-skeleton conversion (by design later) |
| Assemble | tested; one real run | generated fixtures; one real character assembled with development approvals | fitting, gap detection; anchors for rigid parts tried on a real prop (generated ones pass) |
| Validate | tested; one real character of six passes | structure, weights, materials, follow and bend tests, intersections (told from the crossings an asset already had, by its baseline, also across a pose conversion), open edges (told by place from those the asset was given with; those at folds stay in review) | calibrated intersection and seam limits; whether the edges of neighbouring parts meet; multi-bone poses; self-intersection of an assembled part in a pose |
| Export | tested | FBX read back and compared in Blender | — |
| Unreal | verified for import and skinning | skinned vertices match Blender for posed bones; materials sample base colour, emission colour and normal maps | materials that also have roughness, metallic, specular and alpha, which the import loses ([Textures](UNREAL_VERIFICATION.md#textures)); runtime part swapping, Leader Pose/Copy Pose demonstration, animation checks, Mutable evaluation |
| Material refinement (#11) | verified once | profiles, compositing, baking, validation against `fake_comfyui`; one real character repainted by a real local ComfyUI (SDXL base), files and preservation checked, result looked at (KI-26) | details damaged inside the mask; no measure that judges a repaint, so every repaint needs review |
| Face texture repair (#14–#18) | diagnosis verified on real characters; painted with real inference and put into the textures of three characters | `face diagnose` ([Face Repair](FACE_REPAIR.md)): faces found on 15 of 20, the others (three in helmets) sent to review; missing detail found on 8 of 8 strongly blurred and 3 of 3 generated faces, two false alarms of ten when left out; `face repair`, `face apply`, and all in one with `face run` (run to its end on four real characters on 2026-12-23: [results](FACE_REPAIR.md#runs-on-real-characters); a repaired copy imported into Unreal with its texture) | a judgement of the painting (#18), brows and lashes as geometry (#17); wrong colours; hair cards hide the face |
| Customization (#5) | implemented in part | catalog, shape-key profile, presets and preview; shoulder/hip bone parameters held for review | height and build, morph generation/transfer, baking |
| Orchestration | tested, first unit | `run` ([Run](RUN.md)): materials (the numbers of a profile on named materials, optional), extract, segment (from a given label file, or from words by local models with the open shells left to a person), plan, assemble, validate, export in one command with one report, hashes per stage, stops for review, never relaxes the gate or exports unvalidated; generated fixtures, and one real character as far as validation with development approvals | labels for the shells the models leave open; material repainting and baking, face repair and Unreal as stages; retries; a real character completing a run |

## Definition of Done, item by item

| # | Item | State |
|---|---|---|
| 1 | Real characters through the complete pipeline | not met: no real character has an approved run from inspection to export without development approvals |
| 2 | Segmentation and extraction preserve attributes | met for extraction and separation on real characters (checked by reading the parts again); segmentation quality itself is not yet acceptable (below) |
| 3 | Skeleton compatibility validated | met for rigs Blender wrote (fingerprint v2); other exporters unchecked |
| 4 | Assembly and fitting acceptable | not met: no fitting |
| 5 | Validation catches geometry and deformation problems | partly: deformation limits calibrated; intersections, seams, self-intersection are not |
| 6 | Material refinement with real local inference | runs with real inference (one character); results are not yet acceptable without review |
| 7 | Face repair with real local inference | works on three characters with real inference, onto a copy of the asset whose rest is checked; only good enough after a person chose the painting; the model is approved by the owner |
| 8 | Exports import correctly into UE 5.9 | met for import and skinning on generated and real exports |
| 9 | Runtime part swapping | not met |
| 10 | Reproducible end-to-end tests | partly: `run` takes generated fixtures from file to export under test, and a [sample](SAMPLE.md) is built again and compared with a published record; no real character completes it |
| 11 | Every limitation documented | kept in [Known Issues](KNOWN_ISSUES.md) |
| 12 | No stage bypasses validation silently | holds for every existing stage (fail-closed gate, `needs_review` statuses, export refuses unvalidated plans); to be kept by the orchestrator |

## Inconsistencies found and fixed in this assessment

- The README still said the same rig saved as GLB is rejected; fingerprint v2 accepts it. Fixed.
- The roadmap claimed the whole suite passes on Blender 5.3 from a partial run; the full run (868 passed) now backs it.
- Segmentation had no way to measure a result against reference labels outside the tests (`label_iou` was test-only). `segment-score` and reference cases built from authors' objects fill that gap.

## Order of work

Following the brief's phases, adjusted where a dependency requires it:

1. **Segmentation scored on real characters (Phase B, #13).** Reference labels from authors' own object splits, a scoring command, the automatic path run with one fixed word list on four characters, and the changes the scores justify. Done first because every later stage takes its parts from here, and because the models are now available locally. *First unit done on 2026-12-22 ([results](SEGMENTATION.md#정답-라벨과-채점)): `segment-score`, four reference cases, `--shell-unit raw`, shells left open by a vote stay open through refinement. Second unit, same day: vote thresholds calibrated, an optional skin colour step, and the finding that no signal a run has of itself follows its error. Left in this item: a reference for a mesh with body and clothes in one surface (the Mixamo characters), and a per-shell review list so a person checks only what the vote left open.*
2. **Pose and validation calibration (#8, #6):** intersection and seam limits from the same real characters; how much self-intersection a sound conversion adds; failed assets kept from approval. *A first measure of body showing through clothing did not separate sound from damaged characters (KI-27); deferred.*
3. **Material refinement against the real ComfyUI (#11)**, then **face repair #15 → #16 → #17 → #18**, reusing the material path's ComfyUI client and the segmentation renders. Moved before assembly fitting because the real ComfyUI is available now and the brief requires real inference for both.
4. **Assembly fitting and customization (#5).**
5. **Unreal runtime part swapping.**
6. **Orchestrator** (`modularcharacter run`), with per-stage status, retries, hashes and a single report, then end-to-end regression on real characters.
