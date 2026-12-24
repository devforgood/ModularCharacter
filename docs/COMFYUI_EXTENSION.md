# ComfyUI Extension: audit and the approval interface in Core

Status: **the extension does not exist.** This page is the audit that comes before it ([issue #37](https://github.com/devforgood/ModularCharacter/issues/37), phase 0) and describes the one part that is built: the interface in Core that a review screen will call. There are no ComfyUI nodes, no panel, no server and no package to install yet. [What is not built](#what-is-not-built) lists it.

The plan of the issue in one sentence: the pipeline stays a standalone program that runs and is tested without ComfyUI; a ComfyUI extension is a second way to look at a run and to answer what it asks of a person; approvals are managed and stored by Core, and the extension is a thin layer over Core's interface.

## 1. The approval flow that exists

### What can wait for a person

| Subject | Where it stops | What is approved | Record |
|---|---|---|---|
| `pose` | `plan` rejects the asset's parts with `pose_not_validated` | A pose profile with status `needs_review` that rests in the target pose | `approvals.json` in the asset's workspace ([schema](../schemas/approvals.schema.json) 1.1) |
| `segmentation` | `plan` rejects the parts with `segmentation_needs_review` | A segmentation with status `needs_review`, parts made, nothing lost, none of the hard reasons | the same file |
| `validation`, check `seams`, `intersections` or `pose_deformation` | `validate` ends `needs_review`; `export` refuses | The check's `needs_review`, with the sentences validation wrote | `validation-approvals.json` beside the plan ([schema](../schemas/validation-approvals.schema.json) 1.0) |

Details: [Compatibility Gate, Approvals](COMPATIBILITY.md#approvals) and [Validation, Approving a check](VALIDATION.md#approving-a-check-that-needs-review). Code: `core/approval/records.py`, `core/approval/validation.py`, the `approve` command in `cli.py`.

Other stops for review are not approvals and have no record: shells that the local models left without a label (a person completes a label file and runs again with it), and a material refinement that needs review. They stop the run with `needs_review` and a sentence in `next_steps`.

### What binds an approval

- The SHA-256 of every file the decision was about: `pose-profile.json`; or the segmentation report with every part file and part record; or the assembled file and `seam-baseline.json`.
- For a validation check also the assembly ID and the findings, word for word.
- When one of these differs, the approval does not apply. Nothing deletes it; it just no longer counts.
- A failed result, a check that was not run, and any check other than the three cannot be approved. A tear (`pose_deformation`) is not approved without naming the pictures looked at.
- An approval says who (`reviewer`, free text, not verified), of what kind (`human`, `delegated`, `development`), when, with what note. One per subject and asset, or per check and assembly; replaced and withdrawn ones are kept in `superseded`.
- Nothing approves by itself.

### How a run stops and goes on

`run` ([Run](RUN.md)) executes the stages in one process, stops at the first that does not pass, and writes `runs/<run_id>/run-report.json` with `status` (`completed`, `needs_review`, `failed`), `stopped_at`, `next_steps`, pictures under `runs/<run_id>/review/`, and `review.html`. There is no process that waits: the run has ended. A person records an approval with `approve`, and gives the same `run` command again; the run ID is the same, finished work whose files are unchanged is kept, and the stages go on from the approved state.

## 2. The states the issue suggests, and what stands behind each

The issue suggests the states `queued`, `running`, `review_required`, `approved`, `rejected`, `changes_requested`, `failed`, `cancelled`, `completed`. Today's vocabulary is the run report's `status` and the stage and check results.

| Suggested state | Today | Behind it |
|---|---|---|
| `completed` | report `status: completed` | the report |
| `failed` | report `status: failed`; or a stop for review that contains something nobody can approve | the report; the plan |
| `review_required` | report `status: needs_review` and a request nobody answered (or a stop that is no request, such as shells to name) | the report, the plan, the workspaces |
| `approved` | every request of a stopped run has an approval that applies; running again would go on. The report still says `needs_review` until then | `approvals.json`, `validation-approvals.json` |
| `rejected` | a request whose last answer was a rejection | `review-decisions.json` (new, below) |
| `changes_requested` | a request whose last answer asked for changes | the same |
| `queued` | **nothing.** There is no queue: a run starts when the command is given | – |
| `running` | **nothing on disk.** A run writes its report only when it ends; while it runs, nothing says so, and a second identical run started meanwhile is not refused | – |
| `cancelled` | **nothing.** A run that is stopped from outside leaves no report of that; an earlier report of the same run ID stays | – |

`reviews` (below) prints one of `completed`, `failed`, `review_required`, `approved`, `rejected`, `changes_requested` for a run, worked out as the table says, and `stale` when the plan on disk is not the one the report describes. It never prints `queued`, `running` or `cancelled`, because nothing could make them true.

Two things a reader might assume and should not:

- `rejected` and `changes_requested` **change nothing in the pipeline.** A rejected result was already held back because it has no approval; the record says that somebody looked and why they said no. Nothing reads it to route work, start a repair, or fail a run.
- `approved` is a state of the requests, not of the run. The run has not gone on. Somebody gives the `run` command again.

## 3. The interface in Core (built)

Code: `core/review/requests.py` (the logic, standard library only, reads and writes no file), `review_cli.py` (reads the files and offers the two commands and the two functions `list_reviews` and `decide`), `core/jsonfile.py` (`read_json_guarded`, `replace_json`). Tests: `tests/test_review_requests.py`, without Blender and without ComfyUI.

### Review requests

A review request is one thing a person is asked to judge in a run: the pose or the segmentation of one asset at the gate, or one validation check of the assembly that did not pass.

```powershell
python -m modularcharacter reviews <run folder or run-report.json>
```

prints one JSON object (`reviews_version` 1.0):

| Field | Meaning |
|---|---|
| `run_id`, `report`, `run_status`, `stopped_at`, `next_steps` | From the run report |
| `state` | The state of the run, as in the table above, or `stale` |
| `stale` | Null, or why the report can no longer be used (the plan was changed or is gone). No requests are given then |
| `requests` | The review requests |

and for each request:

| Field | Meaning |
|---|---|
| `request_id` | `review-` and 16 hex digits, derived from the subject, the asset or assembly ID, the check, the findings and the path and SHA-256 of every file the decision is about. The same thing in the same state has the same ID on every call; when a file or a finding changes it is another request |
| `subject`, `check`, `stage` | `pose` / `segmentation` (stage `plan`) or `validation` with its check (stage `validate`) |
| `scope`, `scope_id` | `asset` with the asset ID, or `assembly` with the assembly ID |
| `state` | `review_required`, `approved`, `rejected`, `changes_requested`, or `failed` for something nobody can approve |
| `result` | What the pipeline says of it (`needs_review`, `failed`, `not_run`) |
| `approvable`, `refusal` | Whether a person can approve it at all, and the reason when not |
| `pictures_required` | True for `pose_deformation`: an approval must name pictures |
| `findings` | The sentences to judge: the profile's warnings, the segmentation's review reasons, or what validation wrote of the check |
| `files` | Path (from the asset's or the plan's folder) and SHA-256 of the files a decision would be about |
| `pictures` | The sheets `run` drew for it: `name`, absolute `path`, `sha256`, and `of`, the hash of the file each was drawn of when known. Empty where Blender could not render |
| `review_files` | Files to open in Blender: the pose conversion's review file, the parts of a segmentation, the review file `validate` wrote for the check |
| `approval` | The approval of it that applies now, or null |
| `history` | Every answer to this request, oldest first: approvals (with `standing` true, or false once replaced or withdrawn) and the decisions that are not approvals |
| `records` | The folder the records are in |

The requests are read from the files as they are when the command runs, not from what the report said then. The report only tells which plan and which run folder. Requests that were answered stay in the list with their state, so a screen can show what was decided. Exit code `0` when the run is `completed` or `approved`, `1` otherwise, `2` when there is no report to read.

### Recording a decision

```powershell
python -m modularcharacter decide <run> <request ID> --decision approve --reviewer "<name>" [--comment "<text>"] [--reviewed <picture> ...] [--kind human|delegated|development]
python -m modularcharacter decide <run> <request ID> --decision reject --reviewer "<name>" --comment "<why>"
python -m modularcharacter decide <run> <request ID> --decision request-changes --reviewer "<name>" --comment "<what is to change>"
```

- **`approve` writes the record `approve` writes**, through the same functions (`cli.approve`, `cli.approve_validation`, and under them `make_approval` and `make_validation_approval`): the same file, the same schema, the same refusals. The comment becomes the approval's `note`. There is no second kind of approval, and `plan`, `run` and `export` read approvals exactly as before.
- **`reject` and `request-changes` write a decision** to `review-decisions.json` in the same folder as the approvals ([schema](../schemas/review-decisions.schema.json) 1.0): decision ID, request ID, `rejected` or `changes_requested`, subject and check, reviewer, kind, the comment (required), when, the tool version, the findings and the files with their hashes as the request had them, the pictures named, and `withdrew`. Entries are only added.
- **A "no" after a "yes" takes the approval back.** When the request has an approval that applies, a rejection or request for changes withdraws it first (it moves to `superseded`, as with `approve --withdraw`) and names it in `withdrew`. Otherwise the earlier approval would still let the result pass.
- **A "yes" after a "no" is possible** while the files are unchanged. The approval is recorded and applies; the rejection stays in `review-decisions.json` and in the request's `history`.
- **A stale decision is refused.** The request ID names the files and findings as they were when it was listed. `decide` lists the run again and takes the request only if that ID is still there; the approval itself compares the ID once more against the files it hashes at that moment, before it writes. Exit code `1`, `"reason": "stale_request"`, nothing written.
- **What nobody can approve cannot be decided either**: exit code `1`, `"reason": "not_approvable"`.
- Output is one JSON object: `status` `recorded` with the record, where it was written and the run's state afterwards; or `refused` with `reason` (`stale_request`, `conflict`, `not_approvable`); or `error` with `bad_input`. Exit codes `0`, `1`, `2` in that order. A missing reviewer, a missing comment for a "no", missing pictures for a tear, or a picture drawn of another file are bad input.

### Why rejections have a document of their own

The alternative was a `decisions` list inside `approvals.json` and `validation-approvals.json`, with a minor version bump of both. A separate document was chosen because:

- No code that decides whether something may pass ever opens it. That a rejection can never count as an approval then does not depend on every reader of the approvals files filtering correctly. The schema allows only `rejected` and `changes_requested`.
- One schema serves both places (asset and assembly) where two would have had to change.
- The approvals documents and everything that reads them stay as they are.

The price is that the history of a request is in two files. `reviews` puts it together: an approval record carries its subject, check, files and accepted findings, from which the ID of the request it answered is derived, so nothing had to be added to the approval records to link them.

### Two interfaces writing at once

The records are JSON files, as before; state survives a restart because there is nothing but the files.

- **Whole or not at all.** Every record is written to a temporary file and moved into place in one step (`write_json`). A reader never finds half a record.
- **Not over another writer's change.** `approve`, `approve --withdraw` and `decide` read a document together with a hash of its bytes and write it back through `replace_json`, which takes a lock file (`.<name>.lock`, created so that only one process can create it), compares the hash, and refuses when the document is not the one that was read. Of two writers that read the same state, one is refused: exit code `1`, `"reason": "conflict"` from `decide`. The lock is not waited for.
- **Not guaranteed:**
  - A process killed between taking the lock and releasing it leaves the lock file, and every later write of that document is refused until a person deletes it. The message names the file.
  - Only writers that go through `replace_json` are held back. An editor, or a script that writes the file directly, is noticed only if it wrote before the comparison.
  - A rejection that withdraws an approval writes two files, one after the other. If the second write fails, the approval is withdrawn and the decision is not recorded: the result is held back, and the reason is missing.
  - The files a decision is about are hashed when the request is listed and again inside the approval. A file changed after that last hashing and before the record is written is not noticed then; it is noticed by `plan`, `run` and `export`, which hash again and find that the approval does not apply.
  - A file system where creating a file exclusively is not atomic (some network shares) gives no lock.
  - Nothing stops two identical `run` commands from running at the same time.

## 4. Two roles for ComfyUI

| | The client that exists | The extension that is planned |
|---|---|---|
| Direction | The pipeline calls a ComfyUI server | ComfyUI (a person in its screen) calls the pipeline |
| Code | `src/modularcharacter/adapters/comfyui/client.py`, used by `material refine`, `face repair`, `texture-contamination inpaint` | `integrations/comfyui/` (planned; nothing there) |
| Purpose | Repainting textures: upload, queue a workflow, fetch the image | Showing a run, its review requests and pictures; recording decisions; later, nodes that start pipeline steps |
| Safety rule | Refuses a server that is not on this machine unless `--allow-remote-comfyui` | To be decided with the first code. The decision endpoint writes approvals, so it must not be reachable for anybody who can reach the ComfyUI port; see the open questions |
| Needed by Core | No: without a server the repaint steps say so | No: Core and its tests never import it |

They stay separate. The client does not learn about approvals, and the extension does not go through the client.

## 5. The extension as planned

### Where it lives

`integrations/comfyui/modularcharacter_review/` in this repository: outside `src/`, so that the Python package does not contain it and `pip install modularcharacter` does not bring it. It is copied or linked into ComfyUI's `custom_nodes` folder. Whether it is published to the Comfy Registry from here or from a repository of its own is open.

### What it will call in Core

Only this, and nothing below it:

| Need | Call |
|---|---|
| What waits in a run | `modularcharacter reviews <run>` (or `review_cli.list_reviews`) |
| Record an answer | `modularcharacter decide <run> <request ID> --decision ...` (or `review_cli.decide`) |
| Show the pictures and review files | The paths in the listing |
| Go on after an approval | `modularcharacter run ...` with the same inputs, started by the person or the extension as a subprocess |

By default the extension should call the commands as a subprocess of the pipeline's own Python, not import the package: ComfyUI runs custom nodes in its own environment, where every extension's dependencies are installed side by side (see below), and the pipeline has dependencies of its own. The commands print JSON and use exit codes for exactly this.

### What ComfyUI offers, as far as verified

Read on the official documentation on 2026-12-24. The pages do not say which ComfyUI version they describe; nothing here was tried against a running ComfyUI, and no ComfyUI source code was read.

| Fact | Source |
|---|---|
| ComfyUI scans `custom_nodes` for Python modules at start; a module that exports `NODE_CLASS_MAPPINGS` is a custom node; `NODE_DISPLAY_NAME_MAPPINGS` is optional; `WEB_DIRECTORY` names the folder of JavaScript files | https://docs.comfy.org/custom-nodes/backend/lifecycle |
| A node class has `INPUT_TYPES`, `RETURN_TYPES`, `FUNCTION`, `CATEGORY`, and `OUTPUT_NODE = True` for an output node | https://docs.comfy.org/custom-nodes/backend/server_overview |
| A newer "V3" schema exists (`comfy_api`, `comfy_entrypoint()`, `io.ComfyNode`, `define_schema`); its first version `v0_0_2` is current and "more changes will be made to it without warning"; new node features go to V3 only | https://docs.comfy.org/custom-nodes/v3_migration |
| All `.js` files in the web directory are loaded by the browser; an extension calls `app.registerExtension({name, setup, ...})` | https://docs.comfy.org/custom-nodes/js/javascript_overview |
| A sidebar tab: `app.extensionManager.registerSidebarTab({id, icon, title, type: "custom", render(el)})` | https://docs.comfy.org/custom-nodes/js/javascript_sidebar_tabs |
| A bottom panel tab: `bottomPanelTabs` in `registerExtension` | https://docs.comfy.org/custom-nodes/js/javascript_bottom_panel_tabs |
| Commands, menu entries, settings, toasts and `prompt`/`confirm` dialogs have documented APIs | https://docs.comfy.org/custom-nodes/js/javascript_commands_keybindings , `javascript_topbar_menu`, `javascript_settings`, `javascript_toast`, `javascript_dialog` on the same site |
| A custom node adds HTTP routes with `PromptServer.instance.routes` (aiohttp) | https://docs.comfy.org/development/comfyui-server/comms_routes |
| The server sends a message with `PromptServer.instance.send_sync(type, data)`; the page listens with `api.addEventListener` | https://docs.comfy.org/development/comfyui-server/comms_messages |
| `ExecutionBlocker` keeps downstream nodes from running; it does not wait. `POST /interrupt` stops a workflow; it does not pause it | https://docs.comfy.org/custom-nodes/backend/lazy_evaluation , https://docs.comfy.org/development/comfyui-server/comms_routes |
| Registry packaging: `pyproject.toml` with `[project] name`, `version`, `[project.urls] Repository`, `[tool.comfy] PublisherId` (and optional `DisplayName`, `Icon`, `requires-comfyui`); `comfy node publish` | https://docs.comfy.org/registry/specifications , https://docs.comfy.org/registry/publishing |
| The registry does not permit installing packages at run time through subprocess calls, nor `eval`/`exec` | https://docs.comfy.org/registry/standards |
| ComfyUI-Manager installs a node's `requirements.txt` with pip and calls its `install.py`; installing from a Git URL is off by default | https://github.com/Comfy-Org/ComfyUI-Manager (README) |
| A custom node's dependencies are installed into the environment ComfyUI runs in; conflicting pins of two extensions break it | https://docs.comfy.org/installation/install_custom_node , https://docs.comfy.org/installation/dependencies |

Not verified, and to be settled before code depends on it:

- **Whether a node can wait for a person.** No official mechanism to pause a workflow until somebody answers was found on the pages read. Community packages do it by blocking inside a node until a custom route is called; whether a node function that blocks for minutes is supported was not found. The design here does not need it: the pipeline already stops by ending the run and goes on by being run again, so a panel can list requests and record answers without any node waiting.
- Whether ComfyUI-Manager installs `[project].dependencies` from `pyproject.toml` or only `requirements.txt`.
- Which ComfyUI and frontend versions the sidebar and bottom panel APIs need.
- Whether the registry's rule about subprocess calls concerns only package installation (as the sentence read says) or would also be held against an extension that starts the pipeline as a subprocess.
- How authentication of a custom route is done, if at all.

## What is not built

- Any ComfyUI node, panel, route or package. `integrations/comfyui/` does not exist.
- A run that goes on by itself after an approval. Somebody gives `run` again.
- A server or a process that waits. A queue, a "running" marker, cancellation.
- A guard against two identical runs at once.
- A record in the run report of the paths and options the run was given: the report has the inputs' file names and hashes only, so a program that wants to give the same command again has to have kept it.
- Any effect of `rejected` or `changes_requested` besides the record and the state shown.
- A schema file for what `reviews` and `decide` print. The format is versioned (`reviews_version`) and described above.
- A test of any of this against Blender or ComfyUI. The interface is tested on hand-built reports, plans and workspaces; no test runs `run` to a stop and then `reviews` and `decide` on what it left.

## Next steps

1. A Blender test that takes a real `run` to its stop at the gate and at validation, lists the requests, decides them, and runs again to the export.
2. Record in the run report what is needed to give the run again, and write a marker while a run is going, so that `running` means something and a second identical run is refused.
3. The extension's first code: a sidebar panel that lists runs and requests from `reviews`, shows the pictures, and posts to a route that calls `decide`. Settle before that who may reach the route.
4. Only then nodes that start pipeline steps.
