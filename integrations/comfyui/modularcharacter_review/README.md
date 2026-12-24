# ModularCharacter for ComfyUI: review panel and character preparation nodes

A sidebar panel that lists the runs of the ModularCharacter pipeline, shows what each asks of a person with its pictures, records approvals, rejections and requests for changes through the pipeline's own commands, and gives a run again after the last approval.

Six nodes, category `ModularCharacter`:

| Node | Does |
|---|---|
| Load Character | Makes a reference to an asset file (FBX, OBJ, GLB, glTF, .blend) under an input folder of the settings. Changes nothing |
| Asset Info | Shows what the pipeline's `inspect` says of it |
| Prepare Character (run) | Gives the pipeline's `run` and waits. A run that needs review is returned as such, not as an error |
| Review Gate | Fails the workflow unless every review request of the run is approved |
| Continue Run | Gives an approved run again (`resume`) and waits |
| Export Info | Shows where a completed run's export is and what its manifest says |

Between the nodes go references to files the pipeline owns, never meshes. No node approves anything: a person does that in the panel. The nodes read only under `input_roots` and let the pipeline write only under `output_roots`.

It does not contain the pipeline: it calls `python -m modularcharacter inspect | run | resume | reviews | decide` in the Python environment you name, and uses nothing of ComfyUI's own Python packages.

**Not yet run inside a real ComfyUI.** The Python side is tested without ComfyUI; neither the panel's script nor the nodes have been loaded by a ComfyUI.

The references, the nodes, install, settings, routes, who may call them, and the checklist for a first try in ComfyUI: [`docs/COMFYUI_EXTENSION.md`](../../../docs/COMFYUI_EXTENSION.md) in the repository.

Short form:

1. Copy or link this folder into `ComfyUI/custom_nodes/`.
2. Copy `settings.example.json` to `settings.json` in this folder and set `output_roots`, `input_roots`, `python` and, for the nodes, `blender`.
3. Restart ComfyUI and open it as `http://127.0.0.1:8188` or `http://localhost:8188`.

The workflow: Load Character → Asset Info → Prepare Character (run) → Review Gate → Continue Run → Export Info. It stops at the gate until a person has reviewed in the panel; queue it again afterwards.
