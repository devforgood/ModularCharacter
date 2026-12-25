# ComfyUI Extension: the approval interface in Core, the review panel and the first nodes

For people who install and use the extension there is a guide in Korean: [ModularCharacter ComfyUI 확장: 사용 안내](COMFYUI_EXTENSION_GUIDE.ko.md) (install on Windows, settings, the setup check, reviewing, the nodes, update, removal, troubleshooting by symptom). This document is the developer's.

Status: **four slices are written and none has been run in ComfyUI.** [Issue #37](https://github.com/devforgood/ModularCharacter/issues/37) asks for a ComfyUI extension with a human approval workflow. Built: the interface in Core that a review screen calls (sections 1 to 3); in `integrations/comfyui/modularcharacter_review/` a review panel, the routes behind it and a gate node ([section 5](#5-the-extension-the-first-slice-built-not-yet-run-in-comfyui)); five nodes that load a character, show its inspection, give Core's `run` and `resume` and show what was exported, passing references between them and stopping at reviews ([section 6](#6-references-and-the-nodes-that-start-pipeline-work-built-not-yet-run-in-comfyui)); a way to ask a going run to stop, a processing monitor in the panel and two nodes that only read a run ([section 7](#7-stopping-a-run-the-processing-monitor-and-the-nodes-that-only-read-built-not-yet-run-in-comfyui)); and a setup check (a route, a settings view in the panel, and a command for a terminal), refusals that say which rule refused, and the Korean guide ([section 8](#8-the-setup-check-the-settings-view-and-refusals-that-say-why-built-not-yet-run-in-comfyui)). The extension's Python is tested without ComfyUI and its panel script against a stand-in page; **nobody has loaded it in a real ComfyUI yet**, and until somebody goes through [the checklist](#to-try-in-a-real-comfyui) it must not be taken to work there. There are no nodes for analysis, segmentation, textures or rigging as steps of their own, no workflow template file, and no registry package. [What is not built](#what-is-not-built) lists the rest.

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

`run` ([Run](RUN.md)) executes the stages in one process, stops at the first that does not pass, and writes `runs/<run_id>/run-report.json` with `status` (`completed`, `needs_review`, `failed`, and since report 1.6 `cancelled`), `stopped_at`, `next_steps`, pictures under `runs/<run_id>/review/`, and `review.html`. There is no process that waits: the run has ended. A person records an approval with `approve`, and gives the same `run` command again; the run ID is the same, finished work whose files are unchanged is kept, and the stages go on from the approved state.

Since run report 1.5 the report records how the run was given (`invocation`), and `resume <run>` gives it again from the report: the same `run` command through the same code, which approves nothing and stops where `run` stops ([Run](RUN.md#resume-the-same-run-from-its-report)). While a run works, `runs/<run_id>/running.json` says so and the same run is not started a second time ([Run](RUN.md#while-a-run-is-going)). For a program, `run --json` and `resume --json` print how the command ended as one JSON object, which tells a run that stopped from one that was refused because it is going ([Run](RUN.md#for-a-program-run---json-and-resume---json)). `stop <run>` asks a run that is going to end before its next stage; the run then ends itself and its report says `cancelled` ([Run](RUN.md#stopping-a-run-stop)).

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
| `cancelled` | report `status: cancelled` (run report 1.6): somebody asked the run to stop with `stop`, the run read the request before a stage and ended itself there. `stopped_at` is the stage that was not begun, `stop_request` says who asked and when | the report. The request itself (`stop-request.json`) is gone by then: the run took it |
| `queued` | **nothing.** There is no queue: a run starts when the command is given | – |

`cancelled` has this one basis and no other. A run stopped with Ctrl-C removes its marker and writes no report of being stopped; an earlier report of the same run ID stays. A run that is killed (Task Manager, ComfyUI's interruption of a node on Windows, a crash, the machine going down) leaves its marker and writes nothing.

For that, one state the issue does not name is printed: **`interrupted`**, when `running.json` is there and its process is gone. It is what the files can honestly say of a run that was killed, crashed, or lost its machine. It is not called `cancelled` because a marker cannot tell a person's intent from a crash. The next `run` or `resume` replaces the marker and runs.

`reviews` (below) prints one of `completed`, `failed`, `cancelled`, `review_required`, `approved`, `rejected`, `changes_requested` for a run, worked out as the table says; `running` or `interrupted` when there is a marker, before anything else; and `stale` when the plan on disk is not the one the report describes. It never prints `queued`, because nothing could make it true.

Two things a reader might assume and should not:

- `rejected` and `changes_requested` **change nothing in the pipeline.** A rejected result was already held back because it has no approval; the record says that somebody looked and why they said no. Nothing reads it to route work, start a repair, or fail a run. What `reviews` adds since 1.2 is words: who said no with their comment, and what a person can do next (`held_back`, `next_steps` of the request).
- `cancelled` **is not `failed` and undoes nothing.** The stages that finished wrote what they wrote; `resume` gives the same run again and it goes on. A cancelled run's requests, if it has any, can be answered as always.
- `approved` is a state of the requests, not of the run. The run has not gone on. Somebody gives the `run` command again, or `resume`.
- `running` is read from a file and a process ID. A process ID can pass to another program after a crash; the marker then looks alive until a person deletes it ([Run](RUN.md#while-a-run-is-going)).

## 3. The interface in Core (built)

Code: `core/review/requests.py` (the logic, standard library only, reads and writes no file), `review_cli.py` (reads the files and offers the two commands and the two functions `list_reviews` and `decide`), `core/jsonfile.py` (`read_json_guarded`, `replace_json`), `core/running.py` (the marker of a run that is going, standard library only), `run_cli.py` (`resume`, `resume_arguments`, `invocation_of`). Tests without Blender and without ComfyUI: `tests/test_review_requests.py`, `tests/test_running.py`, `tests/test_run.py`; with Blender, on what a run really leaves: `tests/test_blender_run.py`.

### Review requests

A review request is one thing a person is asked to judge in a run: the pose or the segmentation of one asset at the gate, or one validation check of the assembly that did not pass.

```powershell
python -m modularcharacter reviews <run folder or run-report.json>
```

prints one JSON object (`reviews_version` 1.2; 1.0 had no `running`, no `resume_command` and not the states `running` and `interrupted`; 1.1 had not the state `cancelled`, no `finished_at`, `stages`, `stop_request` and `validation`, no `stages` and `stop_request` inside `running`, and no `held_back` and `next_steps` in a request):

| Field | Meaning |
|---|---|
| `run_id`, `report`, `run_status`, `stopped_at`, `next_steps` | From the run report |
| `state` | The state of the run, as in the table above, or `stale` |
| `stale` | Null, or why the report can no longer be used (the plan was changed or is gone). No requests are given then |
| `running` | Null, or what `running.json` says: `marker` (its path), `run_id`, `pid`, `host`, `started_at`, `stage`, `updated_at`, `alive` (true: the process lives on this host; false: it is gone; null: it cannot be known), `problem` (why it cannot be known), `stages` (marker 1.2: every stage of the run that is going with where it stands, as of `updated_at`; null from an older marker), and `stop_request` (who asked this very run to stop and when, or null) |
| `finished_at`, `stages` | From the run report: when it was written, and for each stage its `status`, `started_at`, `seconds` and `findings`, without the files it wrote. Null without a report. While the state is `running` they are of the report on disk, which is of the run before |
| `stop_request` | From the run report: the request to stop that the run found (`requested_by`, `requested_at`, `note`, `honoured`), or null |
| `validation` | Null, or what the plan's validation says: `result` and `checks`, the result of every check by name, the passed ones too. Null when the plan was not validated, while the run is going, and for a stale report |
| `resume_command` | The command that gives the run again from its report, or null when the report does not say how it was given (before run report 1.5) |
| `requests` | The review requests. None while the state is `running`: nothing is read of files a run may be writing |

A first run that has not ended has a marker and no report. `reviews` then answers with `report` null, the run ID from the marker, the state `running` (or `interrupted`) and no requests. An `interrupted` one has a `resume_command` when its marker says how it was given (marker 1.3).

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
| `held_back` | For a request whose state is `rejected` or `changes_requested`: the "no" that holds it back now (`decision`, `reviewer`, `at`, `kind`, `comment`). Null otherwise |
| `next_steps` | For such a request, sentences for a person: the comment first, then that the decision started nothing, that changed inputs, labels or configuration are given with `run` (and with changed inputs or labels are another run), and that the same files can still be approved. Empty otherwise |
| `records` | The folder the records are in |

The requests are read from the files as they are when the command runs, not from what the report said then. The report only tells which plan and which run folder. Requests that were answered stay in the list with their state, so a screen can show what was decided. Exit code `0` when the run is `completed` or `approved`, `1` otherwise (a `cancelled` run included), `2` when there is neither a report nor a marker to read.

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
- **Not over another writer's change.** `approve`, `approve --withdraw` and `decide` read a document together with a hash of its bytes and write it back through `replace_json`, which takes a lock file (`.<name>.lock`, locked by the operating system, so that a killed writer leaves no lock behind; [Run](RUN.md#lock-files)), compares the hash, and refuses when the document is not the one that was read. Of two writers that read the same state, one is refused: exit code `1`, `"reason": "conflict"` from `decide`. The lock is not waited for.
- **Not guaranteed:**
  - A process killed between taking the lock and releasing it leaves the lock file, and every later write of that document is refused until a person deletes it. The message names the file.
  - Only writers that go through `replace_json` are held back. An editor, or a script that writes the file directly, is noticed only if it wrote before the comparison.
  - A rejection that withdraws an approval writes two files, one after the other. If the second write fails, the approval is withdrawn and the decision is not recorded: the result is held back, and the reason is missing.
  - The files a decision is about are hashed when the request is listed and again inside the approval. A file changed after that last hashing and before the record is written is not noticed then; it is noticed by `plan`, `run` and `export`, which hash again and find that the approval does not apply.
  - A file system where creating a file exclusively is not atomic (some network shares) gives no lock.
  - Two identical `run` commands at once: the second is now refused by the marker ([Run](RUN.md#while-a-run-is-going), with what that does not guarantee). Two runs of different inputs that share an asset are still not kept apart.

## 4. Two roles for ComfyUI

| | The client that exists | The review extension (first slice) |
|---|---|---|
| Direction | The pipeline calls a ComfyUI server | ComfyUI (a person in its screen) calls the pipeline |
| Code | `src/modularcharacter/adapters/comfyui/client.py`, used by `material refine`, `face repair`, `texture-contamination inpaint` | `integrations/comfyui/modularcharacter_review/` |
| Purpose | Repainting textures: upload, queue a workflow, fetch the image | Showing a run, how far it is, its review requests and pictures; recording decisions; asking a run to stop; nodes that give `run` and `resume` ([section 6](#6-references-and-the-nodes-that-start-pipeline-work-built-not-yet-run-in-comfyui)) and nodes that read a run ([section 7](#7-stopping-a-run-the-processing-monitor-and-the-nodes-that-only-read-built-not-yet-run-in-comfyui)) |
| Safety rule | Refuses a server that is not on this machine unless `--allow-remote-comfyui` | Answers only requests from this computer and from its own page unless `allow_remote` is set ([below](#who-may-call-the-routes)) |
| Needed by Core | No: without a server the repaint steps say so | No: Core and its tests never import it |

They stay separate. The client does not learn about approvals, and the extension does not go through the client.

## 5. The extension: the first slice (built, not yet run in ComfyUI)

**Nothing of this section has been run inside a real ComfyUI.** The Python side is tested without ComfyUI, with stand-ins for the request, the route table and aiohttp; the panel's script is run under Node against a stand-in page. Both are mock tests: they show that the code does what it says against what the official documentation describes, not that a ComfyUI of any version loads it. [The checklist](#to-try-in-a-real-comfyui) is what a person has to do before this can be called working.

### Where it lives and what is in it

`integrations/comfyui/modularcharacter_review/` in this repository: outside `src/`, so that the Python package does not contain it and `pip install modularcharacter` does not bring it.

| File | What it is |
|---|---|
| `__init__.py` | What ComfyUI reads: `NODE_CLASS_MAPPINGS`, `NODE_DISPLAY_NAME_MAPPINGS`, `WEB_DIRECTORY`. Its last blocks are the only place that imports ComfyUI: one (`server.PromptServer`, `aiohttp.web`) adds the routes, one (`comfyui_version`, `comfy.cli_args`) reads ComfyUI's version and the addresses it listens on for the setup check, one (`comfy.model_management`, `comfy.utils`) gives the nodes ComfyUI's interruption and progress. Without ComfyUI the package imports all the same |
| `settings.py` | The settings, from a JSON file and environment variables |
| `version.py` | The extension's own version (`VERSION`, also `__version__` of the package) and the versions of Core's output it needs (`NEEDS`) |
| `setup_check.py` | The setup check of [section 8](#8-the-setup-check-the-settings-view-and-refusals-that-say-why-built-not-yet-run-in-comfyui): whether what the settings name is there and works. Standard library only |
| `check.py` | The same check from a terminal, before ComfyUI is started: `python check.py [settings.json] [--json]` |
| `network.py` | Which address is this computer's own (used by the rules of who may call and by the check) |
| `service.py` | The adapter: calls Core's commands as a process, names run folders, finds pictures, passes on a request to stop, keeps the `resume` processes it started and the last lines of a process a node started. Standard library only |
| `routes.py` | The routes as plain functions from a `Call` to a `Reply`, the rules of who may call (`guard`), and `register`, which wraps them for aiohttp |
| `pipeline.py` | The adapter of the nodes of sections 6 and 7: references, which input files may be read, Core's long commands as processes that can be stopped, what the reading nodes show. Standard library only |
| `nodes.py` | The eight nodes: ModularCharacter Review Gate, the five of section 6 and the two of section 7 |
| `texts.py`, `web/texts.ko.json` | Every sentence a person reads, in Korean, in one file that the panel and the node both read |
| `web/review_panel.js`, `web/review_model.js` | The sidebar panel (plain ES modules, no build step) and its logic apart from the page |

The extension imports nothing of `modularcharacter`, and nothing under `src/` knows of the extension; a test reads the sources for both.

### Core is called as a command, not imported

The adapter runs `<python> -m modularcharacter reviews|decide|resume|stop|inspect|run ...` with the Python named in the settings and reads the JSON it prints. It was not made to import the package because ComfyUI runs custom nodes in its own Python environment, where every extension's dependencies are installed side by side, and the pipeline needs `pydantic` and `PyYAML` (`pyproject.toml`); Core's logic is standard library only, but the commands go through `cli.py` and `config.py`, which are not. As a command the extension has no dependencies at all, it always meets the same code and rules as the command line, and a pipeline of another version only has to print the same JSON.

The price: a Python is started for every question (some tenths of a second each). The list of runs asks once per run, four at a time, and only about the 40 newest runs of each output root. The process's output is read as UTF-8 (`PYTHONIOENCODING` is set for it), and what a person typed is passed as one argument each (`--reviewer=<text>`, `--comment=<text>`), never through a shell.

### Install by hand

1. Copy or link `integrations/comfyui/modularcharacter_review` into `ComfyUI/custom_nodes/` (on Windows a junction will do: `mklink /J <ComfyUI>\custom_nodes\modularcharacter_review <repository>\integrations\comfyui\modularcharacter_review`).
2. In that folder copy `settings.example.json` to `settings.json` and fill it in. The file is not tracked by Git here.
3. Restart ComfyUI and open it in the browser as `http://127.0.0.1:8188` or `http://localhost:8188`. By another name the routes refuse the page (see below).

It installs nothing and has no `requirements.txt` and no `install.py`: it uses the standard library and the `aiohttp` ComfyUI itself runs on. It has no Python dependencies of its own, so nothing it does can upgrade or replace a package of ComfyUI's environment (PyTorch, CUDA); a test asserts that the three files are absent.

Before ComfyUI is started, `python check.py` in that folder says whether the settings are usable ([section 8](#the-check-from-a-terminal-checkpy)). The steps with their commands, copy against junction, update and removal are in the [Korean guide](COMFYUI_EXTENSION_GUIDE.ko.md).

### Settings

`settings.json` in the extension's folder, or the file the variable `MODULARCHARACTER_REVIEW_SETTINGS` names. Read anew on every request, so a change needs no restart.

| Key | Variable in its place | Meaning |
|---|---|---|
| `output_roots` | `MODULARCHARACTER_REVIEW_OUTPUT_ROOTS` (several separated as `PATH` is) | The output roots (`--output-root` of `run`) whose `runs/` folders are shown, and the only places a node lets Core write to; a node names one by its number in this list. Absolute paths of existing folders; others are left out and named in the panel. No run outside them is read, and nothing outside them is written, through the extension |
| `input_roots` | `MODULARCHARACTER_REVIEW_INPUT_ROOTS` (the same) | The folders a node may read an asset, a label file or a configuration file from. Absolute paths of existing folders. Empty by default, and then no node reads any file. A file counts as inside only when it lies there once every link is followed ([below](#which-files-a-node-may-touch)) |
| `python` | `MODULARCHARACTER_REVIEW_PYTHON` | The Python executable of the environment `modularcharacter` is installed in. Without it Core is not called and the panel says so |
| `pythonpath` | `MODULARCHARACTER_REVIEW_PYTHONPATH` | Optional: put in front of `PYTHONPATH` for those processes, for a source checkout that is not installed (`<repository>/src`) |
| `blender` | `MODULARCHARACTER_REVIEW_BLENDER` | Optional: given to `inspect`, `run` and `resume` as `BLENDER_BIN`. A run that recorded `--blender` uses that instead, and so does one whose configuration file names a Blender. Without it Core looks for `BLENDER_BIN` in ComfyUI's environment and for `blender` on `PATH` |
| `cwd` | `MODULARCHARACTER_REVIEW_CWD` | Optional: the folder the commands are started in. `run` and `resume` read relative paths inside a configuration file from there ([Run](RUN.md#resume-the-same-run-from-its-report)) |
| `run_timeout_seconds` | `MODULARCHARACTER_REVIEW_RUN_TIMEOUT_SECONDS` | How long a node waits for `run` or `resume` before it ends the process. A whole number above 0; `7200` when not given or not usable. `inspect` is given 900 seconds, which is not a setting |
| `allow_remote` | `MODULARCHARACTER_REVIEW_ALLOW_REMOTE` (`1`, `true`) | Whether other computers may call the routes. `false` unless the file says exactly `true`. See below before turning it on |

The settings file was put in the extension's own folder, not in ComfyUI's user folder, because finding that folder needs a ComfyUI API (`folder_paths`) that was not verified; the variable lets it lie anywhere.

### Routes

Added to ComfyUI's server under `/modularcharacter/review` (ComfyUI also serves every route under `/api`, which is what its `api.fetchApi` calls). JSON in and out.

| Route | Does | Answers |
|---|---|---|
| `GET /runs` | Lists the runs of every output root, newest first, each with the state `reviews` gives it | `200` `{configured, settings, problems, allow_remote, roots: [{index, path, runs: [{run_id, state, run_status, stopped_at, requests, waiting, stale, problem, modified, stage, stage_since, stop_asked}], more, problem}]}`. `stage` and `stage_since` are the marker's while the state is `running`, null otherwise; `stop_asked` says that somebody asked the going run to stop. A run Core cannot read has the state `unreadable` and why |
| `GET /reviews?root=<n>&run=<run ID>` | What `modularcharacter reviews` prints for that run, unchanged; the `resume` started from here; and the last lines of a process a node of this ComfyUI started for the run | `200` `{root, run, listing, job, node}` (`node`: `{state: none|running|ended, pid, started_at, ended_at, output}`) |
| `GET /picture?root=&run=&request=<request ID>&name=<picture name>` | Sends one picture of a request | The PNG, or `404` |
| `POST /decision` with `{root, run, request_id, decision, reviewer, comment, reviewed}` | Calls `modularcharacter decide`. `decision` is `approve`, `reject` or `request-changes`; `reviewed` is a list of picture names of that request. The kind is always `human` | `200` Core's `recorded` object; `409` Core's refusal with `reason` `stale_request`, `conflict`, `not_approvable` or `running`; `400` `bad_input` |
| `POST /resume` with `{root, run}` | Starts `modularcharacter resume <run>` as a process and returns at once | `202` `{status: "started", job}`; `409` `running` while the one started here before has not ended |
| `GET /resume?root=&run=` | The server-local process, Core's durable run state, and the node monitor | `200` `{job, listing, node}`; `job` is `{state: none|running|ended, pid, started_at, ended_at, exit_code, output, result}`, `listing` is exactly what `modularcharacter reviews` prints, and `node` is the in-memory node monitor. After a ComfyUI restart, `job` and `node` may be `none`, but `listing` still reports `running`, `interrupted`, `review_required`, `completed`, etc. from the run marker/report on disk. |
| `POST /stop` with `{root, run, reviewer}` | Calls `modularcharacter stop <run> --by=<reviewer>`: asks the run to end before its next stage. Ends no process ([section 7](#stop-after-this-stage-and-interrupt-are-two-things)) | `200` Core's object, `status` `requested` or `already_requested`; `409` Core's refusal with `reason` `not_running`, `interrupted`, `cannot_check` or `conflict`; `400` `bad_input` (no name) |
| `GET /check` | The setup check ([section 8](#8-the-setup-check-the-settings-view-and-refusals-that-say-why-built-not-yet-run-in-comfyui)). Takes nothing from the request | `200` `{check_version, checked_at, ok, configured, counts, checks: [{id, status, message, action, detail}], settings, versions, comfyui}` |

Every error is `{status, reason, message}`; a `forbidden` also has `detail`, the rule that refused ([section 8](#a-refusal-says-which-rule)). Besides Core's reasons: `forbidden` (`403`), `not_found` (`404`), `not_configured` (`503`, no `python`), `core_unavailable` (`502`, the process could not be started or printed no JSON; a pipeline from before `stop` answers the stop route so). The `message` is Core's or the adapter's English sentence; the panel shows its own Korean sentence for the `reason` and the message beneath it.

- **A run is named by the number of its output root and its ID**, never by a path. The ID must be a single name, and `<root>/runs/<ID>` must be that very folder once every link is followed: `..`, separators, absolute paths and a link or junction that leads elsewhere are refused.
- **A picture is named by request ID and name.** The route looks the name up in the listing Core gave for that request and sends the file only when it is a `.png` inside the run's `review` folder. No path from a request is read, and a listing that named a file elsewhere would not be served either.
- **`reviewed` goes the same way**: only pictures Core listed for that request can be named as looked at.
- **The adapter judges the form of a decision, not the decision.** What may be approved, what an approval binds, and whether the run is going are asked of Core each time; nothing is cached but where the listed pictures are.
- **`resume` is one at a time per run** among those started here. One started elsewhere is refused by Core through its marker: the process then ends with exit code `1` and Core's sentence is in `output`. The exit code is `resume`'s: `0` completed, `1` stopped again or refused, `2` the run could not be given again. The process is started as `resume --json`, and the object it prints last is `result` ([Run](RUN.md#for-a-program-run---json-and-resume---json)): the panel says from its `status` and `reason` whether the run stopped again (and at which stage), failed, was refused because it is going, or could not be given again, and falls back on the exit code only when there is no `result` (a pipeline before `--json`). The bookkeeping is in memory: after a restart of ComfyUI `job` is `none`, and a `resume` that is still going shows as the state `running` of the listing. No route ends a process: `POST /stop` asks the run to end itself between stages. A process that is going when ComfyUI is closed is not ended by this code (what the operating system then does with it was not tried).
- The handlers wait for a process, so each runs in a thread (`run_in_executor`) and ComfyUI's server loop is not held up.

### Who may call the routes

The decision route writes approvals. ComfyUI has no user identity: its server answers whoever reaches the port, and nothing was found in its documentation that authenticates a custom route. So:

- **Only this computer, by default.** The address the connection came from (the socket's peer, never a header such as `X-Forwarded-For`) must be a loopback address, or the answer is `403`. This holds for every route, reading ones included, since the listing holds paths of this machine.
- **Only addressed as this computer.** The `Host` header must be `localhost` or a loopback address. A foreign web page whose name was made to resolve to `127.0.0.1` (DNS rebinding) is thereby refused, and so is ComfyUI opened as `http://<machine name>:8188` even from the same machine.
- **Not from a foreign page.** An `Origin` header must match `Host`, and `Sec-Fetch-Site`, when the browser sends it, must be `same-origin` or `none`.
- **A header a form cannot send.** Every route but the picture needs `X-ModularCharacter-Review`; every `POST` (a decision, a resume, a stop) also needs the content type `application/json`. A page of another origin cannot add that header without a preflight request, and ComfyUI's own CORS option (`--enable-cors-header`) does not allow it (its allowed headers are `Content-Type, Authorization`).
- **`allow_remote: true` lifts the first two points and nothing else.** Then whoever can reach ComfyUI's port can list runs, see pictures, record approvals under any name, start `resume` and ask a run to stop. It is for a trusted network only, and the panel shows a warning while it is on.
- **The reviewer's name is free text.** It is what was typed into the panel, remembered in that browser. It is recorded as given and proves nothing about who decided; the record's kind is always `human` because a person pressed the button, which the server cannot check either.

ComfyUI adds a check of its own in front (read in its `server.py`): a request marked `cross-site`, or one to a loopback `Host` whose `Origin` differs, gets `403` unless `--enable-cors-header` is set. The rules above do not rely on it.

Not covered: another program or another user account on the same computer can call the routes like the browser does; so can anything that can run `modularcharacter decide` there. A reverse proxy in front of ComfyUI on the same machine makes every request come from loopback: behind one, the `Host` rule is what is left, and `allow_remote` should stay off.

### The panel

A sidebar tab ("ModularCharacter 검토"):

- the reviewer's name, kept in the browser's `localStorage`;
- the runs of every output root with their state, how many requests wait, and for a run that is going the stage it is at;
- for the chosen run its state with a sentence that says what it means and what the person can do, the stage it stopped at, Core's `next_steps`, the processing monitor ([section 7](#the-processing-monitor)), and why it is stale;
- for each request: subject and check, state, for one that was rejected or sent back the comment first with what can be done ([section 7](#a-no-made-visible)), Core's findings, the pictures (the sheets with front, side and back, and the detail sheet) with a tick "looked at" each, the files to open in Blender as paths, the files and hashes the decision is bound to, the history of answers, a comment field and the three buttons;
- "이어서 실행" (continue the run) when the run is `approved`, `interrupted` or `cancelled` and its report says how it was given, then the process's state and its last output, asked for every three seconds while it goes;
- "다음 단계 전에 중지" (stop before the next stage) while the run is `running`;
- "설정 점검" (the settings view of [section 8](#the-settings-view)), which the panel opens by itself, once, when the settings name no output root or no Python.

The panel refuses to send what Core would refuse as badly formed (no name; no comment for a "no"; no picture ticked for `pose_deformation`) and offers no button for a request that is not approvable, for a run that is going, or for a stale report. Those are conveniences: Core decides again on every call. Text from files is put on the page as text, never as markup. A decision that Core refuses is shown with the Korean sentence for its reason and Core's own message, and the list is read again.

While a run is `running` no request is shown, as Core lists none.

### The node: ModularCharacter Review Gate

Category `ModularCharacter`. A run in, the same run out: named by `run_folder` (text), by `run` (a run reference of [section 6](#the-two-references)), or by both when they are the same run; out go the folder as text and a reference as the run is now. It asks Core for the run's reviews through the adapter and **raises an error**, which is how a ComfyUI workflow fails, unless the run's state is `approved` or `completed` and every request listed is approved. The message names the run, its state and each open request. A folder that is not a run under an output root of the settings, a reference that cannot be read, two inputs that name different runs, a Core that cannot be called, and an answer that cannot be read all keep it closed. It is asked on every execution (`IS_CHANGED` returns NaN), because the answer lies in files that change while the input stays the same. The state a reference carries opens nothing: only what Core says at that moment does.

It approves nothing, starts nothing, and there is no node that approves. `approved` means that the requests are approved, not that the run went on: the gate passes a run, and what is in its folder is as far as the run came.

### Tests, and what kind they are

| Test | Kind | Shows |
|---|---|---|
| `tests/test_comfyui_review_extension.py`, all but the two below | Without ComfyUI. The extension's real Python, Core's real code, run folders built by hand; a stand-in for the request (`Call`, or a fake aiohttp request), for the route table and for `aiohttp.web` | Listing, decisions and their refusals, the rules of who may call, containment and traversal, pictures, the `resume` bookkeeping (with a stand-in command, and once with Core's real `resume` refusing a report), the gate, the settings |
| `test_core_is_called_as_a_command_of_the_python_in_the_settings`, `test_resume_of_a_real_report_...` | The same, but through a real process of `python -m modularcharacter` | That the command line, the encoding and the exit codes are what the adapter expects |
| `test_the_panel_s_logic_under_node`, `test_the_panel_draws_and_sends_...` (`tests/js/`) | Mock, under Node.js; skipped where Node is not installed. A stand-in `document`, `app` and `api` | That the panel script runs, draws what the routes answer, and sends what they read |
| `tests/test_comfyui_character_nodes.py`, most | Without ComfyUI and without Blender. The nodes' real Python and Core's real commands in the same process, on files built by hand; where a stage of a run would start Blender, the stage is a stand-in that stops the run | References and their staleness, which files are read (traversal, links, formats, no roots), `IS_CHANGED`, the command lines given to Core, a stop for review as a reference, the refusals (going already, failed, bad answer), the gate taking a reference, Continue Run, Export Info |
| The same file, where the test gives `long=` a function of its own | Mock of the long command: shows what the adapter would start and how it reads an answer, not what Core does | Asset Info around `inspect`, answers that are not Core's |
| `test_run_through_a_real_process_says_that_blender_is_missing`, `test_export_info_says_...` | Through a real process of `python -m modularcharacter` (`run --json`, `reviews`), on a path that ends before Blender | That `run_long`, the command line and `--json` fit together |
| `test_a_long_command_...`, `test_an_interrupted_execution_...` | A stand-in command that starts a child of its own and writes a marker as Core does | That a process and what it started are ended on an interruption and after the time allowed, that the marker left is read by Core as `interrupted`, and that the host's own exception is raised |
| `test_with_comfyui_there_...` | Mock: stand-ins for `comfy.model_management` and `comfy.utils` | That the block in `__init__.py` wires what was read in ComfyUI's source |
| `test_a_going_run_is_asked_to_stop_...`, the stop part of `test_registered_on_a_server_...` (`tests/test_comfyui_review_extension.py`) | Without ComfyUI: the route's real Python and Core's real `stop` in the same process; the run that is "going" is a marker that names the test's own process | What the stop route sends and answers, its guards, its refusals, and that Core's marker and the process are left alone |
| `test_stop_is_core_s_own_command_through_a_real_process` | Through a real process of `python -m modularcharacter stop` | The command line, the encoding of a Korean name, the exit codes |
| `test_a_run_that_was_asked_to_stop_...` (`tests/test_comfyui_character_nodes.py`) | Core's real `run` in the same process with a stand-in first stage, asked to stop through the route while that stage works | That the run ends `cancelled`, the node fails with a sentence of its own, and queued again the same run goes on |
| `test_view_report_...`, `test_validation_result_...` | The nodes' real Python and Core's real `reviews` in the same process, on run folders built by hand; once through a real process | What the two reading nodes show for each state, and that they write nothing |
| `test_the_lines_of_...` (both files) | A stand-in command; the adapter's own bookkeeping | That the lines a node's process prints reach the route |
| `tests/test_blender_comfyui_nodes.py` | With Blender, through real processes of Core: Load, Asset Info, run, the gate, a decision, Continue Run, Export Info, View Report and Validation Result on generated characters. **Written and not run yet** | Once run: that the nodes and Core fit together on a real run |
| `tests/test_blender_run.py`, the two tests about `stop` | With Blender: a real run asked to stop between stages, in the same process and from another process. **Written and not run yet** | Once run: that a real run ends `cancelled` before a stage and that `resume` completes it |
| `tests/test_comfyui_setup_check.py`, where the test gives `call=` answers of its own (`QUICK`, `answers(...)`) | Mock of the programs: the check's real Python on folders built by hand, with what a Python, a pipeline and a Blender would print given in the test, and no process | The settings file's cases, the roots and where they lie, `allow_remote` and the listen address, every answer a pipeline can give to `versions` (missing, before `versions`, older, newer, another first number) |
| The same file: `test_a_working_setup_...`, the first two cases of `test_a_pipeline_that_is_missing_...`, `test_python_is_set_...`, the first and last case of `test_blender_is_looked_for_...`, `test_a_blender_that_does_not_answer_...` | Through real processes of **stand-in programs**: a `.cmd` file (a shell script elsewhere) that runs a few lines of Python in place of `python` and of `blender`. Blender itself is never started | That the check starts what the settings name, reads what it prints, and ends a program that does not answer, with what it started |
| `test_the_real_pipeline_through_a_real_process_is_new_enough` | Through a real process of this Python and `python -m modularcharacter versions` | That the extension's `NEEDS` are what this pipeline prints, and that `pythonpath` and `cwd` reach the process |
| `test_check_py_prints_...`, `test_check_py_runs_from_a_copy_...` | Through a real process of `python check.py`, the real pipeline, a stand-in for Blender; once from a copy of the package under a `custom_nodes` folder by another name (no ComfyUI in it) | The script's output in Korean, its exit codes, `--json`, that it finds its package under any folder name, and where ComfyUI's folder is taken to be |
| `test_the_check_route_...`, `test_a_refusal_names_its_rule_...`, `test_a_refusal_is_logged_...` | Without ComfyUI: the route functions with a `Call`, once through the fake aiohttp request and route table; the log through `caplog`, the clock a stand-in | The check route and its guards, `detail` of every rule, what a refusal does not say, one log line per refusal and no more than the limit |
| `test_what_comfyui_says_of_itself_...` | Mock: stand-ins for `server`, `aiohttp`, `comfyui_version` and `comfy.cli_args` | That `__init__.py` reads version, listen address and port when they are there, and goes on without them |
| The settings view in `tests/js/` (both files) | Mock, under Node.js; skipped without Node | That the view is asked for and drawn, opens by itself once when nothing is configured, changes nothing, and that every refusal and every answer that is not the package's has a Korean sentence |
| Against a real ComfyUI | **None.** | – |

No test starts ComfyUI, loads the panel in a browser, or sends an HTTP request. No test of the extension starts Blender except `tests/test_blender_comfyui_nodes.py`; the setup check's `blender --version` is only ever given a stand-in.

### To try in a real ComfyUI

Nobody has done these yet. Note the ComfyUI and frontend versions with the result. The first session starts with the setup check (A1 to A10): it is what tells quickest where a first try is stuck. The numbers 1 to 29 are as they were, so that references to them hold.

The setup check, first (section 8):

- **A1.** Before ComfyUI is started: `python check.py` in the extension's folder as installed (linked or copied), with no `settings.json`, prints "설정 파일이 없습니다" with the file to make, and exits `1`. With a `settings.json` made as the guide says it exits `0` and names the Python, the pipeline's version and Blender's. Try it once with the pipeline's Python and once with ComfyUI's own (the portable build's `python_embeded\python.exe`); the Korean text is readable in `cmd` and in PowerShell.
- **A2.** `check.py` took how long, and no `python` or Blender process and no window is left behind (Task Manager). No file `.modularcharacter-review-check-*.tmp` is left in an output root.
- **A3.** ComfyUI is started with **no** `settings.json`: the panel opens on "설정 점검" by itself and shows the five steps with the path of the file to make. Pressing "실행 목록으로" and then "새로 고침" does not open it a second time.
- **A4.** `settings.json` is made while ComfyUI runs, then "다시 점검": the checks pass **without a restart**. The same after correcting a wrong `python` path: the list of runs reads "읽을 수 없음" with the sentence about `python` above it, and after the correction and "새로 고침" the runs are read.
- **A5.** The versions in the view: the extension's, the pipeline's, the Python's and Blender's are right, and **ComfyUI's version is the one ComfyUI itself shows**. If it reads "확인되지 않음", `comfyui_version` could not be imported by a custom node; note it.
- **A6.** The listen address in the view: ComfyUI started plainly shows `127.0.0.1` and the check says "이 컴퓨터에서만"; started with `--listen` it shows `0.0.0.0,::` and the sentence about `403`. If it reads "확인하지 않았습니다" inside ComfyUI, `comfy.cli_args` could not be read; note it.
- **A7.** Installed through a junction, and installed as a copy: in both the view names the settings file that was read, and an output root put inside ComfyUI's folder gets the warning "ComfyUI 폴더 … 안에 있습니다" (this shows whether `__file__` of a custom node goes through `custom_nodes` when it is a junction).
- **A8.** Each refusal says which rule: opened as `http://<machine name>:8188` on the same machine, the panel shows the sentence about the address (`host`); from another computer (`--listen`), the sentence about another computer (`peer`). ComfyUI's log has one line "ModularCharacter review: refused ..." for each, with the rule and the peer, and no more than five in a minute however often "새로 고침" is pressed.
- **A9.** The extension's folder renamed in `custom_nodes` (as ComfyUI-Manager would name it after a registry name, for one `modularcharacter-review`): ComfyUI loads it, the panel finds its texts and the routes answer.
- **A10.** With `"allow_remote": true`: the panel and the view both warn, and from another computer the panel works.

Then the panel, the routes and the gate:

1. ComfyUI starts without an import error for `modularcharacter_review`, and its log (at level INFO) has the line "ModularCharacter review: 8 routes added under /modularcharacter/review". The node menu has the category `ModularCharacter` with eight nodes under their Korean names.
2. The sidebar shows the tab with an icon (the icon class `pi pi-check-square` is of a set the documentation calls phased out; if nothing shows, it is to be changed to a Lucide class the frontend has).
3. Without `settings.json` the panel opens on the settings view (A3); back at the list it says that settings are missing, and nothing else happens.
4. With the settings, the runs of an output root are listed with their states. Opened as `http://<machine name>:8188`, the panel reports that it was refused, and why (A8).
5. A run that waits shows its requests with findings and pictures; a picture opens large in a new tab.
6. Approve, reject and request changes each record what the same `decide` command would (compare the files), and the state changes. A rejection without a comment is not sent. `pose_deformation` cannot be approved without a picture ticked.
7. A decision after a file changed is refused as stale and the list is read again.
8. After the last approval "이어서 실행" starts `resume`; the output appears while it goes; requests disappear while the state is `running`; at the end the state is what `reviews` says.
9. ComfyUI is restarted: runs, states and history are as before (they are Core's files). The output of an earlier `resume` is gone, as described.
10. The node: a workflow with ModularCharacter Review Gate fails with the Korean message for an unapproved run and passes the folder on for an approved one; after an approval is withdrawn it fails again without the input having changed.
11. From another computer (ComfyUI started with `--listen`), every route answers `403` while `allow_remote` is off.

The nodes of section 6 (set `input_roots` first):

12. The links: a `source` output connects to a `source` input and to nothing else, a `run` output to a `run` input; neither shows as a field to type in.
13. Load Character with a file under an input root passes; with a path elsewhere, with `..`, and with a link that leads out, the workflow fails with the Korean sentence about `input_roots`. With `input_roots` empty every path fails.
14. Asset Info on a file never inspected starts Blender once and returns the summary; queued again (and after a restart of ComfyUI) it returns the same without starting Blender. Whether its text shows on the node without a text preview node connected. Without a Blender configured it fails with "Blender를 찾지 못했습니다".
15. Prepare Character on a character that needs review: the node ends without an error, its `state` is `review_required`, and the Review Gate after it fails the workflow with the message that points to the panel. The progress bar on the node moves by stage while the run goes.
16. After approving in the panel, queueing the same workflow again: Prepare Character is not run again (answered from the cache), the gate passes, Continue Run starts `resume`, and at the end Export Info shows the export folder and `validated`. With a character that stops a second time at validation, Export Info fails with the sentence that says the run is not completed, and the second round ends in the export.
17. The stop button while Prepare Character or Continue Run works: ComfyUI reports an interrupted execution (not an error), no `python` or Blender process of the run is left (Task Manager), the panel shows the run as "중단됨" (on Windows), and queueing again goes on.
18. The same workflow queued in two browser tabs at once: the second fails with "같은 실행이 이미 진행 중", and the first is not disturbed. The same while the panel's "이어서 실행" works.
19. A character that fails (for one, a single mesh without labels): the node fails with the stage and its findings; queued again after nothing changed, it runs again and fails again (it was not cached).
20. Save the six nodes as a workflow and load it again; if the fields come back in place, add it as `example_workflows/character_preparation.json` and check that it shows under the template browser.

Stopping, the monitor and the reading nodes (section 7):

21. While Prepare Character works, the panel shows the run as "실행 중" with the stage it is at; the stage list moves on as stages begin (asked every three seconds), the current one in bold; under it the last lines the node's process printed.
22. "다음 단계 전에 중지" with a reviewer name: the panel says that the stop was asked and by whom, the button is then disabled; the stage that is going finishes (Blender is not ended: watch Task Manager); the node then fails with the sentence about "취소됨", ComfyUI reports an error and not an interrupted execution, and no marker and no `stop-request.json` are left in the run folder. The panel shows the run as "취소됨" with who asked, and offers "이어서 실행". Without a name the button sends nothing and says so.
23. Queueing the workflow again after that: Prepare Character runs again (it failed, so nothing was cached) and the run goes on from what was finished. The same with "이어서 실행" in the panel.
24. ComfyUI's own stop button while a stage works, for comparison: the process is ended at once, ComfyUI reports an interrupted execution, and the panel shows "중단됨", not "취소됨".
25. A run started in a terminal, seen in the panel while it goes: the stage list moves, the stop button works, and the panel says that it has no output of a process it did not start.
26. A run whose marker was written on another computer (a shared output folder): the stop button is disabled and the panel says why.
27. A request that was rejected, and one sent back for changes: the comment stands first in its card with the three sentences on what can be done, and the three buttons are still there.
28. View Report connected to the `run` output of Prepare Character or the gate: its text shows stages, findings and next steps; whether the text shows on the node without a text preview node. Validation Result on a run that stopped at validation: every check with its status, the findings, the names of the pictures, and after an approval in the panel (queue again) the approval.
29. Every state once in the panel (`running`, `review_required`, `approved`, `rejected`, `changes_requested`, `failed`, `cancelled`, `interrupted`, `stale`, `completed`): the label and the sentence under it fit what the run really is.

### What ComfyUI offers, as far as verified

Read on 2026-12-24. The documentation pages do not say which ComfyUI version they describe. Nothing here was tried against a running ComfyUI. The rows the extension uses were read again when its code was written; the V3, bottom panel, `ExecutionBlocker`, publishing, standards, ComfyUI-Manager and dependency rows are from the audit before it, the same day. The rows from "A custom data type" on are for the nodes of section 6, read the same day. Section 7 relies on no ComfyUI API beyond these: its route is added like the others, its nodes are declared like the others, and the panel's new parts are drawn into the same sidebar element and call `api.fetchApi` as before. Section 8 adds two things read of ComfyUI, both for display only: `comfyui_version.__version__` and `comfy.cli_args.args` (the rows on `cli_args.py` and `server.py` below, read on 2026-12-24).

| Fact | Used for | Source |
|---|---|---|
| ComfyUI scans `custom_nodes` for Python modules at start; `__init__.py` is executed on import; a module that exports `NODE_CLASS_MAPPINGS` is a custom node; `NODE_DISPLAY_NAME_MAPPINGS` is optional; `WEB_DIRECTORY` names the folder of JavaScript files; a module with an error is reported as failed and ComfyUI goes on | `__init__.py` | https://docs.comfy.org/custom-nodes/backend/lifecycle |
| A node class has `INPUT_TYPES`, `RETURN_TYPES`, `RETURN_NAMES`, `FUNCTION`, `CATEGORY`, and `OUTPUT_NODE = True` for an output node. `IS_CHANGED` returning `float("NaN")` makes the node run every time | the gate node | https://docs.comfy.org/custom-nodes/backend/server_overview |
| The data type `STRING` is a Python `str`; `default` is required, `multiline` is a parameter of it | the node's input | https://docs.comfy.org/custom-nodes/backend/datatypes |
| A custom node goes into `ComfyUI/custom_nodes`; ComfyUI must be restarted to see changes | install | https://docs.comfy.org/custom-nodes/walkthrough |
| Only `.js` files of the web directory are loaded by the page, all of them; other files are served at `extensions/<custom node folder>/<file>`; `import { app } from "../../scripts/app.js"`; `app.registerExtension({name, setup, ...})` | the panel, `texts.ko.json` | https://docs.comfy.org/custom-nodes/js/javascript_overview |
| A sidebar tab: `app.extensionManager.registerSidebarTab({id, icon, title, tooltip?, type: "custom", render(el)})`; `render` is given the element to fill, and the page's example returns a function from it to clean up. Icons are Lucide classes (`icon-[lucide--<name>]`), only those the frontend already uses being sure to show; `pi pi-*` still shows and is being phased out | the panel | https://docs.comfy.org/custom-nodes/js/javascript_sidebar_tabs |
| A custom node adds HTTP routes with `routes = PromptServer.instance.routes` and `@routes.post(path)` / `@routes.get(path)` on an `async def f(request)` that returns `web.json_response(...)` (aiohttp), at import; the page calls them with `import { api } from "../../scripts/api.js"` and `api.fetchApi(path, {method, body})` | `register`, the panel | https://docs.comfy.org/development/comfyui-server/comms_routes |
| `PromptServer.instance.routes` is an aiohttp `RouteTableDef`; every route of it is added a second time under `/api`; custom nodes' web directories are served under `/extensions/<name>`; without `--enable-cors-header` a middleware answers `403` to `Sec-Fetch-Site: cross-site` and to a loopback `Host` whose `Origin` differs; with it, the allowed headers are `Content-Type, Authorization` | the security model | ComfyUI's source, `server.py` on the `master` branch: https://github.com/comfyanonymous/ComfyUI/blob/master/server.py |
| An aiohttp request has `transport.get_extra_info("peername")` (the socket's peer), `headers`, `query`, `content_type`, `content_length`, `text()`; `web.json_response(data, status=, headers=)`; `web.FileResponse(path=, headers=)` | `call_of`, `register` | https://docs.aiohttp.org/en/stable/web_reference.html |
| `execution_error` is sent "when an error occurs during execution" | the gate fails a workflow by raising | https://docs.comfy.org/development/comfyui-server/comms_messages |
| A newer "V3" schema exists (`comfy_api`, `comfy_entrypoint()`, `io.ComfyNode`, `define_schema`); "more changes will be made to it without warning". The node here uses the first schema | – | https://docs.comfy.org/custom-nodes/v3_migration |
| A bottom panel tab: `bottomPanelTabs` in `registerExtension`. Commands, menu entries, settings, toasts and dialogs have documented APIs. None is used yet | – | https://docs.comfy.org/custom-nodes/js/javascript_bottom_panel_tabs and the pages beside it |
| The server sends a message with `PromptServer.instance.send_sync(type, data)`; the page listens with `api.addEventListener`. Not used: the panel asks again every three seconds while something goes | – | https://docs.comfy.org/development/comfyui-server/comms_messages |
| `ExecutionBlocker` keeps downstream nodes from running; it does not wait. `POST /interrupt` stops a workflow; it does not pause it | – | https://docs.comfy.org/custom-nodes/backend/lazy_evaluation , https://docs.comfy.org/development/comfyui-server/comms_routes |
| Registry packaging: a `pyproject.toml` with `[project] name` (no "ComfyUI" in it), `version` (X.Y.Z), `license` as `{ file = ... }` or `{ text = ... }`, `[project.urls] Repository` (required), `[tool.comfy] PublisherId` (required) and optional `DisplayName`, `Icon`, `Banner`, `requires-comfyui`, `includes`; frontend compatibility as a dependency on `comfyui-frontend-package`; `comfy node publish` | packaging, below | https://docs.comfy.org/registry/specifications , https://docs.comfy.org/registry/publishing |
| The registry does not permit installing packages at run time through subprocess calls, nor `eval`/`exec` | packaging | https://docs.comfy.org/registry/standards |
| Publishing: a publisher is made at registry.comfy.org, its ID "cannot be changed later"; `comfy node init` writes a `pyproject.toml`; `comfy node publish` asks for an API key; a `.comfyignore` at the repository root leaves files out of the archive. `[project] name` is "unique, immutable". Neither page says anything of a node in a subfolder of a repository | packaging, below | https://docs.comfy.org/registry/publishing , https://docs.comfy.org/registry/specifications (read again 2026-12-24) |
| ComfyUI-Manager names "the subdirectory under `custom_nodes`" after "the normalized name from the `name` field in `pyproject.toml`" and advises "Avoid relying on directory names for imports"; installing from a Git URL and by pip are controlled by flags of its own that are off by default. The README does not say what removing or updating does to a folder | why the package works under any folder name; why the guide gives removal by hand only | https://github.com/Comfy-Org/ComfyUI-Manager (README, read again 2026-12-24) |
| `comfy/cli_args.py` defines `--listen` (`type=str, default="127.0.0.1", nargs="?", const="0.0.0.0,::"`; several addresses separated by commas) and `--port` (`type=int, default=8188`), and `args = parser.parse_args()`; nothing in that file changes `args.listen` afterwards | the listen address in the setup check | https://github.com/comfyanonymous/ComfyUI/blob/master/comfy/cli_args.py |
| `server.py` has `from comfyui_version import __version__` and `from comfy.cli_args import args`, and `server.py` lies in ComfyUI's top folder. `GET /system_stats` answers `system.comfyui_version` among others (`required_frontend_version` is the version ComfyUI asks for, not the one installed) | ComfyUI's version in the setup check; why no frontend version is shown | https://github.com/comfyanonymous/ComfyUI/blob/master/server.py , https://docs.comfy.org/development/comfyui-server/comms_routes |
| `PromptServer.start_multi_address` sets `self.address` and `self.port` once, to the first address that starts, under the comment "TODO: remove this". Not used: it is set after custom nodes are loaded and names one address only | – | `server.py` (same file) |
| The Windows portable build's Python is `python_embeded\python.exe`, two folders above `custom_nodes`; a custom node's requirements "must be installed in your ComfyUI environment" | the guide; why the extension has none | https://docs.comfy.org/installation/install_custom_node |
| ComfyUI-Manager installs a node's `requirements.txt` with pip and calls its `install.py`; installing from a Git URL is off by default | packaging | https://github.com/Comfy-Org/ComfyUI-Manager (README) |
| A custom node's dependencies are installed into the environment ComfyUI runs in; conflicting pins of two extensions break it | why Core is a process | https://docs.comfy.org/installation/install_custom_node , https://docs.comfy.org/installation/dependencies |
| A custom data type is a name of one's own: "a unique string in upper case"; its value "can be any python object"; the page connects only outputs and inputs of the same name; an input of it is declared with `{"forceInput": True}` so that it is a link and not a field | the two reference types | https://docs.comfy.org/custom-nodes/backend/more_on_inputs |
| `INT` has `default` (required), `min`, `max`; a list of texts in place of a type name is a dropdown (`COMBO`) whose first entry is the default; `optional` inputs may be left unconnected and are then not passed to the function, which needs defaults for them | the nodes' fields; the gate's two optional inputs | https://docs.comfy.org/custom-nodes/backend/datatypes , https://docs.comfy.org/custom-nodes/backend/server_overview |
| `IS_CHANGED` "is passed the same arguments as the main function" and its value is compared with the one of the run before. In the source it is called with constants only: `get_input_data(node["inputs"], class_def, node_id, None)` under the comment "We only want constants in IS_CHANGED", and an input that is a link is then `(None,)` | what each node's `IS_CHANGED` can answer for | https://docs.comfy.org/custom-nodes/backend/server_overview ; `execution.py` on `master`: https://github.com/comfyanonymous/ComfyUI/blob/master/execution.py |
| A node function may return `{"ui": {...}, "result": (...)}`; the `ui` parts are gathered per key as lists | the sentence for the page | `execution.py`, `get_output_from_returns` (same file) |
| `comfy.model_management` has `processing_interrupted()` (reads the flag), `throw_exception_if_processing_interrupted()` (clears it and raises) and `class InterruptProcessingException(BaseException)` | stopping a long node | https://github.com/comfyanonymous/ComfyUI/blob/master/comfy/model_management.py |
| `POST /interrupt` calls `prompt_queue.interrupt_prompt(...)`, which reaches `PromptExecutor.interrupt`, which calls `nodes.interrupt_processing()` for the run that is executing, which sets that flag (`comfy.model_management.interrupt_current_processing`) | that the stop button reaches the node | `server.py`, `execution.py`, `nodes.py` on `master` (https://github.com/comfyanonymous/ComfyUI/blob/master/nodes.py) |
| An `InterruptProcessingException` out of a node is caught apart from other exceptions and reported to the page as `execution_interrupted`; any other exception as `execution_error` with `exception_message` | interrupted is not an error; the Korean messages | `execution.py` (same file) |
| Workflows are executed by `prompt_worker`, started as a thread of its own | a node may wait for minutes | https://github.com/comfyanonymous/ComfyUI/blob/master/main.py |
| `comfy.utils.ProgressBar(total, node_id=None)` with `update_absolute(value, total=None, preview=None)` sends progress through a hook; the first update and the one that reaches the total are always sent, others at most every 0.1 s | progress by stage | https://github.com/comfyanonymous/ComfyUI/blob/master/comfy/utils.py |
| A custom node package's `.json` workflows in a folder `example_workflows` (also `workflow`, `workflows`, `example`, `examples`) are shown in the template browser under the package's name; a `.jpg` of the same name is the thumbnail | why no template yet, and where one goes | https://docs.comfy.org/custom-nodes/workflow_templates |
| The workflow file's schema, version 1.0: `version`, `state`, `nodes` required; a node has `id`, `type`, `pos`, `size`, `flags`, `order`, `mode`, `properties` and optional `inputs`, `outputs`, `widgets_values`; links are objects with `id`, `origin_id`, `origin_slot`, `target_id`, `target_slot`, `type`. Version 0.4 is named as the legacy one and not described | the same | https://docs.comfy.org/specs/workflow_json |

Relied on and **not verified**:

- That the page shows a node's `ui` text for a custom node that has no script for it. View Report and Validation Result return their text as an output too, for that reason.
- That a node which raises an ordinary exception is not answered from ComfyUI's cache when the workflow is queued again. The node for `run` fails for a cancelled run (as for a failed one) so that queueing again gives the run again; this rests on that.
- How the sidebar element behaves when the panel redraws itself every three seconds while a run goes (focus, scroll position in a long stage list). The panel keeps its own scroll position; nothing else was tried.
- That `comfy.model_management` and `comfy.utils` can be imported by a custom node while ComfyUI loads it, and what importing them costs there. The files are in ComfyUI's repository; the import was not tried. If it fails, the nodes work without interruption and progress (a run then ends by itself or at the time allowed), and nothing else is affected.
- That a `ProgressBar` made without a node ID inside a node function is shown on that node.
- How `widgets_values` of a saved workflow are matched to a node's fields, and which version of the format the frontend saves and the template browser loads. This is why no template file was written.
- That a dropdown field accepts the value the function then gets as the text chosen (`"config"`, `"none"`, ...).
- What ComfyUI does with a node that has only optional inputs and none connected (the gate without a run): the node then fails with "실행을 확인하지 못했습니다", which is the wanted end, if ComfyUI calls it at all.
- That `taskkill` is at `%SystemRoot%\System32\taskkill.exe` on every Windows the extension meets; without it the started process alone is killed and a Blender it started may go on to the end of its stage.
- The stopping of a process group on POSIX (`SIGINT`, then `SIGKILL`): written, and run only where the tests run on such a system; on the development machine (Windows) only the `taskkill` path was run.

- That a custom node can import `comfyui_version` and `comfy.cli_args` while it is loaded, and that `args.listen` there is what the server was started with in every way of starting ComfyUI (the desktop application included). Each import is tried on its own; where one fails the view says "확인되지 않음" or "확인하지 않았습니다" and nothing else is affected.
- That the path a custom node was imported by (`__file__`) goes through `custom_nodes` when the folder there is a junction or a symbolic link. The check takes ComfyUI's folder from it to warn about an output root inside ComfyUI; if the path is the link's target instead, the check says that it does not know where ComfyUI is.
- That an aiohttp request has `path`. It is only shown in the log line of a refusal, and read with a fallback to nothing.
- How the check's processes behave inside a ComfyUI that has no console window (they are started as Core's are, without a window, and what does not answer is ended with `taskkill /T /F` as the nodes do it), and that a Blender answers `--version` within 20 seconds on a first start.
- Which version of the frontend is installed. Nothing verified gives it to a custom node; the view says so and shows none.
- Whether ComfyUI-Manager or the registry can take a custom node from a subfolder of a repository, and what Manager's removal and update do to the folder (and so to a `settings.json` in it).
- That `__init__.py` may import its sibling modules relatively (`from .nodes import ...`). The pages read show `__init__.py` taking its mappings from other files of the package without showing the import line.
- That `api.fetchApi` passes on the headers it is given. The documented example gives it `method` and `body` only. If it did not, every route but the picture would answer `403`; step 4 of the checklist shows it.
- `api.apiURL(route)` for the address of a picture. Not on the pages read; the panel uses the plain path when the function is not there.
- That `render` of a sidebar tab may return a clean-up function, and when `render` is called again. The page shows it in an example and does not describe it. The panel stops its own timer before it is drawn anew.
- That a Python exception in a node function fails the workflow with its message shown to the user. The pages say that an error during execution is reported, not in which form.
- The CSS variables the panel's style refers to (`--fg-color`, `--border-color`, `--comfy-input-bg`); each has a fallback.
- Which ComfyUI and frontend versions the sidebar API needs.
- What `server.py` does in a released version: the `master` branch was read on that day, not a tag.
- Whether a node can wait for a person. Not needed: the pipeline stops by ending the run and goes on by being run again.
- Whether the registry's rule about subprocess calls concerns only package installation (as the sentence read says) or would also be held against an extension that starts the pipeline as a process.

### Packaging for the registry and ComfyUI-Manager (not done)

No registry metadata was added, nothing was published, and no publisher ID was made up. What it would take:

- A `pyproject.toml` in the extension's folder, in the format above. Its `PublisherId` is the owner's publisher account on the registry, which is not known here; a file without it would not be valid, so none was written (a test asserts that the folder has none). The repository's own `pyproject.toml` is the pipeline's and cannot serve. What the owner would have to add, as an example and **not a file of the repository**:

  ```toml
  # integrations/comfyui/modularcharacter_review/pyproject.toml -- an example, not in the repository.
  [project]
  name = "modularcharacter-review"   # unique on the registry and cannot be changed later; no "ComfyUI" in it.
                                     # ComfyUI-Manager names the folder in custom_nodes after it.
  description = "Review panel and character preparation nodes for the ModularCharacter pipeline."
  version = "0.1.0"                  # X.Y.Z; keep it equal to VERSION in version.py
  license = { file = "LICENSE" }     # a licence file inside this folder: the repository's lies two folders up
  requires-python = ">=3.10"
  dependencies = []                  # none, and it has to stay so: the extension must not touch ComfyUI's environment

  [project.urls]
  Repository = "https://github.com/devforgood/ModularCharacter"

  [tool.comfy]
  PublisherId = "<the owner's publisher ID from registry.comfy.org>"   # required; only the owner has one
  DisplayName = "ModularCharacter Review"
  ```

  Whether `comfy node publish` run in that folder publishes the folder alone was not verified.
- No `requirements.txt` and no `install.py` are needed, as the extension has no dependencies. The pipeline is not installed by it: the user installs `modularcharacter` in an environment of its own and names its Python in the settings.
- To decide first: whether the registry and ComfyUI-Manager can take a custom node from a subfolder of a repository (not verified; the alternative is a repository of its own that holds a copy of this folder), and the open question about subprocess calls above.

## 6. References and the nodes that start pipeline work (built, not yet run in ComfyUI)

**Nothing of this section has been run inside a real ComfyUI either.** Code: `pipeline.py` (the adapter) and `nodes.py`. Tests without ComfyUI: `tests/test_comfyui_character_nodes.py`; with Blender, written and **not yet run**: `tests/test_blender_comfyui_nodes.py`.

The nodes are a second way to give the commands `inspect`, `run` and `resume`. They add no rule, relax none, and contain no pipeline logic: every node builds a command line from a fixed set of options, starts Core as a process in the Python of the settings, and reads what it prints. ComfyUI's own Python environment (torch, CUDA) is not imported, configured or used by any of it.

### The two references

No mesh, image or other pipeline data goes over a link between these nodes. What goes is a **reference**: a small Python `dict` that holds only JSON values and names files on disk that Core owns. There are two, each with a ComfyUI type name of its own, so that the page connects only like to like.

**Source reference**, type `MODULARCHARACTER_SOURCE`: one asset file a person put under an input root.

```json
{"kind": "modularcharacter.source", "version": "1.0", "input_root": 0,
 "path": "sets/a/hero.fbx", "file_name": "hero.fbx",
 "sha256": "<64 hex digits>", "size": 1234567}
```

`input_root` is the number of the folder in the `input_roots` setting and `path` the way from it; there is no absolute path in the reference.

**Run reference**, type `MODULARCHARACTER_RUN`: one run under an output root.

```json
{"kind": "modularcharacter.run", "version": "1.0", "output_root": 0,
 "run_id": "run-0123456789abcdef",
 "state": "review_required", "run_status": "needs_review", "stopped_at": "plan",
 "report_sha256": "<hash of run-report.json>",
 "plan": {"path": "<asset>/assemblies/<id>/assembly-plan.json", "sha256": "<as the report records it>"},
 "inputs": [{"file_name": "hero.fbx", "sha256": "<...>"}],
 "waiting": 1}
```

`output_root` and `run_id` are the name of the run, exactly as the routes name one. Everything else is a **snapshot** taken when the reference was made: `state` is what `modularcharacter reviews` said then (the states of [section 2](#2-the-states-the-issue-suggests-and-what-stands-behind-each)), `run_status` and `stopped_at` are the report's, `report_sha256` is the hash of the report's bytes (null while a first run has no report), `plan` is where the report says the plan is with the hash it last recorded for it (null when the run made no plan), `inputs` are the report's, and `waiting` counts the requests nobody answered.

`version` is `1.0`. A reference whose first number differs is refused; a later `1.x` may add fields.

### Lifetime and staleness

A reference is a name with a hash, not a hold on anything. It keeps no file open and no file from changing, and it means something only on the machine and under the settings it was made with (the root numbers are positions in the settings' lists).

- **A source reference is stale when the file no longer has its hash.** Every node that takes one finds the file again under the same input root, hashes it, and refuses (`stale_reference`, "참조가 가리키던 파일이 바뀌었거나 없어졌습니다") when the file is gone, moved out of the roots, or changed. The pipeline would treat a changed file as another asset anyway; the node says so before anything is started.
- **A run reference's snapshot is never acted on.** Every node that takes one asks Core again by `output_root` and `run_id` and goes by that answer; it passes on a new reference as the run is at that moment. A reference that says `approved` or `completed` therefore opens no gate, starts no `resume` and shows no export by itself, whether it is old or was made up. `report_sha256` and `plan` are there so that a reader can notice that the run moved on since (`pipeline.changed_since`): the report is written anew by every `run` and `resume`, and it does not change when a person records a decision, so the hash tells "run again since" from "decided since".
- **Core's own `stale`** (the plan on disk is not the one the report describes) is one of the states, and it passes no gate and shows no export.
- When the settings change so that a number names another folder, a source reference fails its hash check or is not found, and a run reference names a run of that other root with the same ID if there is one: the same inputs and options, another report. Nothing checks for that.

### Caching: what `IS_CHANGED` returns

ComfyUI runs a node again when its inputs or the value of `IS_CHANGED` differ from the last time. It calls `IS_CHANGED` with the node's constant inputs only: an input that comes over a link is given as `None` (read in its `execution.py`). So a node can answer for the files its own fields name and not for what a reference names.

| Node | `IS_CHANGED` | Why |
|---|---|---|
| Load Character | A hash of the input root's number and the file's SHA-256; a fixed value that names the reason when the file cannot be read | The path stays the same when the file changes. Never NaN: the same file is the same value, so the nodes after it are answered from the cache |
| Asset Info | None of its own | It depends on the source alone, which Load Character answers for |
| Prepare Character (run) | A hash of the SHA-256 of the label file and of the configuration file its fields name | The source comes over a link. With unchanged files the node is not run again, and the reference it gave before is passed on, snapshot and all |
| Review Gate, Continue Run, Export Info | NaN: run every time | Their input is a link, so no hash is to be had in `IS_CHANGED`, and their answer lies in files that change while the link stays the same (a person approved; a run went on) |

What follows for a person: after approving in the panel, queueing the same workflow again does **not** give `run` a second time. Prepare Character is answered from the cache with its old reference; the gate asks Core and now passes; Continue Run gives `resume`. That is the intended path. When ComfyUI restarts, its cache is empty and Prepare Character gives `run` again, which is the same run with the same ID and goes on from the approved state just as `resume` does.

### Running again, and two at once

- **Again:** `run` with the same inputs is the same run ID; finished work whose files are unchanged is kept and approvals stay ([Run](RUN.md#running-again)). A node starting it a second time is as safe as the command line doing so.
- **The same run twice at once** (two ComfyUI queues, the panel's button, a terminal): Core's marker refuses the second. The node then **fails** with "같은 실행이 이미 진행 중이어서 시작하지 않았습니다" and Core's sentence, which names the process and the stage; it does not wait and does not retry. Nothing of the first run is touched. Told apart from a run that stopped by `--json` (`status: refused`, `reason: running`).
- **A run that failed** (`status: failed` in the report) fails the node, with the stage and its findings. It is an error and not a reference so that ComfyUI does not cache it: after the cause is fixed, queueing again gives the run again.
- **A run that stopped for review is not an error.** The node returns the reference with `review_required` (or `rejected`, `changes_requested`, or `failed` for a stop that holds something nobody can approve), and the gate after it stops the workflow.
- Runs of different inputs that share an asset are not kept apart, as on the command line ([Run](RUN.md#while-a-run-is-going)).
- Asset Info starting `inspect` while a first run of the same asset is going could write the same workspace at the same moment; nothing prevents that. Once an inspection report of the file exists, Asset Info only reads.

### Which files a node may touch

A workflow is also a file that people pass around, and the paths in it are then somebody else's. So the nodes go by the settings, not by the path:

- **Read:** an asset, a label file and a configuration file only when the file lies under one of `input_roots` **after every link is followed** (`Path.resolve`). An absolute path elsewhere, `..`, and a symbolic link or junction under a root that leads out of it are refused ("이 파일은 설정의 입력 폴더(input_roots) 아래에 있지 않아 읽지 않습니다"). A path that is not absolute is looked for under each root in turn. Without `input_roots` nothing is read. The kind of file is checked by its ending: an asset is one of Core's formats (`.fbx`, `.obj`, `.glb`, `.gltf`, `.blend`), a label file `.json`, a configuration file `.yaml` or `.yml`.
- **Not even looked at:** a path that is not under a root as it is written (with `..` worked out, no file touched) is refused before the file system is asked anything. A path in a workflow somebody else made may name another computer (`\\server\share\...` on Windows), and merely looking there would send it this user's sign-in. The gate's `run_folder` is held to the output roots the same way; before this slice it was resolved first and checked after. The price: the roots are known by their own names with links followed, so a path written through a link *to* a root is refused; write it by the root's real name, or from the root.
- **Write:** Core is always given `--output-root=<the root with that number>`, which takes the place of an `output_root` in a configuration file. A run reference names a run only as `<output root>/runs/<run ID>`, with the rules of the routes.
- **Arguments:** each value is one argument (`--name=<text>`), never part of a shell line, and there is no field for further options. `--blender` is not offered; the Blender is the one of the settings.
- **Not covered:** a configuration file is read by Core as it reads any, and can itself name a Blender executable and other files; whoever can put a file under an input root can do that. `resume` reads the paths the report recorded, so a run that was started on the command line from files outside the input roots can be continued by Continue Run once a person approved it, as it can from the panel. The original asset is only ever read: Core works on copies in its workspace.

### The nodes

Category `ModularCharacter`. Names in ComfyUI are Korean with the English in brackets (`web/texts.ko.json`). Every failure is a Korean sentence for its reason followed by the adapter's or Core's own English sentence.

| Node (class) | In | Out | Does |
|---|---|---|---|
| **Load Character** (`ModularCharacterLoadCharacter`) | `path` (text) | `source` (source reference), `sha256` | Finds the file under an input root, hashes it. Starts nothing, writes nothing |
| **Asset Info** (`ModularCharacterAssetInfo`) | `source`; `output_root` (number, default 0) | `summary` (JSON text), `report_json` (the whole inspection report), `workspace` (folder), `source` | Core's `inspect`. See below |
| **Prepare Character (run)** (`ModularCharacterPrepareCharacter`) | `source`; `output_root`; `name`; `mode` (`config`, `objects`, `materials`); `segmentation` (`none`, `labels`, `shell-labels`, `words`) with `segmentation_file`; `config_file` | `run` (run reference), `state`, `run_folder` | Core's `run --json` for the one source, waited for |
| **Review Gate** (`ModularCharacterReviewGate`) | `run` and/or `run_folder` | `run_folder`, `run` | [Above](#the-node-modularcharacter-review-gate) |
| **Continue Run** (`ModularCharacterContinueRun`) | `run` | `run`, `state`, `run_folder` | Core's `resume --json` when Core says the run is `approved`; passes a `completed` run on without starting anything; fails for every other state |
| **Export Info** (`ModularCharacterExportInfo`) | `run` | `export_folder`, `summary` (JSON text), `validated` (true/false), `run` | Reads `export.json` of a completed run. Exports nothing |

**Asset Info.** `inspect` writes `inspection.json`, the character record, the skeleton profiles and the manifest into the asset's workspace `<output root>/asset-<first 16 digits of the hash>` and prints two lines (`Asset <ID>: <n> meshes, <n> warnings.` and `Workspace: <folder>`); it starts Blender. The node first looks for an inspection report of this very file (same SHA-256) in that workspace and, when there is one, **reads it and starts nothing**: inspecting again would rewrite files of a workspace that a run and its approvals may rest on. Otherwise it gives `inspect <file> --output-root=<root>`, waits at most 900 seconds, takes the workspace from the line Core printed (only when it is a folder directly under the output root), and reads the report. `summary` holds the asset ID, the file's name, format and hash, the Blender version, the scene's counts (objects, meshes, armatures, materials), the number of images and actions, the warnings, and where the report is with its hash; `report_json` is the report as Core wrote it. Before starting, the node checks that a Blender would be found (`blender` in the settings, or `BLENDER_BIN`, or `blender` on `PATH`, as Core looks for it) and fails with "Blender를 찾지 못했습니다" when not. Any other failure of `inspect` is passed on with its last line.

**Prepare Character (run).** The options are those `run` has and that this slice chose: `--name`, `--mode`, one of `--segment-labels`, `--segment-shell-labels`, `--segment-words` with its file, `--config`, and always `--output-root` and `--json`. One source per node; `run` with several assets, `--refine-material`, `--anchors`, `--part` and `--blender` are not offered. The node waits for the run to end, however long it takes up to `run_timeout_seconds`. It returns a reference when the run completed or stopped for review, and fails when the run failed, is going already, could not be given (a missing file, a bad configuration), or Blender was not found (`reason: blender_not_found` of `--json`). `run` never relaxes the pose requirement and never exports an unvalidated plan ([Run](RUN.md#what-it-never-does)); the node has no field that could ask it to.

**Continue Run** gives `resume` inside the node and waits, and does not use the `ResumeJobs` of the routes. A node has to hand the next node the run as it is after going on, so the workflow must wait for the end; `ResumeJobs` returns at once, keeps its state for the panel to ask about, and cannot stop a process, while a node must end its process when ComfyUI interrupts. The two do not get in each other's way: a `resume` started from the panel holds Core's marker, and the node's is then refused as "already going" (and the other way round). It goes on only when Core says `approved` at that moment. It does not continue an `interrupted` run: after an interruption the node that was interrupted has no cached result and gives its command again when the workflow is queued, and Core replaces the dead marker. A `resume` that stops again at the next review is not an error: the reference says `review_required`.

**Export Info** shows a completed run's export and is no exporter: `run` already exported. It requires that Core says `completed` now, that the report records an `export` stage that passed, and that `export.json` lies under the output root and still has the hash the report recorded for it; otherwise it fails ("완료되지 않아 보여 줄 내보내기가 없습니다", or "내보내기 파일이 실행 보고서에 기록된 것과 다릅니다" for a manifest that changed or was replaced by another export). `summary` holds the export folder, the manifest's path and hash, name, assembly ID, when it was exported, **`validated`** and `validation_result`, `experimental_override`, the approvals the plan rested on (`approvals_used`, `validation_approvals`), the manifest's warnings, the combined and the review file, the part files with their category, the number of textures, and `missing_files` (files the manifest names that are not in the folder). Only `export.json` is hashed; the other files are checked for being there. `validated` is false for an export that rests on a person's approval of a validation check, and the node says so in its text.

Asset Info, Prepare Character, Continue Run and Export Info also return a sentence for the page (`{"ui": {"text": [...]}, "result": (...)}`). Whether ComfyUI's page shows that text on a custom node without a script of its own was not verified; the same information is in the text outputs, which a text preview node shows.

### A long command: waiting, progress, interruption

`inspect`, `run` and `resume` take seconds to many minutes. The node function waits for the process, as a node function does for its work; ComfyUI executes workflows in a thread of its own (`prompt_worker` in its `main.py`), not in the server's loop. `pipeline.run_long`:

- starts the process in a group of its own, reads standard output (the JSON) and keeps the last 200 lines of standard error;
- asks every quarter of a second whether ComfyUI was told to interrupt (`comfy.model_management.processing_interrupted()`, which is what the page's stop button and `POST /interrupt` set);
- every two seconds looks at Core's marker `running.json` for the stage the run is at and sends ComfyUI a progress value (`comfy.utils.ProgressBar(7).update_absolute(<stages behind>, 7)`), one step per stage of `run`. There is no progress within a stage, and none for `inspect`. For `run` the folder is not known before the run ends; it is found as the run whose marker names the process the node started, as `pid` or as `parent_pid` (marker 1.1: a virtual environment's `python.exe` on Windows starts the interpreter as its child). A marker of any other process is never taken for it;
- **when interrupted, ends the process and every process it started**, Blender included, and then raises ComfyUI's own interruption (`throw_exception_if_processing_interrupted()`), so that ComfyUI reports an interrupted execution and not an error. On POSIX the group is sent what Ctrl-C sends, so Core removes its marker, and is killed if it has not ended after ten seconds. On Windows a process without this console cannot be sent that; the tree is killed (`taskkill /PID <pid> /T /F`), and **Core's marker stays behind**. The extension does not delete it: it is Core's file, and Core reads it as the state `interrupted` and replaces it at the next `run` or `resume` ([Run](RUN.md#while-a-run-is-going)). The node writes to ComfyUI's log which run was left so, when it found that out;
- ends the process the same way after the time allowed, and fails with "정해진 시간 안에 끝나지 않아 프로세스를 끝냈습니다".

An interrupted or timed-out run leaves what its finished stages wrote; nothing is rolled back, as with a run stopped on the command line. No report says that it was stopped: this is `interrupted`, not `cancelled`. The stop that leaves a report is another one, asked for in the panel ([section 7](#stop-after-this-stage-and-interrupt-are-two-things)).

### The workflow, and why there is no template file

Character Preparation, in the order of the links:

1. **Load Character** (`path`) → `source`
2. **Asset Info** (`source`) → shows the inspection; passes `source` on
3. **Prepare Character (run)** (`source`, options) → `run`
4. **Review Gate** (`run`) → `run`, or stops the workflow with the Korean message that points to the review panel
5. **Continue Run** (`run`) → `run`
6. **Export Info** (`run`) → the export folder and what its manifest says

Queued the first time on a character that needs review, it stops at 4. A person reviews in the panel and queues it again: 1 to 3 are answered from the cache, 4 passes, 5 gives `resume`. If the run stops again at validation, 5 returns `review_required` and 6 fails with the sentence that says so; after the next review and queue, 4 passes again and 5 goes on to the export. Leaving the gate out gains nothing: Continue Run goes on only for a run Core calls `approved`, and Export Info shows only one Core calls `completed`.

No template file was added. Where a custom node's templates are picked up is documented (an `example_workflows` folder of `.json` files, shown in the template browser), and so is a schema of the workflow file. But the schema on that page is of version 1.0, while the page says nothing of how `widgets_values` are matched to a node's fields, and no ComfyUI was at hand to save a workflow or load one. A file written by hand that the template browser then offers and cannot load, or loads with its fields shifted, would present something untried as ready. The first person who goes through the checklist can save the six nodes as `example_workflows/character_preparation.json`.

### Decisions an owner can overrule

- A failed run fails the node (so that it is not cached) where a run that waits for review returns a reference.
- Prepare Character is not run again while its inputs are unchanged; going on after an approval is Continue Run's.
- Continue Run goes on for `approved` only, not for `interrupted`, and waits inside the node.
- Asset Info reads an existing inspection report of the same file and does not inspect again; it writes into the asset's real workspace when it does inspect.
- Inputs only under `input_roots`, with no default: after an update the nodes read nothing until the setting is made. Label and configuration files are held to the same roots as assets.
- One source per run node; no material refinement and no `--blender` from a node.
- The interrupt on Windows kills the process tree and leaves Core's marker. The gentler stop is the panel's ([section 7](#7-stopping-a-run-the-processing-monitor-and-the-nodes-that-only-read-built-not-yet-run-in-comfyui)); ComfyUI's interruption was not changed to use it.
- `run_timeout_seconds` defaults to two hours.
- The type names `MODULARCHARACTER_SOURCE` and `MODULARCHARACTER_RUN`, the node class names, and the shape of the references.
- Core gained `--json` for `run` and `resume` and `parent_pid` in the marker (1.1) for this.

## 7. Stopping a run, the processing monitor and the nodes that only read (built, not yet run in ComfyUI)

The third slice. It added to Core what `cancelled` rests on ([Run](RUN.md#stopping-a-run-stop)), and to the extension a route and a button that ask for it, a view of how far a run is, two nodes that read a run, and words for a request that was answered with a "no". It relies on no ComfyUI API the first two slices did not already use. None of it has been seen in a real ComfyUI.

### "Stop after this stage" and "interrupt" are two things

| | "다음 단계 전에 중지" in the panel (`POST /stop`, Core's `stop`) | ComfyUI's stop button (`POST /interrupt`) on a node that waits for a run |
|---|---|---|
| What happens | A file `stop-request.json` is written beside the marker. The run reads it before it begins its next stage, and ends itself | The node ends the process and everything it started, Blender included ([section 6](#a-long-command-waiting-progress-interruption)) |
| The stage that is going | Finishes, however long it takes. Nothing is ended | Is cut off |
| Works for | Any run that is going on this computer, whoever started it: a node, the panel's "이어서 실행", a terminal | Only a run a node of the workflow that is executing started |
| What is left | A run report with `status: cancelled`, `stopped_at` the stage that was not begun, and who asked and when. No marker, no request file | On Windows the marker, and no report of this run. On POSIX no marker (Core is sent what Ctrl-C sends) and no report |
| State afterwards | `cancelled` ("취소됨") | `interrupted` ("중단됨") on Windows; on POSIX whatever the report of the run before says |
| What the node reports | An error with the sentence about "취소됨" | ComfyUI's interrupted execution |
| Going on | `resume`, the panel's "이어서 실행", or queueing the workflow again | The same |

The route does what the decision route does before anything else: the same guard (loopback, `Host`, `Origin`, the header, JSON), the run's folder found under an output root by its ID, and a reviewer name, which Core records as who asked. Then it calls `python -m modularcharacter stop <run folder> --by=<name>` and passes Core's answer on. Core decides everything:

- It refuses unless the marker names a process that lives on this computer: `not_running` (no marker), `interrupted` (the process is gone; there is nothing to ask), `cannot_check` (the marker is of another host or unreadable). A request left for a run that is not there could otherwise stop the next one.
- The request is bound to the marker it was written for (process, host, start time). A run takes only a request bound to its own marker, and a new run removes one that is not.
- A second request while one stands changes nothing and answers `already_requested`; the first asker stays the one recorded.
- A request that arrives while the last stage is going stops nothing. The run completes (or stops for its own reasons) and its report records the request with `honoured: false`; the panel says that it came too late.

The button shows only for the state `running`, is disabled once a request stands and when the marker's process cannot be checked from here, and sends nothing without a reviewer name. The stop asks for no confirmation: it destroys nothing and the run can be given again.

A node whose run was cancelled **fails**, with `run_cancelled` ("사람의 요청으로 실행이 취소되었습니다…"), as it does for a failed run and for the same reason: a node that returned a reference would be answered from ComfyUI's cache when the workflow is queued again, and the run would never go on. Continue Run still goes on for `approved` only; a cancelled run goes on through Prepare Character (or the Continue Run node that was cancelled) being executed again, or through the panel.

### The processing monitor

For the chosen run the panel shows, under the state and its sentence, a block "진행 상황". Everything in it is something Core recorded or a process of this ComfyUI printed; nothing is estimated.

| Shown | From | Limits |
|---|---|---|
| While `running`: the stage, when it began, when the run began, the process | `running.json` (`stage`, `updated_at`, `started_at`, `pid`) through `reviews` | Renewed every three seconds while the run goes |
| While `running`: every stage with "통과", "진행 중", "대기" and so on, the current one marked | The marker's `stages` (marker 1.2), written as each stage begins | Changes only when a stage begins: a stage that just ended shows as going until the next begins. **No progress within a stage** and no estimate of time left. A marker of an older pipeline has no list; the panel then shows the last report's stages and says that they are of the run before |
| Otherwise: every stage of the last report with its status, seconds and findings; when the report was written | `stages`, `finished_at` of `reviews` 1.2 | A stage that was not reached says "실행 안 됨" |
| That a stop was asked, by whom and when; or that the run was stopped by it; or that it came too late | `running.stop_request` while going, the report's `stop_request` after | – |
| The last lines the process printed | For a `resume` started in the panel: the `job` the route keeps. For a process a node started: the lines the node keeps (`node` of `GET /reviews`) | In memory only, of this ComfyUI since it started, at most 200 lines. A node's lines are known to the panel from the node's first look at the marker (two seconds in) and for `run` only once the run has a marker. For a run started in a terminal there are none, and the panel says so |

The states and what the panel says of each, one sentence on what it is and what the person can do (`state_help` in `web/texts.ko.json`):

| State | Label | The person can |
|---|---|---|
| `running` | 실행 중 | wait, or ask it to stop before the next stage. Requests are not shown and not decided |
| `review_required` | 검토 필요 | look at the requests and record a decision for each |
| `approved` | 승인됨 | press "이어서 실행": nothing went on by itself |
| `rejected` | 거절됨 | change inputs, labels or configuration and run anew, or look again and approve the same files |
| `changes_requested` | 수정 요청됨 | the same, as the comment asks |
| `failed` | 실패 | read the stage's findings, fix the input or the environment, run again. No approval gets past it |
| `cancelled` | 취소됨 | press "이어서 실행" to give the same run again |
| `interrupted` | 중단됨 | the same. Why it ended is not recorded |
| `stale` | 낡음 | run again with the same input; nothing can be decided on this report |
| `completed` | 완료 | nothing |

`queued` is not among them: there is no queue. A run Core cannot read shows as "읽을 수 없음" with Core's reason.

### A "no" made visible

`rejected` and `changes_requested` still start nothing, repair nothing and delete nothing. The owner's rule stands that only a person's approval of unchanged files lets a result through, and there is no recorded way yet to say what a re-run after a "no" should change. What changed is that the "no" can no longer be overlooked:

- `reviews` 1.2 gives each such request `held_back` (the decision that holds it back now, with reviewer, time and comment) and `next_steps` (the comment first, then what a person can do).
- The panel shows, at the top of such a request's card, "거절됨 · who · when" or "수정 요청됨 · …", the comment (or "(의견 없음)"), and three sentences under "할 수 있는 일": that the decision is a record and the pipeline did nothing for it; that changed inputs, labels or configuration are given with `run`, and with changed inputs or labels are a new run with reviews of its own; that the same files can still be approved while they are unchanged. The three buttons stay.
- The Validation Result node shows the same for a validation check.

The Korean sentences are the panel's own (`held` in `web/texts.ko.json`); Core's `next_steps` are English and are for the command line and for programs.

### The nodes that only read

| Node (class) | In | Out | Does |
|---|---|---|---|
| **View Report** (`ModularCharacterViewReport`, "실행 보고서 보기") | `run` | `text`, `json`, `run` | Shows where the run stands and its stages |
| **Validation Result** (`ModularCharacterValidationResult`, "검증 결과 보기") | `run` | `text`, `json`, `run` | Shows what validation said, check by check |

Both call Core's `reviews` for the run of the reference and nothing else: no Blender, no long command, no file read by the extension itself and none written. Both are executed every time the workflow is queued (`IS_CHANGED` gives NaN), because what they show changes without their input changing; the reference they pass on carries the state as it is at that moment. They never fail because of the state the run is in: a run that is going, stale, failed or cancelled is exactly what one wants to look at. They fail for a reference that is not one, a run folder that is gone or outside the output roots, and a pipeline whose `reviews` is older than 1.2 (`core_outdated`: it lacks the fields they show).

**View Report.** `text` is Korean lines: the run and its state with the sentence for it, when the report was written, each stage with its status, seconds and findings, Core's next steps, a stop request if there was one, and while the run is going the marker's stage list with a line saying that the report below it is of the run before. `json` holds the same as an object (`run_id`, `state`, `run_status`, `stopped_at`, `report`, `finished_at`, `stale`, `stages`, `next_steps`, `stop_request`, `running`). It does not show the files a stage wrote.

**Validation Result.** `json` holds `result` (`passed`, `needs_review`, `failed`, or null when there is no validation to show: the run did not come that far, is going, or its report is stale) and `checks`: for every check its `result`, and for one that did not pass its `state` as a review request, `findings`, `approvable` with the `refusal` when not, `pictures_required`, the `approval` that stands, `held_back`, and the names of the `pictures`. The node judges nothing and approves nothing; the pictures themselves are in the panel.

Compare (two runs, or before and after) is not built: nothing in Core says what the two sides of a comparison are.

### Decisions an owner can overrule

- `stop` is refused unless the marker's process lives on this host. A run on another computer over a shared folder cannot be asked to stop.
- A cancelled run exits with `1` like every run that did not complete; `status` tells them apart. `stop` exits `0` when the request stands, `1` when refused.
- `--by` is required and is free text, as a reviewer name is. The first request stands; a second does not replace who asked.
- A request during the last stage stops nothing and is recorded as `honoured: false`.
- A request no run took is removed by the next run of that folder, with a line on standard error, and stops nothing.
- The marker's stage list changes only when a stage begins.
- A cancelled run fails the node that waited for it. Continue Run does not go on from `cancelled`; the panel's "이어서 실행" does.
- The words: `cancelled` is "취소됨", `interrupted` is "중단됨", the button is "다음 단계 전에 중지".
- ComfyUI's interruption still ends the process at once. It could ask for a stop first and wait; that would make the page's stop button take as long as a stage.
- `reviews` 1.2 carries the stages, the validation's checks and the sentences after a "no"; the sentences are English in Core and Korean in the panel.
- The reading nodes need `reviews` 1.2 and refuse an older pipeline instead of showing less.
- The lines of a node's process are kept in memory only and shown to whoever may call the routes.

## 8. The setup check, the settings view and refusals that say why (built, not yet run in ComfyUI)

The fourth slice. The extension has never been run in a real ComfyUI, and the first person who tries it has many places to get stuck before the first run is listed: a settings file with a backslash in it, a Python without the pipeline, a pipeline older than the extension, a Blender that is not found, ComfyUI opened by the machine's name. This slice makes each of them say what it is and what to do, in Korean, before ComfyUI is started and inside it. It adds no way to change anything. None of it has been seen in a real ComfyUI.

### The check

`setup_check.run` answers with a list of checks. Each has `id`, `status` (`ok`, `warning`, `problem`, `not_checked`), `message` (a Korean sentence from `web/texts.ko.json`, section `check`), `action` (what to do, Korean, or null) and `detail` (the words of the program that failed, as it gave them, cut at 600 characters, or null). `ok` of the whole is true when no check is a `problem`.

| Check (`id`) | Looks at | `problem` when | `warning` when |
|---|---|---|---|
| `settings_file`, `settings_keys`, `settings_variables`, `settings_values` | The file `settings.json` (or the one the variable names): there, a JSON object; keys the extension does not know; which documented variables stand in for values; values `load` could not use | No file and no variable; not JSON (with the parser's words) | Unknown keys (a typing error is likely); a value that was replaced by its default |
| `python` | `python`: set; a file (a bare name: on `PATH`); runs `-c` and prints its version within 30 seconds | Any of these is not so | – |
| `core` | `<python> -m modularcharacter versions` ([Run](RUN.md#for-a-program-versions)) with the environment and folder Core is always started with; compares `reviews_version` and `result_version` with what the extension needs (`version.NEEDS`: 1.2 and 1.1) and looks for the six commands it gives | No answer (no pipeline there); a pipeline from before `versions` (it is asked for `--version` then, and the version is shown); a lower version than needed, or a command missing; another first number (then it is the extension that is old) | – |
| `blender` | The Blender a command would use, as Core looks for it: `blender` of the settings, then `BLENDER_BIN`, then `blender` on `PATH`; that it is a file; `--version` within 20 seconds | None found; the one named is no file | It ran and printed no version. One that does not answer in time is ended and the check is `ok`, saying that the version was not learned |
| `output_roots`, `output_root.<n>` | Every entry as written: absolute (judged before the file system is asked), there, a folder, and writable, which is learned by making one empty file in it and removing it. Says the number a node names it by | None; an entry that fails; a list that holds something that is no text (as `load`, none is used then) | – |
| `output_root.<n>.in_input`, `output_root.<n>.in_comfyui` | Where an output root lies | – | Inside an input root, or the same folder; inside ComfyUI's folder |
| `input_roots`, `input_root.<n>` | The same; readable is learned by listing it | An entry that fails | None (the panel works without; the nodes read nothing) |
| `cwd`, `pythonpath` | When set: that the folders are there | `cwd` is no folder | A part of `pythonpath` is no folder |
| `allow_remote` | The setting | – | It is on, with what that means |
| `listen` | The addresses ComfyUI listens on, when ComfyUI said them | – | Not loopback **and** `allow_remote` on. Not loopback with `allow_remote` off is `ok` and says that other computers get `403` from these routes and that this computer too must open ComfyUI as `localhost` |
| `comfyui_folder`, `models` | – | – | Always `not_checked`, with the reason: where ComfyUI is cannot be known outside `custom_nodes`; the optional models (SAM 2, Grounding DINO, MediaPipe, checkpoints) are Core's configuration and are not looked at |

The answer also holds `settings` (the file read and whether it was found, the names of the documented variables that are set, the roots as written, `python`, `pythonpath`, the Blender found and where it was said, `cwd`, `run_timeout_seconds`, `allow_remote`), `versions` (the extension's, what it needs, the Python's, Core's and its interfaces, Blender's, ComfyUI's) and `comfyui` (its folder, `listen`, `port`). No value of the environment is shown beyond the names of this package's variables and the Blender path a variable named.

What it does to the machine, all of it: it starts the Python of the settings twice (three times for a pipeline without `versions`) and the Blender found once, and ends what does not answer in time together with what that started; it makes and removes one empty file per output root; it lists each input root. A test checks that nothing is left in the folders.

**It is not a way to ask about a path.** Nothing of a request reaches the check: the route has no parameter, and the check examines only what the settings file and the documented variables name. Whoever can edit that file can already make the extension use the paths. The settings are never written through a route; the view is read-only and a person edits the file.

ComfyUI's folder is taken from where the package was imported (`.../custom_nodes/<folder>`), not from an API of ComfyUI. What ComfyUI says of itself is read in `__init__.py`, each part on its own and only when it can be imported: `comfyui_version.__version__` and `comfy.cli_args.args.listen` and `.port` (both read in ComfyUI's source; that a custom node can import them was not tried).

### The route `GET /check` and the settings view

The route is guarded like every reading route (loopback, `Host`, `Origin`, the header) and runs one check at a time; calls that wait while one works are answered together by the next one, so that many at once start the programs twice at most. A call that comes after a check has ended is always a new check. The panel asks for it only when the view is opened or "다시 점검" is pressed, since it starts processes.

#### The settings view

"설정 점검" in the panel's head. It shows, from the route's answer: the steps of a first setup while nothing is configured (copy `settings.example.json` to `settings.json`, which keys, how to write a path, and that no restart is needed); the checks with their status, sentence, what to do and the program's words; the settings in effect; the versions; and "다시 점검". It has no field: nothing can be changed from it.

- **The panel opens on it by itself, once**, when the routes answer that no output root or no Python is set. After that the person chooses.
- **Settings are read on every request.** The view says so: after editing the file, "다시 점검" is enough. A restart is needed only for a changed environment variable and for changed files of the extension.
- The frontend's version is not shown: nothing verified gives a custom node the version that is installed, and the view says that.
- Runs that cannot be read because the pipeline cannot be called (`core_unavailable`, `not_configured`) get one sentence above the list, in place of the same word on every row.

### A refusal says which rule

A `403` of the routes now carries `detail`: `peer` (the request came from another computer), `host` (ComfyUI was not opened as `localhost` or a loopback address), `origin`, `site` (a foreign page), `header` (the custom header is missing), `content_type` (a `POST` that is not JSON). The panel has a Korean sentence for each that says what to change; `peer` and `host` are what a person can fix, `header` and `content_type` mean that the frontend changed the request and are to be reported.

What a refusal tells a caller was decided so: only the name of the rule, which is something the caller did itself (where it called from, which headers it sent). No address, path or setting of this machine is in the reply; a test looks for them. That `allow_remote` is off can be read from a `peer` or `host` refusal, as it could from the English message before; it is the default and no secret.

An answer that is not the package's JSON is told from its status: `403` is ComfyUI's own refusal (its check of `Origin` and `Sec-Fetch-Site`), `404` or `405` means that the routes are not there (the extension's Python was not loaded, or ComfyUI was not restarted after an update), `5xx` an error in the server. Each has a sentence that names where to look.

Every refusal is written to the log (`logging`, level WARNING, the logger of `routes.py`) as one line: method, path, the rule, the peer, `Host`, `Origin`, `Sec-Fetch-Site` and the content type, each cut at 80 characters and written with `repr`, so that a header cannot add a line of its own. At most five lines in a minute; what was left out is counted and said with the next line. A page that keeps asking cannot fill the log.

### The check from a terminal: `check.py`

```powershell
python check.py                  # the settings.json beside it
python check.py <settings.json>  # another file
python check.py --json           # the route's object, in ASCII
```

In the extension's folder, with any Python from 3.10 on (the pipeline's, ComfyUI's, the system's): the script imports the folder it lies in as a package, whatever the folder is called, and uses the standard library only. It prints the checks in Korean, each with what to do and the program's words under it, and exits `0` when no check is a problem, `1` when one is, `2` for a command line it cannot read. What only ComfyUI knows (the listen address, its version) is `not_checked` there.

`python -m` was not used because the package is not installed anywhere: it lies in `integrations/` and in `custom_nodes`, neither of which is on a Python's path, and a script beside the files needs nothing set up.

### Decisions an owner can overrule

- A fourth status, `warning`, beside `ok`, `problem` and `not_checked`: for what works and should be known (an output root inside ComfyUI, `allow_remote`).
- **No Blender is a `problem`**, although the panel can list and decide without one: the nodes and "이어서 실행" need it. An owner who mostly reviews may want it a `warning`. `check.py` exits `1` for it.
- No input roots is a `warning`, not a `problem`.
- The check writes one empty file into each output root and removes it. The alternative (`os.access`) says little about a folder on Windows.
- The check starts Blender for `--version`, for at most 20 seconds, and treats no answer in that time as `ok` with the version unknown.
- Needed of Core: the same first number and at least the second, for `reviews_version` and `result_version`. A pipeline whose first number is higher is refused as too new, not tried.
- `forbidden` names its rule in the reply. The alternative was the log only.
- Refusals are logged at WARNING, five a minute. Debug level would hide them from the person who has to find out why a panel is refused.
- The panel opens on the settings view by itself only once per page load.
- The view is read-only. Writing settings through a route would let whoever reaches the port choose which folders are read and written and which program is started; it was not built.
- The extension's version is `0.1.0`, in `version.py`, apart from the pipeline's.
- Core gained the command `versions` for this ([Run](RUN.md#for-a-program-versions)).

## What is not built

- A try of any of sections 5, 6, 7 and 8 in a real ComfyUI. A run of `tests/test_blender_comfyui_nodes.py` and of the two tests about `stop` in `tests/test_blender_run.py`.
- Nodes for single steps: analysis, pose, segmentation, textures and materials, rigging, assembly, validation or export on their own. The nodes give `inspect`, `run` and `resume` whole. A node that approves (there will be none).
- A workflow template file ([why](#the-workflow-and-why-there-is-no-template-file)).
- Several assets in one run, material refinement in a run, and a choice of Blender, from a node.
- A node that makes a run reference from a run ID or lists runs; the gate makes one from a folder.
- A start of a new run from the panel: `resume` gives an existing run again; the first `run` needs the Prepare Character node or its command line.
- A queue, and so the state `queued`. A stop within a stage: the stage that is going always finishes, and only ComfyUI's interruption or the operating system cuts one off. A stop of a run on another computer. No progress within a stage and no estimate of time: the marker names the stages and when the current one began.
- A Compare node. A node that lists runs. The files of a stage, and the pictures, in a node.
- Messages pushed from the server: the panel asks again while something goes.
- Authentication. The routes trust the computer they run on (above).
- Languages other than Korean in the panel. The sentences are in one file, `web/texts.ko.json`; choosing another is not built.
- Any effect of `rejected` or `changes_requested` besides the record, the state and the sentences shown ([section 7](#a-no-made-visible)): no re-run, no repair, nothing deleted, and no record of what a re-run should change.
- A schema file for what `reviews` and `decide` print, or for the routes. The formats are described above; `reviews_version` versions Core's.
- Registry packaging, and installation through ComfyUI-Manager. Removal and update are by hand ([guide](COMFYUI_EXTENSION_GUIDE.ko.md)).
- Changing settings from the panel: the view shows them and a person edits the file.
- A check of the optional models, of a run's own configuration file (which can name another Blender), and of the frontend's version.
- The guide in a language other than Korean.

## Next steps

Done: the interface in Core, with a Blender test of a real run through its reviews; `resume`, the marker of a run that is going, and `--json` for how `run` and `resume` ended; the first slice of the extension (panel, routes, gate node) and the second (references and the nodes that give `inspect`, `run` and `resume`), both tested without ComfyUI; and the third: `stop` and the status `cancelled` in Core, the stop route and button, the processing monitor, View Report and Validation Result, and the words after a "no", tested without ComfyUI and without Blender; and the fourth: the setup check as a route, a view and a command, refusals that name their rule, and the Korean guide, tested the same way.

1. Run `tests/test_blender_comfyui_nodes.py` and the two tests about `stop` in `tests/test_blender_run.py` with Blender, and go through [the checklist](#to-try-in-a-real-comfyui) in a real ComfyUI, starting with A1 to A10, and fix what it finds. Until then the extension is untried.
2. Decide the open points an owner can overrule: those of the first slice (the settings file's place, the routes' paths, whether reading routes may be opened wider than deciding ones, the gate passing at `approved` and not only at `completed`), [those of the nodes](#decisions-an-owner-can-overrule) and [those of stopping and the monitor](#decisions-an-owner-can-overrule-1).
3. Save the workflow of the six nodes from a real ComfyUI as the template.
4. Decide what a "no" is to lead to. Today it is a record. A re-run after `changes_requested` needs a recorded statement of what to change (labels, configuration, a threshold), and a rule for which approvals and files of the earlier run still count; neither exists.
5. Decide whether ComfyUI's interruption should first ask the run to stop and end the process only after a time, so that an interruption on Windows leaves no marker.
6. Registry packaging, once the publisher and the place of the package are decided, and once the extension has run in a real ComfyUI.
7. Only then nodes for single pipeline steps, and a Compare node once Core says what is compared.
