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

Since run report 1.5 the report records how the run was given (`invocation`), and `resume <run>` gives it again from the report: the same `run` command through the same code, which approves nothing and stops where `run` stops ([Run](RUN.md#resume-the-same-run-from-its-report)). While a run works, `runs/<run_id>/running.json` says so and the same run is not started a second time ([Run](RUN.md#while-a-run-is-going)).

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
| `running` | `running.json` in the run's folder names a process that lives on this host (or cannot be checked: another host, an unreadable marker). The report on disk, if any, is of the run before | `running.json`, written before the first stage, updated as each stage begins, removed when the run ends |
| `queued` | **nothing.** There is no queue: a run starts when the command is given | – |
| `cancelled` | **nothing.** A run stopped with Ctrl-C removes its marker and writes no report of being stopped; an earlier report of the same run ID stays. A run that is killed leaves its marker, and that is `interrupted` (below), which does not say why | – |

One state the issue does not name is printed: **`interrupted`**, when `running.json` is there and its process is gone. It is what the files can honestly say of a run that was killed, crashed, or lost its machine. It was not called `cancelled` because a marker cannot tell a person's intent from a crash, and because the ordinary way to stop a run (Ctrl-C) leaves no marker at all. The next `run` or `resume` replaces the marker and runs.

`reviews` (below) prints one of `completed`, `failed`, `review_required`, `approved`, `rejected`, `changes_requested` for a run, worked out as the table says; `running` or `interrupted` when there is a marker, before anything else; and `stale` when the plan on disk is not the one the report describes. It never prints `queued` or `cancelled`, because nothing could make them true.

Two things a reader might assume and should not:

- `rejected` and `changes_requested` **change nothing in the pipeline.** A rejected result was already held back because it has no approval; the record says that somebody looked and why they said no. Nothing reads it to route work, start a repair, or fail a run.
- `approved` is a state of the requests, not of the run. The run has not gone on. Somebody gives the `run` command again, or `resume`.
- `running` is read from a file and a process ID. A process ID can pass to another program after a crash; the marker then looks alive until a person deletes it ([Run](RUN.md#while-a-run-is-going)).

## 3. The interface in Core (built)

Code: `core/review/requests.py` (the logic, standard library only, reads and writes no file), `review_cli.py` (reads the files and offers the two commands and the two functions `list_reviews` and `decide`), `core/jsonfile.py` (`read_json_guarded`, `replace_json`), `core/running.py` (the marker of a run that is going, standard library only), `run_cli.py` (`resume`, `resume_arguments`, `invocation_of`). Tests without Blender and without ComfyUI: `tests/test_review_requests.py`, `tests/test_running.py`, `tests/test_run.py`; with Blender, on what a run really leaves: `tests/test_blender_run.py`.

### Review requests

A review request is one thing a person is asked to judge in a run: the pose or the segmentation of one asset at the gate, or one validation check of the assembly that did not pass.

```powershell
python -m modularcharacter reviews <run folder or run-report.json>
```

prints one JSON object (`reviews_version` 1.1; 1.0 had no `running`, no `resume_command` and not the states `running` and `interrupted`):

| Field | Meaning |
|---|---|
| `run_id`, `report`, `run_status`, `stopped_at`, `next_steps` | From the run report |
| `state` | The state of the run, as in the table above, or `stale` |
| `stale` | Null, or why the report can no longer be used (the plan was changed or is gone). No requests are given then |
| `running` | Null, or what `running.json` says: `marker` (its path), `run_id`, `pid`, `host`, `started_at`, `stage`, `updated_at`, `alive` (true: the process lives on this host; false: it is gone; null: it cannot be known), and `problem` (why it cannot be known) |
| `resume_command` | The command that gives the run again from its report, or null when the report does not say how it was given (before run report 1.5) |
| `requests` | The review requests. None while the state is `running`: nothing is read of files a run may be writing |

A first run that has not ended has a marker and no report. `reviews` then answers with `report` null, the run ID from the marker, the state `running` (or `interrupted`) and no requests.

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

The requests are read from the files as they are when the command runs, not from what the report said then. The report only tells which plan and which run folder. Requests that were answered stay in the list with their state, so a screen can show what was decided. Exit code `0` when the run is `completed` or `approved`, `1` otherwise, `2` when there is neither a report nor a marker to read.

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
- **Nothing is decided while the run is going**: exit code `1`, `"reason": "running"`, nothing written, whatever the decision. The files the decision would be about may be about to change. This is a check of the marker before the decision, not a lock: a run that starts in the moment after it is not held back, and what protects the result then is what always does, the hashes in the approval. An `interrupted` run does not refuse a decision.
- **After the last approval `next` names the command**: `Run again with the same inputs: modularcharacter resume "<run folder>"` when the report says how the run was given, and the sentence without a command when it does not.
- Output is one JSON object: `status` `recorded` with the record, where it was written and the run's state afterwards; or `refused` with `reason` (`stale_request`, `conflict`, `not_approvable`, `running`); or `error` with `bad_input`. Exit codes `0`, `1`, `2` in that order. A missing reviewer, a missing comment for a "no", missing pictures for a tear, or a picture drawn of another file are bad input.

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
  - Two identical `run` commands at once: the second is now refused by the marker ([Run](RUN.md#while-a-run-is-going), with what that does not guarantee). Two runs of different inputs that share an asset are still not kept apart.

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
| Go on after an approval | `modularcharacter resume <run>` (or `run_cli.resume`), started by the person or the extension as a subprocess. It is the `run` command the report recorded; refused when an input changed |
| Whether a run is going | `state` and `running` in what `reviews` prints |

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
- A run that goes on by itself after an approval. Somebody gives `run` again, or `resume`.
- A server or a process that waits. A queue. Cancellation: nothing stops a run from outside but ending its process, and nothing records that it was stopped on purpose.
- Progress within a stage. The marker names the stage and when it began, nothing finer.
- A start of a new run from a screen: `resume` gives an existing run again; the first `run` still needs its command line.
- Any effect of `rejected` or `changes_requested` besides the record and the state shown.
- A schema file for what `reviews` and `decide` print. The format is versioned (`reviews_version`) and described above.
- A test of any of this against ComfyUI. Against Blender, `tests/test_blender_run.py` takes a real run through its reviews by request ID and on to the export with `resume`, and refuses a second run beside a marker.

## Next steps

Done: a Blender test of a real run through its reviews; the record in the run report of how the run was given, with `resume`; the marker of a run that is going.

1. The extension's first code: a sidebar panel that lists runs and requests from `reviews`, shows the pictures, posts to a route that calls `decide`, and starts `resume` as a subprocess after the last approval. Settle before that who may reach the route.
2. Decide whether a run is to be stopped from the screen. That needs something Core does not have: a way to ask a run to stop between stages and a record that it was asked, which is what `cancelled` would have to rest on.
3. Only then nodes that start pipeline steps.
