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

A successful review-extension runtime test does not mean the complete product scope in issue [#37](https://github.com/devforgood/ModularCharacter/issues/37) is complete. Texture and rigging nodes, distribution/registry packaging and Windows end-to-end verification remain separate deliverables.

## Not in any record: the step nodes

The nine nodes for the pipeline's single steps (Step Review Gate, Extract Parts, Segment, Plan, Assemble, Validate, Export, Detect Contamination, Face Diagnosis; [section 9](COMFYUI_EXTENSION.md#9-the-single-steps-as-nodes-not-yet-run-in-comfyui)) and the panel's list of workspaces and plans ("단계별 작업") were written after the record below. **Every gate above is `not_run` for them.** They have automated tests without ComfyUI, and two with Blender; none of that is a real-runtime pass. Checklist items 30 to 42 are what to go through, and discovery (1) and the templates (20, 41) again, since the package now registers seventeen nodes. The record of 2026-12-27 is of the eight nodes there were then.

## Record 2026-12-27

**Environment.** Windows 11, GTX 1060 6 GB (not used: ComfyUI ran with `--cpu`). ComfyUI 0.49.0 (commit `2fc2157`), frontend 1.62.3, started from its source checkout with its own Python 3.11.9, with `--base-directory` on an empty folder and only this extension enabled (`--disable-all-custom-nodes --whitelist-custom-nodes`), without network (`--offline`). Pipeline 0.1.0 at `791564a` in a separate Python 3.11.9 environment, Blender 5.3.0. The extension was that of `791564a`; what was changed because of this try was tried again afterwards.

**Who looked.** A script drove a headless Chromium: it opened the page, pressed the buttons of the panel and queued the workflows; some screenshots were looked at. The approvals it recorded are of generated test characters in a scratch folder. No person has used the panel yet.

| Gate | Result | Seen |
|---|---|---|
| Discovery | pass | Eight nodes and eight routes, no import error, the tab with its icon |
| Settings | pass | Opens by itself without `settings.json`, once; a file made meanwhile is read without a restart; all versions and the listen address right. `check.py` about one second, nothing left behind |
| Load/inspect | pass | A file outside the input roots, with `..`, missing, or of another type is refused; the report is reused the second time |
| Run/review | pass | A T-pose character with a band stopped at the pose, then at validation; pictures shown and opened; the gate failed the workflow both when unanswered and when rejected |
| Decision | pass | Changes, a rejection and an approval of one request, one after the other; nothing sent without a name, a comment for a "no" or a picture for a tear; a file changed meanwhile was refused as stale |
| Resume | pass | By the workflow and by the panel's button, to a finished export |
| Stop | pass | Ended before the next stage as cancelled, without marker or request left; queued again it went on. ComfyUI's own interruption ended Blender and the run at once, shown as interrupted |
| Restart | pass | Runs, states and a waiting review found again |
| Security | partly | Refused with the rule named: a foreign host name, a foreign origin, a missing header; five log lines for seven refusals. **Not tried:** a request from another computer |
| Packaging | partly | As a junction and as a copy under another folder name. **Not tried:** a clean ComfyUI checkout, the portable or desktop build |

Checklist numbers gone through: A1 to A5, A7 and A9; A6 for `127.0.0.1`; A8 for the host rule by request; A10 for the warnings; 1 to 10, 12, 13, 15 to 24, 26 to 28. Not gone through: 11 and the parts of A6, A8 and A10 that need `--listen` and another computer; 14 without a Blender configured; 25; 29 as a whole (`stale` was not shown).

**Found and fixed**

- Long paths ran out of the narrow panel to the right and could not be read. They wrap now.
- The sentence a node returns was nowhere on the page. A run that stopped for review only showed "Job completed". The panel's script now shows the sentence on the node.
- A run that was cancelled, or was stopped for review, stayed so in an open panel after a workflow had taken it to its end. The panel now asks again when a node of this package begins or ends.
- "It stops after this stage" stayed after the run had ended. It goes with the run now.
- The checklist expected a second tab to fail (18). ComfyUI queues it, and it is answered from the cache.

**Seen and left**

- Opened by a machine name over plain `http`, ComfyUI's own page did not start in this browser (`window.app` was never made); the panel could not be looked at there. The cause was not looked for.
- A template is served only when its file was there when ComfyUI started.

**The pipeline's own calls to ComfyUI**, the same day, on the GPU: the two tests marked `comfyui` (texture refinement and face repair, with `sd_xl_base_1.0.safetensors`) ran against this ComfyUI and passed. They say that server, workflow and model run together and that nothing outside the mask changes, not how the painting looks.
