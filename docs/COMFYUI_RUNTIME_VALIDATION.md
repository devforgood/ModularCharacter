# ComfyUI extension: real-runtime validation record

The extension's Python and panel logic have automated tests with stand-ins. Those tests do not establish that ComfyUI loads the package, registers the nodes, serves the review routes or renders the panel correctly. The authoritative manual procedure remains the **To try in a real ComfyUI** checklist in [COMFYUI_EXTENSION.md](COMFYUI_EXTENSION.md).

## Required environment record

For each manual run, record:

- ComfyUI commit/version and launch method (portable, venv, or desktop).
- Python version used by ComfyUI and the separately configured ModularCharacter Core Python.
- Extension commit SHA and settings file path (do not include credentials or private paths in public logs).
- Operating system, Blender version/path and output-root configuration.
- Result of the extension setup check and the exact test asset SHA-256.

## Required evidence

| Gate | Evidence to capture | Pass condition |
|---|---|---|
| Discovery | ComfyUI startup log and node search | Extension loads without import errors; expected nodes appear once |
| Settings | Open settings view and run setup check | Core Python, workspace/output roots and Blender configuration are reported accurately |
| Load/inspect | Load a licensed FBX/GLB and inspect its report | Asset reference is stable; original file remains unchanged |
| Run/review | Start a workflow that stops for a real review requirement | Panel shows the correct run, stage, report and review images; downstream work does not proceed |
| Decision | Approve, reject and request changes in separate runs | Decisions are bound to the correct asset/version and appear in Core's audit record |
| Resume | Resume an approved run and a changed/stale run | Approved unchanged work is reused; stale approval is not applied to changed inputs |
| Stop | Stop a running job at a stage boundary | Run ends as cancelled; no later stage starts |
| Restart | Restart ComfyUI while a run is review-required | The run and review request can be rediscovered from Core's persisted state |
| Security | Try an untrusted peer, path traversal and an image outside the run review folder | Requests are refused; no arbitrary path is read or written |
| Packaging | Install from a clean ComfyUI checkout using documented steps | No manual source-tree edits or undeclared dependencies are needed |

## Result record template

For every gate, record `pass`, `fail` or `not_run`, the exact ComfyUI and extension commit, the asset hash, a short observation and a sanitized log/screenshot reference. A mock test result must never be entered as a real-runtime pass.

## Scope boundary

A successful review-extension runtime test does not mean the complete product scope in issue [#37](https://github.com/devforgood/ModularCharacter/issues/37) is complete. Dedicated analysis, segmentation, texture and rigging nodes, workflow templates, distribution/registry packaging and Windows end-to-end verification remain separate deliverables.
