# Development Guide

## Prerequisites

- Python 3.10 or newer for the package, tests, and lint. CI runs Python 3.11.
- Blender for running `scripts/blender_inspect.py` and the Blender tests. Blender 4.5.18 LTS is the version CI uses. The other tests run without it.

## Setup

From the repository root in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

`pyproject.toml` is the single source of truth for dependencies. numpy is a development dependency: tests use it for code that runs in Blender's own Python, and nothing outside Blender may import it (`tests/test_package.py`). `requirements.txt` only contains `-e .[dev]`.

## Checks

Run the same checks as CI before pushing:

```powershell
python -m compileall -q scripts
ruff check .
pytest
```

CI (`.github/workflows/python-ci.yml`) runs these steps in the `quality` job on every push and pull request to `main`.

When to run which tests while working (affected tests per step, the full Blender suite once before a push) is set out in the [test rules](TESTING.md), written in Korean.

`tests/test_comfyui_review_extension.py` tests the ComfyUI review extension (`integrations/comfyui/modularcharacter_review/`) without ComfyUI and without Blender: its Python against run folders built by hand, and, where Node.js is installed (the two tests are skipped otherwise), its panel script against a stand-in page (`tests/js/`). `tests/test_comfyui_character_nodes.py` does the same for the nodes that give `inspect`, `run` and `resume`, `tests/test_comfyui_step_nodes.py` for the nodes that give the single steps (with a stand-in for the steps that start Blender), `tests/test_step_reviews.py` covers what Core says of a plan or a workspace that no run made and what the single steps print with `--json`, `tests/test_comfyui_setup_check.py` tests the extension's setup check, its route and `check.py` with stand-in programs in place of `python` and `blender` (Blender is never started), and `tests/test_blender_comfyui_nodes.py` takes the nodes through real runs and real single steps with Blender. None of it runs a real ComfyUI; see [ComfyUI Extension](COMFYUI_EXTENSION.md#tests-and-what-kind-they-are).

## Blender tests

The Blender tests generate a small rigged asset inside Blender (`tests/blender/make_fixture.py`) and export it as FBX, GLB, OBJ and `.blend`. The asset has a skinned cube with a shape key, a rotated textured plane, a two-material cube, a two-bone armature and an action, so each reported field has something to find.

