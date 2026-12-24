# ModularCharacter review panel for ComfyUI

A sidebar panel that lists the runs of the ModularCharacter pipeline, shows what each asks of a person with its pictures, records approvals, rejections and requests for changes through the pipeline's own commands, and gives a run again after the last approval. One node, **ModularCharacter Review Gate**, fails a workflow unless every review request of a run is approved.

It approves nothing by itself, and it does not contain the pipeline: it calls `python -m modularcharacter reviews | decide | resume` in the Python environment you name.

**Not yet run inside a real ComfyUI.** The Python side is tested without ComfyUI; the panel's script has not been loaded by a ComfyUI frontend.

Install, settings, routes, who may call them, and the checklist for a first try in ComfyUI: [`docs/COMFYUI_EXTENSION.md`](../../../docs/COMFYUI_EXTENSION.md) in the repository.

Short form:

1. Copy or link this folder into `ComfyUI/custom_nodes/`.
2. Copy `settings.example.json` to `settings.json` in this folder and set `output_roots` and `python`.
3. Restart ComfyUI and open it as `http://127.0.0.1:8188` or `http://localhost:8188`.
