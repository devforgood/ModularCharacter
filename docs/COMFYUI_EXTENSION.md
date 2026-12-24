# ComfyUI Extension: the approval interface in Core and the review panel

Status: **a first slice is written and has not been run in ComfyUI.** [Issue #37](https://github.com/devforgood/ModularCharacter/issues/37) asks for a ComfyUI extension with a human approval workflow. Built: the interface in Core that a review screen calls (sections 1 to 3), and in `integrations/comfyui/modularcharacter_review/` a review panel, the routes behind it and one gate node ([section 5](#5-the-extension-the-first-slice-built-not-yet-run-in-comfyui)). The extension's Python is tested without ComfyUI and its panel script against a stand-in page; **nobody has loaded it in a real ComfyUI yet**, and until somebody goes through [the checklist](#to-try-in-a-real-comfyui) it must not be taken to work there. There are no nodes that run pipeline steps, and no registry package. [What is not built](#what-is-not-built) lists the rest.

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

| | The client that exists | The review extension (first slice) |
|---|---|---|
| Direction | The pipeline calls a ComfyUI server | ComfyUI (a person in its screen) calls the pipeline |
| Code | `src/modularcharacter/adapters/comfyui/client.py`, used by `material refine`, `face repair`, `texture-contamination inpaint` | `integrations/comfyui/modularcharacter_review/` |
| Purpose | Repainting textures: upload, queue a workflow, fetch the image | Showing a run, its review requests and pictures; recording decisions; later, nodes that start pipeline steps |
| Safety rule | Refuses a server that is not on this machine unless `--allow-remote-comfyui` | Answers only requests from this computer and from its own page unless `allow_remote` is set ([below](#who-may-call-the-routes)) |
| Needed by Core | No: without a server the repaint steps say so | No: Core and its tests never import it |

They stay separate. The client does not learn about approvals, and the extension does not go through the client.

## 5. The extension: the first slice (built, not yet run in ComfyUI)

**Nothing of this section has been run inside a real ComfyUI.** The Python side is tested without ComfyUI, with stand-ins for the request, the route table and aiohttp; the panel's script is run under Node against a stand-in page. Both are mock tests: they show that the code does what it says against what the official documentation describes, not that a ComfyUI of any version loads it. [The checklist](#to-try-in-a-real-comfyui) is what a person has to do before this can be called working.

### Where it lives and what is in it

`integrations/comfyui/modularcharacter_review/` in this repository: outside `src/`, so that the Python package does not contain it and `pip install modularcharacter` does not bring it.

| File | What it is |
|---|---|
| `__init__.py` | What ComfyUI reads: `NODE_CLASS_MAPPINGS`, `NODE_DISPLAY_NAME_MAPPINGS`, `WEB_DIRECTORY`. Its last block is the only place that imports ComfyUI (`server.PromptServer`, `aiohttp.web`) and adds the routes; without ComfyUI the package imports all the same |
| `settings.py` | The settings, from a JSON file and environment variables |
| `service.py` | The adapter: calls Core's commands as a process, names run folders, finds pictures, keeps the `resume` processes it started. Standard library only |
| `routes.py` | The routes as plain functions from a `Call` to a `Reply`, the rules of who may call (`guard`), and `register`, which wraps them for aiohttp |
| `nodes.py` | The one node, ModularCharacter Review Gate |
| `texts.py`, `web/texts.ko.json` | Every sentence a person reads, in Korean, in one file that the panel and the node both read |
| `web/review_panel.js`, `web/review_model.js` | The sidebar panel (plain ES modules, no build step) and its logic apart from the page |

The extension imports nothing of `modularcharacter`, and nothing under `src/` knows of the extension; a test reads the sources for both.

### Core is called as a command, not imported

The adapter runs `<python> -m modularcharacter reviews|decide|resume ...` with the Python named in the settings and reads the JSON it prints. It was not made to import the package because ComfyUI runs custom nodes in its own Python environment, where every extension's dependencies are installed side by side, and the pipeline needs `pydantic` and `PyYAML` (`pyproject.toml`); Core's logic is standard library only, but the commands go through `cli.py` and `config.py`, which are not. As a command the extension has no dependencies at all, it always meets the same code and rules as the command line, and a pipeline of another version only has to print the same JSON.

The price: a Python is started for every question (some tenths of a second each). The list of runs asks once per run, four at a time, and only about the 40 newest runs of each output root. The process's output is read as UTF-8 (`PYTHONIOENCODING` is set for it), and what a person typed is passed as one argument each (`--reviewer=<text>`, `--comment=<text>`), never through a shell.

### Install by hand

1. Copy or link `integrations/comfyui/modularcharacter_review` into `ComfyUI/custom_nodes/` (on Windows a junction will do: `mklink /J <ComfyUI>\custom_nodes\modularcharacter_review <repository>\integrations\comfyui\modularcharacter_review`).
2. In that folder copy `settings.example.json` to `settings.json` and fill it in. The file is not tracked by Git here.
3. Restart ComfyUI and open it in the browser as `http://127.0.0.1:8188` or `http://localhost:8188`. By another name the routes refuse the page (see below).

It installs nothing and has no `requirements.txt`: it uses the standard library and the `aiohttp` ComfyUI itself runs on.

### Settings

`settings.json` in the extension's folder, or the file the variable `MODULARCHARACTER_REVIEW_SETTINGS` names. Read anew on every request, so a change needs no restart.

| Key | Variable in its place | Meaning |
|---|---|---|
| `output_roots` | `MODULARCHARACTER_REVIEW_OUTPUT_ROOTS` (several separated as `PATH` is) | The output roots (`--output-root` of `run`) whose `runs/` folders are shown. Absolute paths of existing folders; others are left out and named in the panel. Nothing outside them is ever read or written through the extension |
| `python` | `MODULARCHARACTER_REVIEW_PYTHON` | The Python executable of the environment `modularcharacter` is installed in. Without it Core is not called and the panel says so |
| `pythonpath` | `MODULARCHARACTER_REVIEW_PYTHONPATH` | Optional: put in front of `PYTHONPATH` for those processes, for a source checkout that is not installed (`<repository>/src`) |
| `blender` | `MODULARCHARACTER_REVIEW_BLENDER` | Optional: given to `resume` as `BLENDER_BIN`. A run that recorded `--blender` uses that instead |
| `cwd` | `MODULARCHARACTER_REVIEW_CWD` | Optional: the folder the commands are started in. `resume` reads relative paths inside a configuration file from there ([Run](RUN.md#resume-the-same-run-from-its-report)) |
| `allow_remote` | `MODULARCHARACTER_REVIEW_ALLOW_REMOTE` (`1`, `true`) | Whether other computers may call the routes. `false` unless the file says exactly `true`. See below before turning it on |

The settings file was put in the extension's own folder, not in ComfyUI's user folder, because finding that folder needs a ComfyUI API (`folder_paths`) that was not verified; the variable lets it lie anywhere.

### Routes

Added to ComfyUI's server under `/modularcharacter/review` (ComfyUI also serves every route under `/api`, which is what its `api.fetchApi` calls). JSON in and out.

| Route | Does | Answers |
|---|---|---|
| `GET /runs` | Lists the runs of every output root, newest first, each with the state `reviews` gives it | `200` `{configured, settings, problems, allow_remote, roots: [{index, path, runs: [{run_id, state, run_status, stopped_at, requests, waiting, stale, problem, modified}], more, problem}]}`. A run Core cannot read has the state `unreadable` and why |
| `GET /reviews?root=<n>&run=<run ID>` | What `modularcharacter reviews` prints for that run, unchanged, and the `resume` started from here | `200` `{root, run, listing, job}` |
| `GET /picture?root=&run=&request=<request ID>&name=<picture name>` | Sends one picture of a request | The PNG, or `404` |
| `POST /decision` with `{root, run, request_id, decision, reviewer, comment, reviewed}` | Calls `modularcharacter decide`. `decision` is `approve`, `reject` or `request-changes`; `reviewed` is a list of picture names of that request. The kind is always `human` | `200` Core's `recorded` object; `409` Core's refusal with `reason` `stale_request`, `conflict`, `not_approvable` or `running`; `400` `bad_input` |
| `POST /resume` with `{root, run}` | Starts `modularcharacter resume <run>` as a process and returns at once | `202` `{status: "started", job}`; `409` `running` while the one started here before has not ended |
| `GET /resume?root=&run=` | How that process stands | `200` `{job: {state: none|running|ended, pid, started_at, ended_at, exit_code, output}}` (`output`: its last 200 lines) |

Every error is `{status, reason, message}`. Besides Core's reasons: `forbidden` (`403`), `not_found` (`404`), `not_configured` (`503`, no `python`), `core_unavailable` (`502`, the process could not be started or printed no JSON). The `message` is Core's or the adapter's English sentence; the panel shows its own Korean sentence for the `reason` and the message beneath it.

- **A run is named by the number of its output root and its ID**, never by a path. The ID must be a single name, and `<root>/runs/<ID>` must be that very folder once every link is followed: `..`, separators, absolute paths and a link or junction that leads elsewhere are refused.
- **A picture is named by request ID and name.** The route looks the name up in the listing Core gave for that request and sends the file only when it is a `.png` inside the run's `review` folder. No path from a request is read, and a listing that named a file elsewhere would not be served either.
- **`reviewed` goes the same way**: only pictures Core listed for that request can be named as looked at.
- **The adapter judges the form of a decision, not the decision.** What may be approved, what an approval binds, and whether the run is going are asked of Core each time; nothing is cached but where the listed pictures are.
- **`resume` is one at a time per run** among those started here. One started elsewhere is refused by Core through its marker: the process then ends with exit code `1` and Core's sentence is in `output`. The exit code is `resume`'s: `0` completed, `1` stopped again or refused, `2` the run could not be given again. The bookkeeping is in memory: after a restart of ComfyUI `job` is `none`, and a `resume` that is still going shows as the state `running` of the listing. Nothing stops a process; one that is going when ComfyUI is closed is not ended by this code (what the operating system then does with it was not tried).
- The handlers wait for a process, so each runs in a thread (`run_in_executor`) and ComfyUI's server loop is not held up.

### Who may call the routes

The decision route writes approvals. ComfyUI has no user identity: its server answers whoever reaches the port, and nothing was found in its documentation that authenticates a custom route. So:

- **Only this computer, by default.** The address the connection came from (the socket's peer, never a header such as `X-Forwarded-For`) must be a loopback address, or the answer is `403`. This holds for every route, reading ones included, since the listing holds paths of this machine.
- **Only addressed as this computer.** The `Host` header must be `localhost` or a loopback address. A foreign web page whose name was made to resolve to `127.0.0.1` (DNS rebinding) is thereby refused, and so is ComfyUI opened as `http://<machine name>:8188` even from the same machine.
- **Not from a foreign page.** An `Origin` header must match `Host`, and `Sec-Fetch-Site`, when the browser sends it, must be `same-origin` or `none`.
- **A header a form cannot send.** Every route but the picture needs `X-ModularCharacter-Review`; `POST` also needs the content type `application/json`. A page of another origin cannot add that header without a preflight request, and ComfyUI's own CORS option (`--enable-cors-header`) does not allow it (its allowed headers are `Content-Type, Authorization`).
- **`allow_remote: true` lifts the first two points and nothing else.** Then whoever can reach ComfyUI's port can list runs, see pictures, record approvals under any name and start `resume`. It is for a trusted network only, and the panel shows a warning while it is on.
- **The reviewer's name is free text.** It is what was typed into the panel, remembered in that browser. It is recorded as given and proves nothing about who decided; the record's kind is always `human` because a person pressed the button, which the server cannot check either.

ComfyUI adds a check of its own in front (read in its `server.py`): a request marked `cross-site`, or one to a loopback `Host` whose `Origin` differs, gets `403` unless `--enable-cors-header` is set. The rules above do not rely on it.

Not covered: another program or another user account on the same computer can call the routes like the browser does; so can anything that can run `modularcharacter decide` there. A reverse proxy in front of ComfyUI on the same machine makes every request come from loopback: behind one, the `Host` rule is what is left, and `allow_remote` should stay off.

### The panel

A sidebar tab ("ModularCharacter 검토"):

- the reviewer's name, kept in the browser's `localStorage`;
- the runs of every output root with their state and how many requests wait;
- for the chosen run its state with a sentence of explanation, the stage it stopped at, Core's `next_steps`, what `running.json` says while it is going, and why it is stale;
- for each request: subject and check, state, Core's findings, the pictures (the sheets with front, side and back, and the detail sheet) with a tick "looked at" each, the files to open in Blender as paths, the files and hashes the decision is bound to, the history of answers, a comment field and the three buttons;
- "이어서 실행" (continue the run) when the run is `approved` or `interrupted` and its report says how it was given, then the process's state and its last output, asked for every three seconds while it goes.

The panel refuses to send what Core would refuse as badly formed (no name; no comment for a "no"; no picture ticked for `pose_deformation`) and offers no button for a request that is not approvable, for a run that is going, or for a stale report. Those are conveniences: Core decides again on every call. Text from files is put on the page as text, never as markup. A decision that Core refuses is shown with the Korean sentence for its reason and Core's own message, and the list is read again.

While a run is `running` no request is shown, as Core lists none.

### The node: ModularCharacter Review Gate

One node, category `ModularCharacter`: `run_folder` (text) in, the same folder out. It asks Core for the run's reviews through the adapter and **raises an error**, which is how a ComfyUI workflow fails, unless the run's state is `approved` or `completed` and every request listed is approved. The message names the run, its state and each open request. A folder that is not a run under an output root of the settings, a Core that cannot be called, and an answer that cannot be read all keep it closed. It is asked on every execution (`IS_CHANGED` returns NaN), because the answer lies in files that change while the input stays the same.

It approves nothing, starts nothing, and there is no node that does. `approved` means that the requests are approved, not that the run went on: the gate passes a run folder, and what is in it is as far as the run came.

There are no nodes that load, analyze or export. Those belong to a later slice.

### Tests, and what kind they are

| Test | Kind | Shows |
|---|---|---|
| `tests/test_comfyui_review_extension.py`, all but the two below | Without ComfyUI. The extension's real Python, Core's real code, run folders built by hand; a stand-in for the request (`Call`, or a fake aiohttp request), for the route table and for `aiohttp.web` | Listing, decisions and their refusals, the rules of who may call, containment and traversal, pictures, the `resume` bookkeeping (with a stand-in command, and once with Core's real `resume` refusing a report), the gate, the settings |
| `test_core_is_called_as_a_command_of_the_python_in_the_settings`, `test_resume_of_a_real_report_...` | The same, but through a real process of `python -m modularcharacter` | That the command line, the encoding and the exit codes are what the adapter expects |
| `test_the_panel_s_logic_under_node`, `test_the_panel_draws_and_sends_...` (`tests/js/`) | Mock, under Node.js; skipped where Node is not installed. A stand-in `document`, `app` and `api` | That the panel script runs, draws what the routes answer, and sends what they read |
| Against a real ComfyUI | **None.** | – |

No test starts ComfyUI, loads the panel in a browser, or sends an HTTP request. `resume` was not started on a run that goes on into Blender from the extension; `tests/test_blender_run.py` does that for the command itself.

### To try in a real ComfyUI

Nobody has done these yet. Note the ComfyUI and frontend versions with the result.

1. ComfyUI starts without an import error for `modularcharacter_review`, and its log (at level INFO) has the line "ModularCharacter review: 6 routes added under /modularcharacter/review".
2. The sidebar shows the tab with an icon (the icon class `pi pi-check-square` is of a set the documentation calls phased out; if nothing shows, it is to be changed to a Lucide class the frontend has).
3. Without `settings.json` the panel says that settings are missing, and nothing else happens.
4. With the settings, the runs of an output root are listed with their states. Opened as `http://<machine name>:8188`, the panel reports that it was refused.
5. A run that waits shows its requests with findings and pictures; a picture opens large in a new tab.
6. Approve, reject and request changes each record what the same `decide` command would (compare the files), and the state changes. A rejection without a comment is not sent. `pose_deformation` cannot be approved without a picture ticked.
7. A decision after a file changed is refused as stale and the list is read again.
8. After the last approval "이어서 실행" starts `resume`; the output appears while it goes; requests disappear while the state is `running`; at the end the state is what `reviews` says.
9. ComfyUI is restarted: runs, states and history are as before (they are Core's files). The output of an earlier `resume` is gone, as described.
10. The node: a workflow with ModularCharacter Review Gate fails with the Korean message for an unapproved run and passes the folder on for an approved one; after an approval is withdrawn it fails again without the input having changed.
11. From another computer (ComfyUI started with `--listen`), every route answers `403` while `allow_remote` is off.

### What ComfyUI offers, as far as verified

Read on 2026-12-24. The documentation pages do not say which ComfyUI version they describe. Nothing here was tried against a running ComfyUI. The rows the extension uses were read again when its code was written; the V3, bottom panel, `ExecutionBlocker`, publishing, standards, ComfyUI-Manager and dependency rows are from the audit before it, the same day.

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
| ComfyUI-Manager installs a node's `requirements.txt` with pip and calls its `install.py`; installing from a Git URL is off by default | packaging | https://github.com/Comfy-Org/ComfyUI-Manager (README) |
| A custom node's dependencies are installed into the environment ComfyUI runs in; conflicting pins of two extensions break it | why Core is a process | https://docs.comfy.org/installation/install_custom_node , https://docs.comfy.org/installation/dependencies |

Relied on and **not verified**:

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

No registry metadata was added. What it would take:

- A `pyproject.toml` in the extension's folder, in the format above. Its `PublisherId` is the owner's publisher account on the registry, which is not known here; a file without it would not be valid, so none was written. The repository's own `pyproject.toml` is the pipeline's and cannot serve.
- No `requirements.txt` and no `install.py` are needed, as the extension has no dependencies. The pipeline is not installed by it: the user installs `modularcharacter` in an environment of its own and names its Python in the settings.
- To decide first: whether the registry and ComfyUI-Manager can take a custom node from a subfolder of a repository (not verified; the alternative is a repository of its own that holds a copy of this folder), and the open question about subprocess calls above.

## What is not built

- A try of any of section 5 in a real ComfyUI.
- Nodes that load, analyze, assemble or export. A node that approves (there will be none).
- A start of a new run from the panel: `resume` gives an existing run again; the first `run` still needs its command line.
- Cancelling: nothing stops a run from the panel, and Core has no record that a run was stopped on purpose. No queue. No progress within a stage: the marker names the stage and when it began.
- Messages pushed from the server: the panel asks again while something goes.
- Authentication. The routes trust the computer they run on (above).
- Languages other than Korean in the panel. The sentences are in one file, `web/texts.ko.json`; choosing another is not built.
- Any effect of `rejected` or `changes_requested` besides the record and the state shown.
- A schema file for what `reviews` and `decide` print, or for the routes. The formats are described above; `reviews_version` versions Core's.
- Registry packaging.

## Next steps

Done: the interface in Core, with a Blender test of a real run through its reviews; `resume` and the marker of a run that is going; the first slice of the extension (panel, routes, gate node), tested without ComfyUI.

1. Go through [the checklist](#to-try-in-a-real-comfyui) in a real ComfyUI and fix what it finds. Until then the extension is untried.
2. Decide the open points an owner can overrule: the settings file's place, the routes' paths, whether reading routes may be opened wider than deciding ones, the gate passing at `approved` and not only at `completed`.
3. Decide whether a run is to be stopped from the screen. That needs something Core does not have: a way to ask a run to stop between stages and a record that it was asked, which is what `cancelled` would have to rest on.
4. Registry packaging, once the publisher and the place of the package are decided.
5. Only then nodes that start pipeline steps.