- `tests/test_blender_inspector.py` runs the inspector on each format and checks the reports.
- `tests/test_blender_extraction.py` also covers failures (Blender crash, missing part file, lost geometry, duplicate ID, source changed during the run) by intercepting the Blender call, and unusual source file names.
- `tests/test_conversion.py` covers the records and decisions of `convert` without Blender; `tests/test_blender_convert.py` runs it from two generated characters to an export, with `.blend` and GLB parts.
- `tests/test_compatibility.py` covers every class and reason code of the compatibility gate without Blender; `tests/test_blender_plan.py` runs `modularcharacter plan` on parts extracted from the rig variants.
- `tests/test_body_fit.py` covers the inputs, the solve and the measures of `body-fit` on a generated tube without Blender; `tests/test_blender_body_fit.py` runs the command from files to a candidate mesh.
- `tests/test_body_template.py` covers `body-template` on a made-up base mesh without Blender. With `MAKEHUMAN_BASE_DIR` set to the folder of the [downloaded files](BODY_TEMPLATE.md#download) it also takes the real one; otherwise that test is skipped.
- `tests/test_anchors.py` covers anchor files, where an anchor puts a part and what the gate and the verdict say of it; `tests/test_blender_anchors.py` takes generated rigid props (`tests/blender/make_anchor_fixture.py`) through assembly, validation and FBX export and measures the files with a script that uses none of the tool's code.
- `tests/test_blender_assembly.py` assembles parts of two assets, inspects the result as if it were a source asset, and covers refused, tampered and failed runs.
- `tests/test_pose.py` covers pose classification and pose profiles on synthetic skeletons; `tests/test_blender_pose.py` classifies generated humanoid rigs and runs the default-policy path from extraction to assembly.
- `tests/test_blender_pose_convert.py` converts a T-pose rig and checks the derived asset, its workspace, the baked mesh, the review gate and the fallback when Blender fails.
- `tests/test_validation.py` covers the verdict for every check on made-up measurements; `tests/test_blender_validate.py` validates assembled fixtures, including parts that intersect and a mesh weighted to nineteen bones (which catches an exporter dropping influences).
- `tests/test_customization.py` covers the parameter catalog and the mapping rules; `tests/test_blender_parameters.py` runs `parameters` on extracted parts, generates bone-driven parameters and follows them into an export; `tests/test_blender_customize.py` applies presets to an exported character and inspects the preview.
- `tests/test_skeleton_verification.py` covers how a skeleton read back from a file is compared with the target; `tests/test_blender_round_trip.py` runs a centimetre-scaled rig, whose values do not sit on the fingerprint's rounding grid, through extract, assemble, validate and export.
- `tests/test_deformation_summary.py` covers the edge-change distribution recorded by conversion and validation; `tests/test_fbx_version.py` how FBX files the standard importer cannot read are recognized and read; `tests/test_blender_render_views.py` runs `tools/render_views.py` and is skipped where Blender cannot draw. The review files written when a deformation limit is exceeded are covered in `tests/test_blender_validate.py` and `tests/test_blender_pose_convert.py`, the one of open edges in `tests/test_blender_mesh_preservation.py`; `tests/test_review_page.py` covers the page a run writes and `tests/test_blender_run.py` that a run writes it with its pictures.
- `tests/test_blender_sample.py` builds the published [sample character](SAMPLE.md) and requires that it comes out as published; `tests/test_sample.py` covers the comparison without Blender.
- `tests/test_blender_unreal_sample.py` builds the sample for the Unreal check (`tools/build_unreal_sample.py`) and checks the numbers it promises.
- `tests/test_blender_motion_check.py` tests what `tools/verify_unreal.py --motion` expects of a character that moves.
- `tests/test_blender_unreal_check.py` tests the Blender side and the verdicts of `tools/verify_unreal.py`. The Unreal side needs an engine and is run by hand, as is `tools/try_cape.py`. `tests/test_unreal_materials.py` covers what an Unreal material is planned from and what is left to a person; `tests/test_blender_materials_described.py` which links between a texture and the shader the export describes.
- `tests/test_export_naming.py` covers export names; `tests/test_blender_export.py` exports a validated assembly, inspects a part FBX, and covers the refusal of unvalidated plans and failed runs.
- `tests/test_blender_shape_keys.py` compares shape-key shapes (moved positions and offsets, measured by `tests/blender/measure_shape_keys.py`) between a source asset and its parts, its converted copy, the assembled file and every exported file.
- `tests/test_blender_mesh_preservation.py` measures the mesh and the skeleton (`tests/blender/measure_mesh.py`: triangles, positions, area, bounds, open and non-manifold edges, weight per bone, joints) in the source, the converted copy, the parts, the assembled file and the exported FBX, and requires them to agree. It covers a triangle folded onto a quad, which GLB parts lose and `.blend` parts keep, pose conversion, and `tests/fixtures/rigged61.fbx`, an FBX 6.1 file written by hand that the standard importer refuses.
- `tests/test_blender_skeleton.py` profiles the skeletons of rig variants (same rig, moved bone, renamed bone, helper bone) and checks which fingerprints change.
- `tests/test_blender_extraction.py` runs `modularcharacter extract` on each format, checks the records against the schemas, and imports the extracted part files again to confirm they contain what the records say.

Real characters are third-party files and are not in the repository, so CI does not run them. To run the preservation checks over a folder of your own FBX files, set `MODULARCHARACTER_SAMPLES` to the folder before `pytest -m blender`; each file is extracted, assembled and exported (with `--allow-unknown-pose` and `--allow-unvalidated`, since only the data is under test) and measured at every stage.

These tests are skipped when Blender is not found. To run them, put `blender` on `PATH` or point `BLENDER_BIN` at the executable:

```powershell
$env:BLENDER_BIN = "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
pytest -m blender
```

Set `REQUIRE_BLENDER=1` to fail instead of skip when Blender is missing. The `blender` CI job does this with a pinned, checksum-verified Blender download.

Always run them after changing anything under `scripts/` or `src/modularcharacter/adapters/blender/`. Pass `--python-exit-code 1` whenever you invoke a Blender script from automation; otherwise Blender exits with code 0 even when the script raised.

Every command of the pipeline starts Blender with `--factory-startup --offline-mode --disable-autoexec` (`adapters/blender/runner.py`), before the file it opens: the preferences and add-ons of the person running it are not loaded, Blender does not use the network, and a script stored in a `.blend` does not run. A driver that needs Python to evaluate therefore does not evaluate. Start Blender the same way when you run a script by hand and want the result the pipeline would get.

Everything Blender prints in a stage, and what the processes of SAM 2 and of the face landmarker print, is kept, whether the stage succeeded or not, in `logs/<stage>.log` of the folder the stage works in: an asset's workspace for `inspect`, `extract`, `pose_convert` and `bone_parameters`, the assembly's folder for `assemble`, `validate`, `export` and `customize`, `segmentation/`, `face/`, `materials/` and the texture contamination folder (and `repair/`, `applied/` and the like in them) for `segment`, `face`, `material` and the contamination commands, and a run's own folder for the pictures `run` draws. A workspace's manifest lists these files with their hashes like every other file; an assembly plan names them under `logs`. A new run of a stage replaces its log, and a new assembly removes the logs of the one before. The folders of this machine that Blender names (the workspace, the source's folder, the output root, the repository, Blender's own folder, the home folder) are replaced by labels such as `<workspace>`, unless `inspection.include_absolute_paths` is on; a path printed in another spelling stays as it is. A command that starts the same program again numbers the logs (`views.log`, `views-2.log`). Most reports list the logs under `files` with their hashes; the logs of `customize` and `material validate`, and those `face run` adds after `diagnose` when it stops before its own report, are only on disk. A run's report names the logs of every stage (`stages[].logs`). What a program printed that was ended for taking too long is kept too. ComfyUI is a server that is not started here, so what it prints is not kept.

Start programs through `run_program` (`adapters/process.py`). It keeps the log, ends the program on a timeout or Ctrl-C, and has the system end it when this process is killed.

## Two Python runtimes

The repository has code for two different interpreters:

| Location | Runs in | May import |
|---|---|---|
| `src/modularcharacter/` | Your virtual environment | Declared dependencies only; never `bpy` |
| `src/modularcharacter/core/`, `adapters/blender/scene.py` | Both: also imported by the Blender scripts | The standard library only (`scene.py` also `bpy`) |
| `scripts/blender_*.py` | Blender's bundled Python | `bpy`, `mathutils`, and the standard library only |

Blender's Python does not see the virtual environment, so Blender scripts cannot rely on `pydantic`, `PyYAML`, or the installed `modularcharacter` package. The scripts add `src/` to `sys.path` and import `modularcharacter.core` and `modularcharacter.adapters.blender.scene` from there, which is why those must stay standard-library only. Configuration (`modularcharacter.config`) uses `pydantic` and `PyYAML`, so it is loaded outside Blender and its values are passed to the scripts as command-line arguments.

Keep logic that does not need `bpy` in `src/` so it can be unit-tested without Blender. The Blender script should only read data out of `bpy` and hand plain lists and dictionaries to it.

## Local data

Source assets, reports, and model weights stay out of git:

- `data/input/`, `data/processed/`, `data/output/` and `models/` are ignored. Create them locally as needed.
- 3D and image file types (`*.fbx`, `*.glb`, `*.png`, ...) are ignored everywhere in the repository, except FBX files in `tests/fixtures/`, which are small files written by hand for tests.
- Any other path under `data/` is **not** ignored. Write inspection reports under `data/output/`.

Do not commit an asset, texture, or model weight unless its license clearly allows redistribution; see [AI model policy](AI_MODELS.md).

## Documentation

When behavior changes, update in the same change:

- [Asset Inspector Quickstart](ASSET_INSPECTOR.md) if the command line or report contents changed.
- [Extraction](EXTRACTION.md) and `config/pipeline.example.yaml` if the pipeline command, the workspace layout, part records or settings changed.
- `schemas/inspection-report.schema.json` and `REPORT_SCHEMA_VERSION` in the script if the report layout changed.
- Any schema change follows the conventions and version rule in [Architecture §7](ARCHITECTURE.md#7-metadata-and-provenance); `tests/test_schemas.py` checks that all contracts agree on them.
- [Roadmap](ROADMAP.md) checkboxes, using `[~]` with a note for partial work.
- [Known Issues](KNOWN_ISSUES.md): remove fixed entries, add newly found ones.
