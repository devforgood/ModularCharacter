# ModularCharacter for ComfyUI: review panel and character preparation nodes

**한국어 사용 안내(설치, 설정, 점검, 검토, 업데이트, 제거, 문제 해결): [`docs/COMFYUI_EXTENSION_GUIDE.ko.md`](../../../docs/COMFYUI_EXTENSION_GUIDE.ko.md)**

A sidebar panel that lists the runs of the ModularCharacter pipeline, shows how far each is stage by stage and what it asks of a person with its pictures, records approvals, rejections and requests for changes through the pipeline's own commands, gives a run again after the last approval, and can ask a run that is going to stop before its next stage.

Seventeen nodes, category `ModularCharacter`. Eight for a whole run:

| Node | Does |
|---|---|
| Load Character | Makes a reference to an asset file (FBX, OBJ, GLB, glTF, .blend) under an input folder of the settings. Changes nothing |
| Asset Info | Shows what the pipeline's `inspect` says of it |
| Prepare Character (run) | Gives the pipeline's `run` and waits. A run that needs review is returned as such, not as an error |
| Review Gate | Fails the workflow unless every review request of the run is approved |
| Continue Run | Gives an approved run again (`resume`) and waits |
| Export Info | Shows where a completed run's export is and what its manifest says |
| View Report | Shows a run's stages, findings and next steps as text. Reads only |
| Validation Result | Shows what validation said check by check, the approval that covers each, and the names of the review pictures. Reads only |

And nine for the pipeline a step at a time. **These nine have not been run in a real ComfyUI**; they have automated tests only (without ComfyUI; two of them with Blender):

| Node | Does |
|---|---|
| Step Review Gate | Stops the workflow while a workspace or a plan from the nodes below has something that waits for a person; passes it on otherwise. Approves nothing |
| Extract Parts | Gives `extract`: classifies the pose, writes the parts. Returns a workspace reference; a pose that needs review is returned as such, not as an error |
| Segment | Gives `segment --separate` with a label file (per face, per shell, or words for local SAM 2 and Grounding DINO): a part per label in the workspace |
| Plan | Gives `plan` (the compatibility gate) over one to four workspaces. A Pose Profile is always required; there is no input that turns that off |
| Assemble | Gives `assemble` for a planned plan |
| Validate | Gives `validate`, and has the pictures drawn that a person approves by. Checks that need review are returned as such, not as an error |
| Export | Gives `export` with the pipeline's own gate: only a validated plan, or one whose reviewed checks a person approved. There is no input that exports anything else |
| Detect Contamination | Gives `texture-contamination inspect`: where skin colour is painted on clothes and cloth colour on skin. Measures only; repairs nothing |
| Face Diagnosis | Gives `face diagnose` (needs a local MediaPipe Face Landmarker). Measures only; repairs nothing |

The Review Gate takes runs only, as before; a workspace or a plan goes through the Step Review Gate. The panel lists both under "단계별 작업" of their output folder, where a person decides their requests. What was done before and still stands is not done again when a workflow is queued again (extraction, a plan that was assembled, an assembly), because doing it again would end the approvals of those files. The thresholds behind segmentation, validation, contamination and the face diagnosis are not calibrated.

Between the nodes go references to files the pipeline owns, never meshes. No node approves anything: a person does that in the panel. The nodes read only under `input_roots` and let the pipeline write only under `output_roots`.

It does not contain the pipeline: it calls `python -m modularcharacter inspect | run | resume | reviews | decide | stop | versions` and, for the step nodes, `extract | segment | plan | assemble | validate | export | texture-contamination inspect | face diagnose` in the Python environment you name, and uses nothing of ComfyUI's own Python packages.

The panel and the eight nodes for a whole run were tried on 2026-12-27 in ComfyUI 0.49.0 (frontend 1.62.3) on Windows; the nine step nodes and the panel's list of workspaces and plans were written after that and were not. The automated tests need no ComfyUI. The record is in `docs/COMFYUI_RUNTIME_VALIDATION.md` of the repository. The template `character_preparation` holds the six nodes connected.

It has no Python dependencies and installs nothing: no `requirements.txt`, no `install.py`. It does not upgrade or replace anything in ComfyUI's Python environment (PyTorch, CUDA). It is not offered through ComfyUI-Manager or the registry.

The references, the nodes, install, settings, routes, who may call them, and the checklist for a first try in ComfyUI: [`docs/COMFYUI_EXTENSION.md`](../../../docs/COMFYUI_EXTENSION.md) in the repository.

Short form:

1. Copy or link this folder into `ComfyUI/custom_nodes/`.
2. Copy `settings.example.json` to `settings.json` in this folder and set `output_roots`, `input_roots`, `python` and, for the nodes, `blender`.
3. Check the settings before ComfyUI is started: `python check.py` in this folder (any Python 3.10 or newer). It says in Korean what is missing and what to do, and exits `0` when nothing is.
4. Restart ComfyUI and open it as `http://127.0.0.1:8188` or `http://localhost:8188`. The panel's "설정 점검" shows the same check, the settings in effect and the versions. Settings are read on every request: after editing `settings.json` no restart is needed.

The workflow: Load Character → Asset Info → Prepare Character (run) → Review Gate → Continue Run → Export Info. It stops at the gate until a person has reviewed in the panel; queue it again afterwards. View Report and Validation Result can be connected to any `run` output.

The same step by step (untried in ComfyUI, and without a template): Load Character → Extract Parts → Step Review Gate → Plan → Assemble → Validate → Step Review Gate → Export. It stops at a gate while a pose or a check waits for a person; decide it under "단계별 작업" in the panel and queue the workflow again.

Two ways to stop a run, which are not the same: "다음 단계 전에 중지" in the panel asks the pipeline to end before its next stage (the stage that is going finishes, the run is recorded as `cancelled`); ComfyUI's own stop button ends the process a node started at once (the run is then `interrupted`).
