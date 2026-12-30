# ModularCharacter

<p align="center">
  <img src="https://github.com/user-attachments/assets/dcc5c7b6-2bdb-40ee-99f0-ec0e65b5d650" alt="ModularCharacter conceptual project overview" width="100%">
</p>

<p align="center">
  <em>Concept illustration of the ModularCharacter workflow; not a screenshot or evidence of a completed production pipeline.</em>
</p>

<p align="center">
  <img src="docs/images/modularcharacter-overview.svg" alt="ModularCharacter end-to-end overview" width="100%">
</p>

<p align="center">
  <strong>A local-first 3D character processing pipeline for reusable modular characters in Unreal Engine 5.9.</strong>
</p>

ModularCharacter is a Blender- and Python-based asset preparation system. It inspects heterogeneous character files, normalizes supported humanoid poses, separates joined meshes into reusable parts, checks skeleton compatibility, assembles accepted parts, validates the result, and exports assets for Unreal Engine.

It addresses a practical production problem: AI-generated, marketplace, and legacy character assets rarely share the same mesh layout, materials, UVs, rig hierarchy, bind pose, or coordinate conventions. ModularCharacter makes these differences explicit and automates only the transformations it can verify.

> **Project status — prototype, not production-ready.** The pipeline has substantial automated coverage and has been exercised on third-party characters, but no real character has yet completed the full process and received an approved automatic assembly. Some stages are experimental and require human review. See [What works today](#what-works-today), [Known limitations](#current-limitations-and-maturity), and [real-character measurements](docs/REAL_CHARACTER_RESULTS.md).

## The problem

Character assets bought or downloaded as FBX, OBJ or GLB come in every possible state: one mesh or twenty, body and clothes joined or separate, one material or many, T-pose or A-pose, rigged on one of many skeletons or not rigged at all. Reusing the jacket of one character on the body of another means, by hand: cutting the mesh, keeping UVs, weights and normals intact, checking that both use the same skeleton, putting them together, finding where they cut into each other, and exporting something the engine accepts.

ModularCharacter automates those steps as far as they can be automated safely, and says so when they cannot:

- **The source is never changed.** Every step writes a derived copy and records the hash of what it read.
- **Uncertain results fail closed.** A part that cannot be shown to fit is rejected with a reason code, not silently adjusted. "Needs review" is a normal outcome.
- **Everything runs on this machine.** No asset is sent to a service. AI models are optional, replaceable, installed separately and never required.
- **Every claim is measured.** Each stage writes a JSON report that validates against a schema in [schemas/](schemas/), and re-reads its own output to check what it kept.

## System overview

The repository is organized around a local processing core, Blender execution adapters, optional local AI adapters, and an Unreal verification project. Blender/Python performs asset preparation and deterministic validation; Unreal Engine is the downstream import/runtime target.

<p align="center">
  <img src="docs/images/pipeline-stages.svg" alt="Seven stages of the ModularCharacter pipeline" width="100%">
</p>

### Main processing flow

`Inspect → Pose → (Segment) → Extract → Plan → Assemble → Validate → Export → Unreal`

| Stage | Command | What it does | Details |
| --- | --- | --- | --- |
| Run | `run`, `resume`, `stop` | Extraction to export in one command, with one report; stops where a person is needed and takes no shortcut. `resume` gives a run again from its report, as the same command and nothing more. While a run works a marker in its folder says so, and the same run is not started twice. `stop` asks a run that is going to end before its next stage; it ends no process, and the run is then recorded as `cancelled`. `--json` prints how `run` and `resume` ended as one JSON object for a program | [Run](docs/RUN.md) |
| Inspect | `inspect` | Reads an asset in headless Blender and reports objects, topology, materials, rig, shape keys | [Asset Inspector](docs/ASSET_INSPECTOR.md) |
| Pose | `pose` | Finds arms and legs of a rigged humanoid without bone names, labels the rest pose, converts T-pose to A-pose in a copy | [Classification](docs/POSE_CLASSIFICATION.md), [Conversion](docs/POSE_CONVERSION.md) |
| Segment | `segment` | For a single mesh holding body and clothes: labels faces, cuts along the boundary, writes one part per label | [Segmentation](docs/SEGMENTATION.md) (Korean) |
| Score | `segment-score` | Compares a segmentation with reference labels it was not shown (for measuring, not part of a run); reference cases come from characters whose author modelled the pieces apart (`tools/segmentation_truth.py`) | [Segmentation](docs/SEGMENTATION.md) (Korean) |
| Extract | `extract` | Writes each mesh object, or each material region, as a part file with a part record | [Extraction](docs/EXTRACTION.md) |
| Plan | `plan` | The compatibility gate: compares parts with a target skeleton by fingerprint and writes an assembly plan | [Compatibility Gate](docs/COMPATIBILITY.md), [Skeleton Fingerprint](docs/SKELETON_FINGERPRINT.md) |
| Convert | `convert` | Fits a garment to another character, with the same bones in other places or with a person's file of which bone answers to which: scales a copy and takes its skin weights from that character's body. Always needs a person's review | [Converting a Garment](docs/CONVERSION.md) |
| Approve | `approve` | Records that a person reviewed a pose conversion, segmentation or converted garment that needs review, for the files as they are; the gate accepts nothing else in its place | [Compatibility Gate](docs/COMPATIBILITY.md#approvals) |
| Review | `reviews`, `decide` | For a screen or an agent: lists what waits for a person in a run as JSON, and records an answer by request ID — an approval exactly as `approve` does, a rejection or a request for changes as a record that lets nothing pass. A review panel for ComfyUI that calls them, shows how far a run is and can ask it to stop, and nodes that give `inspect`, `run` and `resume` from a ComfyUI workflow, stop at reviews and show a run's report and validation, are in `integrations/comfyui/` (tried in ComfyUI 0.49.0); nodes for the single steps `extract`, `segment`, `plan`, `assemble`, `validate` and `export` are there too and have not been run in a ComfyUI. `reviews` and `decide` also take a plan or an asset workspace that no run made. `versions` prints which pipeline this is and the version of what each command prints | [ComfyUI Extension](docs/COMFYUI_EXTENSION.md), [사용 안내 (Korean user guide)](docs/COMFYUI_EXTENSION_GUIDE.ko.md) |
| Assemble | `assemble` | Puts accepted parts from one or several assets on one shared skeleton, as separate meshes | [Assembly](docs/ASSEMBLY.md) |
| Validate | `validate` | Checks structure, weights and materials, poses the character and looks for parts cutting into each other | [Validation](docs/VALIDATION.md) |
| Export | `export` | Writes FBX files for Unreal and a review GLB, with an export manifest | [Export](docs/EXPORT.md) |
| Unreal | `tools/verify_unreal.py` | Imports the export into Unreal Engine 5.9 and compares the result with Blender | [Unreal Verification](docs/UNREAL_VERIFICATION.md) |

### Supporting workflows

The main character pipeline is complemented by two asset-quality workflows:


| Area | Command | What it does | Details |
| --- | --- | --- | --- |
| Customization | `parameters`, `customize` | Maps existing shape keys to a shared catalog of parameters, applies presets to an exported character in a checked Blender preview | [Parameters](docs/PARAMETERS.md), [Design](docs/CUSTOMIZATION.md) |
| Face | `face regions`, `face diagnose`, `face repair`, `face apply`, `face run`, `face validate` | Where brows, eyes, irises, lips and skin lie on the mesh, from landmarks in renders of the head, what is wrong with their textures, materials and UVs, a painting of what is missing, and a copy of the asset with it in its texture | [Face Repair](docs/FACE_REPAIR.md) |
| Body fit | `body-fit` | Moves the incomplete regions of a body mesh towards a template, by landmarks a person placed, in a copy with a report. Experimental: adds no missing surface, tried on generated meshes only | [Body Fit](docs/BODY_FIT.md) |
| Body template | `body-template` | Makes the template for `body-fit`, with regions and landmarks, from the CC0 base mesh of MakeHuman, which is downloaded by hand | [Body Template](docs/BODY_TEMPLATE.md) |
| Contamination | `texture-contamination inspect`, `repair`, `inpaint` | Finds skin colours painted on clothes and cloth colours on skin, given face labels, with a mask of the texels, what ten views show of each and a picture; suspicions for a person. `repair` fills small ones with clean surface from beside them, in a copy that is compared with the asset; `inpaint` can have an image model on a local ComfyUI paint what has no clean place beside it; a person has to accept it | [Texture Contamination](docs/TEXTURE_CONTAMINATION.md) |
| Materials | `material inspect`, `material refine`, … | Material inventory, profile-driven PBR changes in a copy, optional repainting by a local ComfyUI, baking | [Material Refinement](docs/MATERIAL_REFINEMENT.md) |

All commands are `python -m modularcharacter <command>`. They exit with 0 when done, 1 when the result failed or needs review, 2 when the input was wrong.

## Quick start

Needs Python 3.10 or newer and Blender 4.5 LTS (set `BLENDER_BIN` or put `blender` on `PATH`).

```powershell
python -m pip install -e ".[dev]"

# Look at an asset
python -m modularcharacter inspect "D:\Assets\character.fbx"

# Take it apart: one part per material region, with pose profile and skeleton profile
python -m modularcharacter extract "D:\Assets\character.fbx" --mode materials

# Check the parts against a skeleton (here: its own); the gate writes an assembly plan
python -m modularcharacter plan data\output\asset-<id> --target data\output\asset-<id>

# Assemble what the plan accepts, check it, export it
python -m modularcharacter assemble data\output\assemblies\assembly-<id>\assembly-plan.json
python -m modularcharacter validate data\output\assemblies\assembly-<id>\assembly-plan.json
python -m modularcharacter export data\output\assemblies\assembly-<id>\assembly-plan.json --name Hero
```

No character at hand? `python tools\build_sample.py --blender <blender>` generates two small files and takes them through the whole pipeline to an export ([The Sample Character](docs/SAMPLE.md)).

Everything about one asset goes to `data/output/asset-<id>/`, where `<id>` comes from the hash of the source file: reports, part files, part records, profiles and a `manifest.json` that lists every stage that ran and its result. An assembly, which can take parts from several assets, gets a folder of its own under `data/output/assemblies/`. Each stage's page describes its options.

For a character whose body and clothes are one mesh:

```powershell
# Draw the asset from 8 directions, then give masks drawn over those pictures
python -m modularcharacter segment "D:\Assets\character.fbx" --render-views
python -m modularcharacter segment "D:\Assets\character.fbx" --masks "D:\Assets\masks" --boundary-refine cut --separate
```

### Optional local models

Nothing below is a dependency; the package itself imports neither PyTorch nor any model. Models live in a Python environment of their own and are started as a separate process. Set-up is in [Segmentation](docs/SEGMENTATION.md).

| Model | Used for | Asked by |
| --- | --- | --- |
| SAM 2 | Drawing masks over the view renders | points and boxes, or a few labelled faces |
| Grounding DINO | Finding where to draw from words such as "boots" | words given per label |
| MediaPipe Face Landmarker | Finding the parts of a face in renders of the head | nothing; it looks for a face |
| ComfyUI (local server) | Repainting a base colour texture inside a material's own texels | a workflow file |

No model decides what is clothing. A person says so, with points, seed faces or words; the models outline it; geometry and checks decide what is kept.

## Architecture and engineering principles

<p align="center">
  <img src="docs/images/quality-and-provenance.svg" alt="Source immutability, provenance and review gates" width="100%">
</p>

### Separation of responsibilities

- **Core (`src/modularcharacter/core/`)** — Blender-independent data models and decisions: inspection records, topology diagnostics, part taxonomy, segmentation labels, pose and skeleton profiles, compatibility verdicts, assembly plans, validation results, export metadata, and customization parameters.
- **Blender adapters and scripts (`src/modularcharacter/adapters/`, `scripts/`)** — headless Blender orchestration and operations that touch Blender data: importing, rendering views, mesh editing, pose conversion, extraction, assembly, validation, baking, and export.
- **Vision adapters** — optional local model processes. SAM 2 supplies prompted masks; Grounding DINO can locate prompt concepts before SAM 2 segmentation; MediaPipe Face Landmarker supplies face landmarks. These are isolated from the base package.
- **ComfyUI integration** — optional local workflow execution for texture repainting. It is a helper, not an authority: generated pixels must pass review.
- **Unreal verification (`tools/`, `unreal/`)** — a small Unreal Engine 5.9 project and scripts that import exports and compare skinning results with Blender reference poses.

### Data and safety model

1. The source file is identified by a SHA-256-derived asset ID. The pipeline reads it but does not overwrite it.
2. Each processing stage writes derived artifacts in a job workspace under `data/output/`.
3. Reports and records are validated against versioned JSON Schemas in `schemas/`.
4. Manifests record stage status, source/output identity, settings and provenance.
5. A failed check or uncertain result becomes `needs_review` or a rejection with a reason code. A downstream stage must not silently bypass that decision.
6. Human approval is tied to the exact reviewed file hashes. Changing the files invalidates the approval context.

### What the pipeline preserves and checks

Where supported by the operation, the pipeline checks source-to-output consistency for mesh transforms, vertex positions, topology, UV maps, material assignments, skin weights, shape keys, custom normals, colour attributes, armature data and textures. Exported parts are read back for verification instead of trusting only the in-memory Blender scene.

### Skeleton compatibility policy

The project follows a **hybrid, preserve-first skeleton policy**:

- Keep each imported asset's original skeleton and skin weights by default.
- Build a versioned skeleton profile and structural/bind-pose fingerprints.
- The first automated assembly path accepts exact same-skeleton matches only.
- Do not silently retarget unrelated rigs. A future canonical skeleton conversion must be explicit and validated.
- Pose normalization and skeleton compatibility are separate checks: matching an A-pose does not make two rigs compatible.

## What works today


Measured by more than 1,600 automated tests, several hundred of them running real Blender on generated assets, plus the runs on real characters recorded in [Results on Real Characters](docs/REAL_CHARACTER_RESULTS.md).

- **Inspection** of FBX (also the old 6.1 format), OBJ, GLB/glTF and BLEND, with raw and welded topology diagnostics.
- **Extraction** by object or by material, with UVs, weights, shape keys, custom normals and materials compared against the source after writing.
- **Skeleton profiles** with versioned structural and bind-pose fingerprints, and a **compatibility gate** that accepts exact matches, and garments whose conversion a person approved, and names the reason for every rejection.
- **Pose**: classification of a humanoid's rest pose and conversion from T-pose (or between T and A) to A-pose in a derived copy, with deformation limits calibrated on five real characters.
- **Assembly** of skinned parts from several assets on one skeleton, with rigid props attached to the bone an anchor file names, **validation** of the result, and **export** to FBX that Unreal Engine 5.9 imports with skinning that matches Blender for posed bones.
- **Segmentation of a single mesh**: multi-view renders with a pixel-to-face map, fusion of masks from several views, graph-cut refinement of the labels, cutting faces along the boundary, separation into parts with every attribute checked, a confidence score, and the hand-over of those parts to `plan` and `assemble`. Masks can come from files, from SAM 2, or from Grounding DINO plus SAM 2.
- **Customization parameters** mapped from existing shape keys, carried into the export manifest, and previewed with presets in Blender.
- **Material refinement**: inventory, five PBR profiles, baking and a validation command.

## Current limitations and maturity

The full list, with measurements, is [Known Issues](docs/KNOWN_ISSUES.md). The project deliberately distinguishes implemented code from a verified production workflow. In particular:

- **No real character passes without a person.** Two have gone from file to export, both prepared by hand first and on the project owner's approvals ([results](docs/REAL_CHARACTER_RESULTS.md#a-game-rig-with-helper-bones-and-a-character-without-a-rig)). No converted garment has been approved for use. Sample files are not in the repository.
- **Limits are uncalibrated.** Validation limits, segmentation parameters and the segmentation confidence score were set on generated meshes. Only the pose deformation limits were calibrated on real data.
- **Segmentation always needs review on a real character.** On the one tried, labels given per shell cover everything, but the source's non-manifold edges alone send it to review; masks from models reach a clothing IoU of 0.78 at best against those labels. A person can record an approval of it (`approve`); nothing approves it automatically.
- **The gate is strict on purpose.** Parts on different skeletons are not combined, except a garment that was [converted](docs/CONVERSION.md) to the target skeleton and approved by a person. The same rig saved again by Blender as FBX, GLB or `.blend`, or with its armature scale applied, is recognised (fingerprint v2); rigs written by other tools are unchecked.
- **Assembly does no fitting.** Parts are placed where they were authored. `convert` scales a garment beforehand and, on request, fits the length and direction of the limbs, but not its width. A garment made for another body shape can still cut into the body, and validation will say so.
- **Only rigged humanoids in T-pose or A-pose.** Other poses and unrigged meshes are rejected.
- **Unreal** imports and skins the export; runtime part swapping, animation set-up and Mutable are not built.
- **ComfyUI repainting** has run once against a real local ComfyUI with SDXL base on a real character: it ran end to end and kept everything outside the mask, and it damaged small details (an emblem, a coin). A repaint therefore always needs review.

## Roadmap and next milestones

A summary as of 2026-12-29, in the order planned. The checklist, with what is done, partly done and open, is the [Roadmap](docs/ROADMAP.md).

### 1. Make what exists hold on real characters

- **Validation limits** ([issue #8](https://github.com/devforgood/ModularCharacter/issues/8)). Two prepared characters have gone from file to export on the project owner's approvals ([results](docs/REAL_CHARACTER_RESULTS.md#a-game-rig-with-helper-bones-and-a-character-without-a-rig)). Next: a person's judgement of what validation holds for review, and limits for customization. Limits are not loosened to make a test pass.
- **Single-mesh segmentation** ([issue #13](https://github.com/devforgood/ModularCharacter/issues/13), [Segmentation](docs/SEGMENTATION.md)). All steps exist and were measured on real characters against their authors' own objects. Every real run still goes to a person, because nothing a run knows of itself predicts its error. Next: reference labels for a mesh with clothes and body in one surface, a try of mask propagation ([issue #33](https://github.com/devforgood/ModularCharacter/issues/33)), and measuring the rule file and the extra views ([#29](https://github.com/devforgood/ModularCharacter/issues/29), [#31](https://github.com/devforgood/ModularCharacter/issues/31)).
- **Texture contamination** ([issue #35](https://github.com/devforgood/ModularCharacter/issues/35), [Texture Contamination](docs/TEXTURE_CONTAMINATION.md)). Suspects are found and small ones repaired in a copy. Next: fewer false suspicions, and a person's judgement on real cases.

### 2. The pipeline as a whole

- **Review in ComfyUI** ([issue #37](https://github.com/devforgood/ModularCharacter/issues/37), [ComfyUI Extension](docs/COMFYUI_EXTENSION.md)). The review panel, the gate and the pipeline nodes ran in a real ComfyUI. Next: the nodes for single steps, which have automated tests only, and a person using the panel.
- **Unreal Engine 5.9** ([Unreal Verification](docs/UNREAL_VERIFICATION.md)). Exports import and skin as in Blender. Next: which bones a real AnimSequence drives ([issue #36](https://github.com/devforgood/ModularCharacter/issues/36)).
- **Incomplete bodies** ([issue #38](https://github.com/devforgood/ModularCharacter/issues/38), [Body Reconstruction](docs/BODY_RECONSTRUCTION.md)). Contracts, checks and approvals exist, and `body-fit` moves existing surface towards a template that `body-template` makes. Next: a try on a real character, then completing the missing surface, which nothing does yet.

### 3. Parts of different characters

- **Garments on another skeleton** ([issue #34](https://github.com/devforgood/ModularCharacter/issues/34), [Converting a Garment](docs/CONVERSION.md)). `convert` scales a garment, takes its weights from the other character's body, and fits the length and direction of the limbs on request (`--fit-limbs`). A person has to approve each result. On the real characters tried, the converted mesh tears in more bends than the original. A crossing between parts of different assets can be approved once and kept for later assemblies. Next: better weights for what lies far from the body.
- **Fitting to other body shapes.** Nothing fits a garment's width yet.
- **Unrigged characters**: landmark estimation, posing and rigging. Not started.
- **Unreal at runtime**: part swapping with Leader Pose, and an evaluation of Mutable as an optional backend ([proposal](docs/UNREAL_MUTABLE.md)). Not started.

### On hold until the above calls for it

- **Face texture repair** ([issues #14 to #18](https://github.com/devforgood/ModularCharacter/issues/14), [Face Repair](docs/FACE_REPAIR.md)). It runs from diagnosis to a person's acceptance; a measure that tells a good painting from a bad one is missing.
- **Material refinement** ([issue #11](https://github.com/devforgood/ModularCharacter/issues/11), [Material Refinement](docs/MATERIAL_REFINEMENT.md)). Details have to be kept out of the mask, and no limit judges a repaint.
- **Numeric customization** ([Numeric Customization](docs/CUSTOMIZATION.md)). Height and build, new morph targets, and baking a customized character are missing.

## Product decisions and supported scope

- **Skeleton policy: hybrid, preserve first.** Each source skeleton and its weights are kept. Conversion to a project skeleton happens only through explicit, validated mapping.
- **First automated assembly: same skeleton only.** Parts need matching structural and bind-pose fingerprints. Unrelated rigs are not silently retargeted.
- **A pose profile is required for assembly** ([issue #4](https://github.com/devforgood/ModularCharacter/issues/4)). `--allow-unknown-pose` exists for diagnosis only; a plan made with it is not a production result.
- **Automation is the goal, not the claim.** Confidence, provenance and review artifacts stay visible.
- **Runtime target: Unreal Engine 5.9.** Blender and Python prepare assets; Unreal owns import, animation and runtime part swapping.

Parts fall into six categories: `head`, `hair`, `body`, `clothing`, `accessory`, `unknown`, with a `subcategory` for refinements such as armor or footwear ([part schema](schemas/part.schema.json)).

## Repository layout

| Path | Holds |
| --- | --- |
| `src/modularcharacter/core/` | The logic, standard library only: no Blender, no numpy |
| `src/modularcharacter/adapters/` | Running Blender, local vision models and ComfyUI |
| `scripts/` | Code that runs inside Blender (`blender_*.py`) or inside the model environment (`sam2_masks.py`) |
| `schemas/` | JSON Schema contracts for every report and record |
| `config/` | Example pipeline settings, material profiles, ComfyUI workflows |
| `tools/`, `unreal/` | Unreal Engine import verification and its project |
| `integrations/comfyui/` | A ComfyUI custom node package with a review panel over `reviews`, `decide`, `resume` and `stop` and nodes over `inspect`, `run`, `resume` and `reviews`, tried in ComfyUI 0.49.0, and over the single steps from `extract` to `export`, not yet tried in one; not part of the Python package ([ComfyUI Extension](docs/COMFYUI_EXTENSION.md); for users, in Korean: [사용 안내](docs/COMFYUI_EXTENSION_GUIDE.ko.md)) |
| `tests/` | Unit tests, and Blender tests that build their own assets |
| `docs/` | One page per stage; start with [Architecture](docs/ARCHITECTURE.md) and [Pipeline](docs/PIPELINE.md) |

## Development and testing

```powershell
python -m pip install -e ".[dev]"
python -m compileall -q scripts
ruff check .
pytest
```

Tests that need Blender are skipped when it is not found; tests that need a local model are skipped unless its environment variables are set. CI runs both the plain suite and the Blender suite on Blender 4.5.18. See the [Development Guide](docs/DEVELOPMENT.md).

## License

Copyright 2026 The ModularCharacter authors. Licensed under the [Apache License 2.0](LICENSE). Third-party assets, models, weights and datasets keep their own licenses and are not part of this repository.
