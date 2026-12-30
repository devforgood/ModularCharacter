# Run: the stages in one command

`run` takes one or more asset files from extraction to export and writes one report. It is the stages' own commands in a row, with nothing added and nothing skipped.

```powershell
python -m modularcharacter run <asset> [<asset> ...] [--name NAME] [--mode objects|materials]
python -m modularcharacter run <asset> --segment-shell-labels shell-labels.json
python -m modularcharacter run <asset> --segment-words words.json
python -m modularcharacter run <asset> --refine-material Jacket_MAT=worn_leather
python -m modularcharacter run <asset> <helmet> --anchors anchors.json
python -m modularcharacter run <asset> --body-reconstruction body-binding.json
python -m modularcharacter run <asset> <asset> --part PART_ID --part PART_ID
python -m modularcharacter run <character> <asset> --part BODY --part GARMENT --convert GARMENT=BODY
python -m modularcharacter run <character> <asset> --part BODY --part GARMENT --convert GARMENT=BODY --mapping bones.json
python -m modularcharacter resume <output_root>/runs/<run_id>
python -m modularcharacter stop <output_root>/runs/<run_id> --by "<name>"
```

- The first asset gives the target skeleton; the parts of all assets are planned against it.
- `--segment-labels FILE`, `--segment-shell-labels FILE` or `--segment-words FILE` divides the one asset into a part per label before planning, for a character whose body and clothing are one mesh object ([below](#segmentation-in-a-run)).
- `--refine-material NAME=PROFILE` (may be given several times) refines that material of the one asset with that profile before extraction ([below](#material-refinement-in-a-run)).
- `--anchors FILE` says where the parts without skin weights belong ([below](#anchors-in-a-run)).
- `--body-reconstruction FILE` binds an already-generated schema 1.1 body report and its four exact artifacts into the plan. The report and artifacts must exist before the run; the binding file is validated and included in the run identity and resume record.
- `--part PART_ID` (may be given several times) uses only these parts of the assets ([below](#choosing-parts)).
- `--convert GARMENT=BODY` (may be given several times) fits a garment of a later asset to the skeleton of the first ([below](#converting-a-garment-in-a-run)).
- `--mapping FILE` (may be given several times) says which bones answer to which, for a garment of `--convert` whose skeleton has other bones.
- `--config`, `--output-root` and `--blender` are as in the other commands.

- `resume` gives a run again from its report, with the inputs and options the report recorded ([below](#resume-the-same-run-from-its-report)).
- `stop` asks a run that is going to end before its next stage ([below](#stopping-a-run-stop)).

Exit codes of `run` and `resume`: `0` the run completed and the export was written, `1` it did not complete (it stopped for review, failed, or was cancelled because somebody asked it to stop) or was not started because the same run is going ([below](#while-a-run-is-going)), `2` bad input. The report is written when the run ended by itself: not for bad input, and not when the same run was going.

`run --json` and `resume --json` print one JSON object in place of the sentences, for a program that has to tell these apart ([below](#for-a-program-run---json-and-resume---json)).

## Body reconstruction review in a run

Prepare a JSON binding file before starting the run:

```json
{
  "workspace": "../asset-workspace",
  "report": "../asset-workspace/body-reconstruction-report.json",
  "artifacts": {
    "report": "../asset-workspace/body-reconstruction-report.json",
    "source_mesh": "../asset-workspace/source.obj",
    "candidate_mesh": "../asset-workspace/candidate.obj",
    "topology": "../asset-workspace/topology.json"
  }
}
```

The binding file follows [body-reconstruction-binding.schema.json](../schemas/body-reconstruction-binding.schema.json).
Paths are relative to the binding file unless absolute. The report must be
schema 1.1, its `source.sha256` must match the source mesh, and its `source.asset_id`
must be one of the source asset IDs in the assembly plan. The run validates
all four artifacts before it starts, adds the resolved paths and pinned hashes
to the assembly plan, and includes the hashes of the four artifacts in the run ID; where
the files lie does not count, so the same evidence in a moved folder is the same run. (Runs
made with a body reconstruction before run report 1.10 counted the paths as well: `resume`
refuses them, and giving the `run` command again makes a new run.) The binding file is
recorded for `resume`, which refuses one that changed since; changing any bound artifact
means a different run and cannot reuse the old run's approvals.

After the run, `reviews <run>` lists each `needs_review` region and
`decide <run> <request-id>` records an approval, rejection or request for
changes. The ComfyUI review panel uses the same request list. Export refuses
`failed` geometry and `needs_review` regions without a current approval.
A run whose regions still wait for that approval ends `needs_review` at `export` and
says how to record it; run again with the same inputs and it goes on. Evidence no
approval could release (failed or incomplete geometry checks, a candidate assessment
that is missing, incomplete or made with looser thresholds than 0.95 coverage and 0.75
confidence) is refused before the run starts. When a bound file changes later, `reviews`
gives the run as `stale`.

The plan of such a run is in `assemblies/<assembly_id>-body-<hash>/`, apart from the plan
of the same parts without the evidence, and approvals of validation checks, which lie
beside the plan, are given for each separately. The assembly stage gives the body part the
candidate's vertex positions ([Assembly](ASSEMBLY.md#body-candidate)) and fails when the
candidate is anything but the part with vertices moved. Validation examines the moved body,
and an approval of the regions releases its export.

This option binds a report that was generated elsewhere; it does not run the
body reconstruction assessment itself.

## Stages

| Stage | What runs | Passes when |
|---|---|---|
| `materials` | `material refine --mode parameters --material NAME=PROFILE` on the one asset; `skipped` when no material was named | the refinement completed: every named material was refined and the check of what the copy kept passed |
| `extract` | `extract` for each asset, or for the refined copy: inspection, pose classification and conversion, part extraction | every asset gave at least one part |
| `segment` | `segment --job-workspace --separate` with the given labels; `skipped` when none were given | the parts were written and kept what the source had. A segmentation that needs review does not stop the run here: the gate decides |
| `convert` | `convert --part GARMENT --target <first asset> --body BODY` for each `--convert`; `skipped` without one | each garment was converted and waits for its review, which the gate asks for at `plan`; `needs_review` when one could not be converted yet because a review it rests on is open |
| `plan` | `plan` over all workspaces, or over the segmented parts, target the first workspace | the gate accepted every part |
| `assemble` | `assemble` | Blender assembled the plan |
| `validate` | `validate` | every check passed |
| `export` | `export` | the files were written and read back |

The run stops at the first stage that does not pass. Later stages are recorded as `not_run`. A run that was asked to stop ends before the next stage it would have begun; that stage and the ones after it are `not_run` too.

## Material refinement in a run

With `--refine-material` the run first refines the named materials ([Material Refinement](MATERIAL_REFINEMENT.md)): the numbers of a profile are set on a derived copy, `asset-<source hash>/materials/refined.blend`; the source is not changed. Every stage after that works on the copy. The copy is a file of its own, so it is an asset of its own: its workspace, part IDs and approvals are not those of the source, and the report's `workspaces` names the copy's.

- The run takes one asset. Materials are named exactly (`material inspect` lists them); a name the asset does not have fails the stage and lists the names it has. Nothing is chosen from a material's name here.
- Only the numbers of a profile are set. Repainting by an image model (`--mode full`) and baking are not part of a run: a repaint always needs a person's review, and both belong to `material refine` itself.
- A refinement that is still what an earlier run wrote (same source, same profile per material, every recorded file with its recorded hash) is not made again, so the copy, its asset ID and the approvals given for its parts stay. The profile is compared by its ID, not by its content: after editing a profile file, delete `refined.blend` to refine anew.
- `material validate` is not run by the stage.
- A label file made for the source fits the copy as long as the mesh is the same, which a refinement of numbers leaves it.

## Segmentation in a run

With a label file the run divides the asset where `segment` would: the file `extract` worked on (the A-pose copy, when the pose was converted), inside that asset's job workspace, so that the parts carry its pose profile. The run takes one file: labels per face (`--segment-labels`), labels per shell (`--segment-shell-labels`, in the shell unit the file names), or words per label for local models (`--segment-words`, below). Otherwise it uses `segment`'s defaults. Cutting along the boundary, masks drawn by hand, seeds and point prompts are not offered here.

- It takes one input. Its body and clothing parts are planned against its own skeleton.
- A segmentation that needs review is recorded as such and passed on to `plan`, where the gate rejects its parts with `segmentation_needs_review` until a person has approved it. The run then names the `approve` command.
- A failed segmentation, one that wrote no parts, or a label file `segment` cannot use fails the run at this stage.
- Run again, the asset is not segmented again when the report in the workspace is of the same file, the same label or word file and the same tool version, and every part file is the one its record describes. Other labels are another run with another ID, and write a new segmentation over the old one: an approval of the old one then no longer applies.

## Anchors in a run

A part without skin weights, such as a helmet, stops the run at `plan` until a person says which bone it hangs on and where ([Assembly](ASSEMBLY.md#anchors-for-rigid-parts)). The run's next step names the parts and the skeleton the anchor file has to name. With `--anchors FILE` the file goes to `plan` as `plan --anchors` would take it, and the later stages follow the plan.

- A file that is missing or not a usable anchor file is bad input (exit code `2`), before any stage. One that is for another skeleton, or names a part the assets do not have, fails the run at `plan`: that is known only after extraction.
- One anchor is needed for every such part. A part without one still stops the run; nothing is guessed.
- The anchor file is part of the run ID: a run with anchors is another run than the one that stopped without them, and so is one with a changed file. What was extracted, and approvals of poses and segmentations, are kept.
- A file changed while the run is going fails the run at `plan`.

## Choosing parts

Without `--part` every part of every asset is planned, and one rejected part stops the run. With it only the named parts go to `plan`, as with `plan --part`; the skeleton is still that of the first asset, also when none of its parts is chosen.

- Part IDs are known once the assets are extracted. A run with several assets lists the parts of each, with category and source object, among the findings of `plan`; run again with `--part`, and nothing is extracted a second time.
- An ID the assets do not have fails the run at `plan`, and the finding lists the parts there are.
- The chosen parts belong to the run ID; the order they are given in does not. `resume` chooses the same ones.
- Choosing does not make a part fit. When a part is rejected for its skeleton, the finding names the bones that differ or how far apart they rest, and the next step gives the `--part` options of the parts that are left ([Compatibility Gate](COMPATIBILITY.md#what-a-rejection-says)). A garment whose skeleton has the same bones in other places can be fitted with `--convert`, and one whose skeleton has other bones with `--mapping` besides; other parts of different skeletons cannot be combined.

## Converting a garment in a run

`--convert GARMENT=BODY` names two parts by ID: a garment of a later asset, and the body of the first asset whose skin weights it gets. The run then does what [`convert`](CONVERSION.md) does, with the `conversion` settings of the configuration file, and plans the converted garment in the place of the one that was named. With `--part`, name the original garment there as well.

- **Only what is named is converted.** No setting turns it on, and a garment `convert` refuses fails the run at this stage with its reason.
- **It always stops for a person.** The first run ends `needs_review` at `plan`, with the command to approve the conversion and the pictures on the review page. After the approval, `resume` keeps the conversion as it is and goes on.
- Where the pose or the segmentation of the garment's asset or of the body still needs a review, nothing is converted yet and the run stops for that review first.
- The garment's other parts stay in their asset and are on the other skeleton still: choose the parts with `--part`, or the gate rejects them.
- **A garment whose skeleton has other bones needs a [mapping file](CONVERSION.md#skeletons-with-other-bones)**, given with `--mapping`. Without one the run stops at this stage and gives the command that drafts it. The file names its skeleton, so it is used for every garment of `--convert` on that skeleton; one that fits none, a second one for the same skeleton, and a draft nobody reviewed are refused. It belongs to the run ID by its content, and `resume` refuses one that changed.
- `--scale` has no option here. A conversion with a given scale is made with `convert`, and its workspace planned with `plan`.
- A run with a label file takes one asset, so it converts nothing.

## What it never does

- **It does not relax the gate.** The pose requirement is on in a run even when the configuration sets `compatibility.require_pose_profile: false`.
- **It does not export an unvalidated plan.** `export.require_validated` is on in a run whatever the configuration says. The diagnostic `export --allow-unvalidated` stays a separate, deliberate command. When validation ends `needs_review`, the run stops and names the command with which a person can approve each check that needs it ([Validation](VALIDATION.md#approving-a-check-that-needs-review)); run again with the same inputs and it goes on to the export once every such check has an approval that applies. The report lists them (`policy.validation_approvals`, run report schema 1.4).
- **It keeps an assembly it already made.** When the plan comes out the same (same parts and files, same decisions, same tool version) and the assembled file is unchanged, the run does not assemble again and says so. An approval of a validation check is of that file; assembling anew would end it.
- **It approves nothing.** When only reviews stand in the way at the gate (`pose_not_validated`, `segmentation_needs_review`), the run ends `needs_review` and names the `approve` command a person can use after looking ([Compatibility Gate](COMPATIBILITY.md#approvals)). To start from, it draws what is to be reviewed into `runs/<run_id>/review/`, each file from the front, the side and the back and the three side by side in one picture: for a pose the asset as it was given and as it was converted (`pose_source.png`, `pose_converted.png`; `pose_<n>_…` with several assets), for a segmentation every part it made (`segmentation_<label>.png`). The pictures show shape and textures as Blender reads the files and judge nothing; what is approved is the files, which a person opens when a picture is not enough. `approve --reviewed` records the hashes of the pictures a person names as looked at. Pictures of unchanged files are not drawn again, and where Blender cannot render the stop says so and gives none. Running again then goes on.

### Words for local models

`--segment-words words.json` (`{"clothing": ["armor", "boots"], "body": ["face", "hair"]}`) runs `segment --sam2-text words.json --unmasked-label unknown --shell-vote --shell-unit raw`: Grounding DINO finds the words in the rendered views, SAM 2 draws masks there, and a shell gets a label only where the masks agree on it ([Segmentation](SEGMENTATION.md)). These are the settings the vote's thresholds were calibrated with; nothing is filled in from neighbouring faces.

- The models are found as `segment` finds them, by `SAM2_PYTHON`, `SAM2_CHECKPOINT` and `GROUNDING_DINO_MODEL`. They are optional and local; without them the stage fails and says which is missing.
- **Shells the masks left open stop the run at this stage** (`needs_review`). Nobody plans a part made of what has no label. The run then leaves what a person needs in its own folder, `runs/<run_id>/`: `shell-labels-to-complete.json`, a copy of the labels the vote gave (`segmentation/shell-labels-voted.json` in the workspace), and `shells/asset-…/segmentation/shells/shell_NNN.png`, a picture of every shell. The next step names the file, the picture folder and the numbers of the open shells. Give each shell marked `unknown` its label and run again with `--segment-shell-labels` on that file; that is another run, with its own ID. Stopping at the same place again neither redraws the pictures nor replaces a file somebody has edited (it is replaced only when it describes a different mesh). If the pictures cannot be drawn, the file is still written and the step says so.
- When every shell got a label the parts go on to the gate like any others. A vote is not an approval: on real characters every run still needs review.

On the one real character at hand (2026-12-23, SAM 2.1 small and Grounding DINO tiny on a GTX 1050 Ti, the word list `data/ground_truth/segmentation/words-v2.json`): the masks decided 34 of 73 raw shells, 43 % of the surface, in 75 seconds for the whole run; 39 shells were left for a person, and the run stopped there. Run again it took 2 seconds, nothing being made anew. How right those 34 are was not measured in this run; the scores of the same vote against reference labels are in [Segmentation](SEGMENTATION.md).

## Running again

The run ID is derived from the hashes of the inputs, the name, the extraction mode, the label file, the profiles given for materials, the anchor file, the chosen parts, the conversions and their mapping files, so the same run again has the same ID and replaces its report.

A material refinement is kept the same way ([above](#material-refinement-in-a-run)). An asset is not extracted again when its workspace is still what the earlier extraction left: the same source hash, the same recorded settings (where the output lies is none of them), the same tool version, and every recorded file present with its recorded hash. The stage then says so. This matters for approvals: extracting again writes the same results under new dates, and an approval holds only for the files it was given for. Files that a person or a later command adds to the workspace (`approvals.json`, `segmentation/`, `review/`, the deformation profile) do not count as a change. Anything else that differs, a part edited by hand for one, causes a new extraction, and approvals of the old files then no longer apply.

Planning, assembly, validation and export are always run again.

### `resume`: the same run from its report

```powershell
python -m modularcharacter resume <run folder or run-report.json>
```

Since report schema 1.5 the report records how the run was given (`invocation`, [below](#the-report)). `resume` reads that record and gives the `run` command again with the same arguments, through the same code. It is for a program that has the run's folder and not the command line, such as the planned review screen after the last approval; a person can as well repeat the `run` command.

- **It adds nothing.** It approves nothing, skips no stage and decides nothing. It stops where `run` stops: a review without an approval that applies stops it again. Its output and exit codes are those of `run`. The Python function is `run_cli.resume(run)`, which returns the new report and its path.
- **It refuses a run that would not be the same** (exit code `2`, nothing run, nothing written):
  - no report, and no marker of a killed run that says how it was given ([below](#while-a-run-is-going));
  - a report that has no `invocation`: one written before 1.5, or by a program that called `run_cli.run` without saying how;
  - an input, the label or word file, the anchor file, or the configuration file that is no longer at the recorded path, or no longer has the recorded SHA-256. With a changed file it would be another run, with another ID and without this run's approvals; that is asked for with `run`;
  - a report that is not in the folder its record names (`<output_root>/runs/<run_id>`): a moved or copied run folder;
  - a record whose arguments would come out as another run ID.
- **What it does not check.** Environment variables (`BLENDER_BIN`, the model paths of `--segment-words`), a Blender found on `PATH`, relative paths inside the configuration file (they are read from where `resume` is called), and the tool version are whatever they are now, as with any second `run`. Material profiles are named by ID and not hashed ([above](#material-refinement-in-a-run)).

When a run stops, `run` prints the `resume` command for it.

## While a run is going

A run writes `runs/<run_id>/running.json` before its first stage and removes it when it ends, however it ends: completed, stopped, failed, an error nobody foresaw, or Ctrl-C. The marker holds the run ID, the command (`run` or `resume`), the process ID, the host name, when it started, and the stage it is at with the time that stage began. Since marker version 1.1 it also holds `parent_pid`, the process that started the run's process: a program that starts a run knows the ID of what it started, which on Windows is a launcher when the Python is a virtual environment's, and finds its run's marker by that number. Nothing decides anything by it. Since marker version 1.2 it holds `stages`: every stage of this run in order with where it stands (`skipped`; `pending`; `running`; or the status it ended with, and its seconds). The marker is rewritten when a stage begins and not otherwise, so `stages` and `updated_at` are as of the beginning of the stage that is going; there is no progress within a stage. Since marker version 1.3 it holds `given`: the entries of the report that say what the run was given (`inputs`, `segmentation_labels`, `attachment_anchors`, `invocation`), so that a run killed before its first report can be given again. Like `invocation` these are paths of this machine; `reviews` does not print them.

- **The same run is not started twice.** `run` or `resume` of a run whose marker names a living process on this host is refused: exit code `1`, a message that names the marker, the process and the stage, nothing run and the report left as it was. Runs of other inputs have other IDs and are not held back, although they may share workspaces; see what is not guaranteed.
- **A marker whose process is gone was left by an interrupted run**: the process was killed, it crashed, or the machine went down. The next `run` or `resume` says so on standard error, replaces the marker and runs. Nothing is cleaned up: finished work whose files are unchanged is kept as in any second run, and what a stage left half done is made anew because its records do not match.
- **`resume` works on a run that was killed before it wrote a report.** It reads `given` from the marker and holds the files to the recorded hashes as it does with a report. A marker from before 1.3, or of a run that a program started without saying how, cannot do that: give the `run` command again.
- **What an interrupted run had started ends with it.** Blender and the model processes are put in a job object on Windows and get the parent-death signal on Linux, so that no Blender of a killed run goes on writing where the next run works. macOS offers nothing for it, and a system may refuse: check there that no Blender is left before going on.
- **A stage that failed is run again by `resume` too.** What the stages before it finished is kept when unchanged. Nothing is tried again by itself: the same files in the same Blender mostly fail the same way, and whether it is worth another try is for a person to say.
- **A marker that cannot be checked is not guessed at.** One written on another host (a shared output folder), or one that is empty or unreadable, counts as a run that is going. The message says so; when no run is going anywhere, delete the file.
- `reviews` reports the state `running` or `interrupted`, and `decide` is refused while the run is going ([below](#for-a-program-reviews-and-decide)).

Guaranteed, between commands that go through this code: the marker is created with exclusive creation (`O_CREAT | O_EXCL`), and looking at an old marker, removing it and creating the new one happen under a lock on a file beside it (`.running.json.lock`; [below](#lock-files)), so of two runs started at the same moment one is refused, also when both find a marker that was left behind.

Not guaranteed:

- **A process ID is given out again.** After a crash, another program can get the number; the marker then looks alive and the run is refused until a person deletes the file. The marker cannot tell a run from any other process with that number.
- A process killed in the instant between taking the lock and releasing it leaves the lock file; every later start is refused, and the message names the file to delete.
- A run stopped with Ctrl-C removes its marker and writes no report: nothing on disk says that it was stopped, and an earlier report of the same run stays. A marker cannot tell why a process is gone either. Only a run that was asked to stop with `stop` and ended itself is recorded as `cancelled` ([below](#stopping-a-run-stop)); a run that was killed is `interrupted`.
- Two runs of different inputs that share an asset (the same file in two runs) are not kept apart. Each has its own marker.
- A file system where exclusive creation is not atomic (some network shares) gives no exclusion.
- On Windows a marker cannot be removed while another program holds it open; the run tries for a second and then leaves it. It is then found as the marker of a process that is gone.

## Stopping a run: `stop`

```powershell
python -m modularcharacter stop <run folder or run-report.json> --by "<name>" [--note "<why>"]
```

`stop` asks a run that is going to end before its next stage. It ends no process and waits for nothing: it writes `runs/<run_id>/stop-request.json` (who asked, when, an optional note) and returns. The run looks for that file each time a stage is about to begin. When it finds one, it does not begin the stage: it writes its report with `status: cancelled`, `stopped_at` the stage that was not begun and `stop_request` (who, when, the note, `honoured: true`), removes the request and its marker, and exits with code `1`.

- **The stage that is going is finished first.** Blender is never ended in the middle of writing a file. A stage can take minutes; the stop takes that long. For a stop that does not wait, the process has to be ended from outside (Ctrl-C, or the interruption of a program that started it), and that is not `cancelled` ([above](#while-a-run-is-going)).
- **Nothing is undone.** What the finished stages wrote stays, as after any stop. `resume` (or the same `run` command) gives the same run again, with the same ID: finished work whose files are unchanged is kept, and it goes on. A cancelled run is not a failed one, and its approvals stay as they are.
- **A run that is not going is not asked.** `stop` is refused, with exit code `1` and nothing written, when there is no marker (`not_running`), when the marker's process is gone (`interrupted`), and when the marker cannot be checked from this machine: another host, or an unreadable marker (`cannot_check`). A request is never left lying for a run that might start later.
- **A request is for one run and no other.** It names the marker it was written for (process ID, host, start time), and a run takes a request only when those are its own. A request left behind by a run that was killed before reading it is not the next run's: the next `run` or `resume` removes it, says so on standard error, and is not cancelled.
- **Asked twice, the first request stands**: the second `stop` answers `already_requested` with who asked first, and exit code `0`.
- **A request that comes while the last stage works stops nothing.** The run ends as it would have, and its report records the request with `honoured: false`.
- The name is free text and is not verified, like a reviewer's.

`stop` prints one JSON object: `status` `requested` or `already_requested` with `run_id`, `stop_request` (`requested_by`, `requested_at`, `note`), `running` (what the marker says, as in `reviews`) and a `message`; or `refused` with `reason` (`not_running`, `interrupted`, `cannot_check`, or `conflict` when another `stop` holds the lock at that moment); or `error` with `bad_input` (nobody named with `--by`, no such folder). Exit codes `0`, `1`, `2` in that order. The Python functions are `run_cli.stop(run, requested_by, note)` and, without the command line, `core.running.request_stop`.

Guaranteed, between commands that go through this code: the request is written whole or not at all, under a lock on a file beside it (`.stop-request.json.lock`; [below](#lock-files)); after writing, `stop` looks at the marker again and takes the request back if the run ended meanwhile.

Not guaranteed:

- A run that ends in the instant between that second look and the end of `stop` leaves the request in its folder although `stop` answered `requested`. It stops nothing: it names a run that is over, and the next run removes it. What happened is in the report: `completed` (or whatever the run ended as) and no `stop_request`.
- A request stops a run only between stages. A stage that hangs is not ended by it.
- Whoever can write into the run's folder can ask. There is no check of who may stop a run.

## Lock files

`.<name>.lock` beside `running.json`, `stop-request.json`, `approvals.json`, `validation-approvals.json` and `review-decisions.json` is there for the moment in which that file is compared and written. What counts is the operating system's lock on the file (`msvcrt.locking` on Windows, `flock` elsewhere), not that the file is there. The system gives the lock back when a process ends, however it ends, so a lock file left by a killed one is taken over by the next command and need not be deleted. A lock somebody holds is not waited for: the second writer is refused and can try again.

- Where the file system has no such locks, the file itself is the lock, as it was before 2026-12-24. One left behind is then refused, and has to be deleted by hand when no command is running.
- Do not run an older version of this tool on the same output folder at the same time. It takes the file itself for the lock and does not ask the system.
- A process killed in the instant between creating `running.json` and writing it leaves an empty marker. That is still not judged; the message names the file to delete.

## The report

`<output_root>/runs/<run_id>/run-report.json` ([schema](../schemas/run-report.schema.json), version 1.13; 1.12 had no `approved_pairs` in `policy`, 1.11 had no `bone_mappings`, 1.10 had no `convert` stage and no `conversions`, 1.0 had no `segment` stage and no `segmentation_labels`, 1.1 no kind `words`, 1.2 no `materials` stage and no `material_refinement`, 1.3 no `policy.validation_approvals`, 1.4 no `invocation`, 1.5 no status `cancelled` and no `stop_request`, 1.6 no `attachment_anchors`, 1.7 no `logs` of a stage, 1.8 no `chosen_parts`, 1.9 no `body_reconstruction` in `invocation`):

| Field | Meaning |
|---|---|
| `status` | `completed`, `needs_review`, `failed`, or `cancelled` when somebody asked the run to stop and it ended before a stage ([above](#stopping-a-run-stop)) |
| `stopped_at` | The stage that did not pass; for a cancelled run the stage that was not begun; or null |
| `inputs` | File name and SHA-256 of each asset |
| `segmentation_labels` | Kind, file name and SHA-256 of the label file, or null |
| `material_refinement` | The profile ID per named material, or null |
| `attachment_anchors` | File name and SHA-256 of the anchor file, or null. The anchors are in the plan |
| `chosen_parts` | The IDs given with `--part`, sorted, or null when every part was planned |
| `conversions` | The `garment` and `body` of every `--convert`, sorted, or null (since 1.11) |
| `bone_mappings` | File name and SHA-256 of every `--mapping` file and the garment's skeleton it is for, or null (since 1.12) |
| `policy` | The two requirements above (always true) and the IDs of the approvals the plan rested on; `approved_pairs` (since 1.13) lists the crossings that were not asked about because a person had [kept](VALIDATION.md#keeping-an-approved-crossing) them |
| `workspaces`, `plan` | Where the assets' workspaces and the assembly plan are, from the output root |
| `stages` | For each stage: status (`passed`, `needs_review`, `failed`, `not_run`, or `skipped` for a stage not asked for), findings (the sentences the stage's own command prints), the files it wrote or updated with their hashes when the stage ended, the logs of the programs it started (`logs`: path and hash; [Development](DEVELOPMENT.md)), start time and seconds |
| `next_steps` | What a person can do when the run stopped. For a cancelled run: who asked, and the command that gives it again |
| `stop_request` | Null, or the request to stop this run found in its folder: `requested_by`, `requested_at`, `note`, and `honoured` (true: the run ended because of it; false: it came while the last stage worked and stopped nothing) |
| `invocation` | How the run was given, for `resume`: the absolute path of each input (`inputs`, in the order of the report's `inputs`), `name` and `mode` as given or null, `segmentation` (kind and absolute path of the label or word file, or null), `refine_material` (each `NAME=PROFILE`), `anchors` (absolute path of the anchor file, or null; since 1.7), `parts` (each `--part`, as given; since 1.9), `convert` (each `--convert`, as given; since 1.11), `mappings` (absolute path of each mapping file; since 1.12), `body_reconstruction` (absolute path and SHA-256 of the binding file, or null; since 1.10), `config` (absolute path and SHA-256 of the configuration file, or null), `output_root` (absolute), and `blender` (the executable, only when `--blender` gave it). Null when a program started the run without saying how |

**`invocation` holds paths of the machine the run was made on**, which can contain a user name or a project name. The report is a local file under the output root, like the workspaces; nothing that is exported with the character reads it, and the export manifest (`export.json`) has no such field. Look at it before sending a run folder to somebody else. Before 1.5 the report named the inputs by file name and hash only; absolute paths were, and are, also in the sentences of `next_steps` and in the path of an output a stage wrote outside the output root. The review page shows none of `invocation`.

The plan file is written again by each later stage, so its hash under `assemble` is not its hash after `validate`.

## The review page

Beside the report every run writes `runs/<run_id>/review.html`, and prints its path: one page, in Korean, that a person opens in a browser to see how far the run came and what waits for them. It is a static file without scripts that loads nothing from the network; it shows what the report and the plan say and decides nothing.

- For every stage: its status, its findings, and the pictures drawn for it. For a cancelled run, the stage it stopped before and who asked.
- For validation, every check with its status and findings, the figures behind a seam finding (`seam_origins`), the pictures, the review file to open in Blender, and then one of three: the approval that stands (who, when, of what kind), the `approve` command to record one, or that the check cannot be approved by a person (a failed check, or one that is not among [those a person can let pass](VALIDATION.md#approving-a-check-that-needs-review)).
- What a person can do next, as the report lists it.

When the run stops at validation it draws into `runs/<run_id>/review/validation/`: the assembled character (`assembled.png`) and each review file `validate` wrote in its colours (`seams.png`, `intersections.png`, `pose_deformation.png`), from the front, the side and the back side by side, and a closer sheet on what a file marks red (`<check>_detail.png`). These are the pictures `approve --subject validation --reviewed` takes. They are drawn again on every such stop and the earlier ones removed; where Blender cannot render, the stop says so, the page has no pictures, and the review files remain.

The page is written again by every run with the same inputs, so after an approval it shows the approval and the stages that then ran. It cannot approve anything itself: that takes the command it names. A screen with buttons for that is the ComfyUI extension ([ComfyUI Extension](COMFYUI_EXTENSION.md#5-the-extension-the-first-slice)). The same extension has nodes that give `run` and `resume` from a ComfyUI workflow, through `--json` ([ComfyUI Extension](COMFYUI_EXTENSION.md#6-references-and-the-nodes-that-start-pipeline-work)).

## For a program: `run --json` and `resume --json`

Exit code `1` means both "the run stopped" and "the run was not started because it is going", and the sentences are for people. With `--json`, `run` and `resume` print one JSON object on standard output and nothing else there; what a stage prints meanwhile goes to standard error. The exit codes stay as they are, and `--json` is not part of how the run was given: it is not in the report's `invocation`, and it does not change the run ID.

| Field | Meaning |
|---|---|
| `result_version` | `1.1` (1.0 had no status `cancelled`) |
| `command` | `run` or `resume` |
| `status` | The report's `completed`, `needs_review`, `failed` or `cancelled` when the run ended by itself (a cancelled run ended itself, because it was asked to); `refused` when it was not started because the same run is going; `error` when it could not be started as given |
| `reason` | Null with a report. `running` with `refused`. With `error`: `bad_input` (a missing or changed file, a report that cannot be given again, a bad configuration) or `blender_not_found` |
| `message` | Null with a report; otherwise the sentence the command prints as `error: ...` without `--json` |
| `run_id` | The run's ID; with `refused`, the one its marker names; null with `error` |
| `report` | The path of `run-report.json`, or null when none was written by this command |
| `stopped_at`, `next_steps` | From the report |
| `resume_command` | The command that gives the run again, when it stopped and its report says how it was given |
| `running` | With `refused`: what the marker says, as in `reviews` |

A command line that cannot be read at all (an unknown option) still ends with exit code `2` and the usage on standard error, without JSON. An error nobody foresaw is a traceback, as before. A stage that failed is `status: failed` with a report; a Blender that is not found before any stage could use it is `error` with `blender_not_found` and no report, as without `--json`.

## For a program: `reviews` and `decide`

What the page shows a person, two commands give a program, such as the ComfyUI review extension or an agent ([ComfyUI Extension](COMFYUI_EXTENSION.md#3-the-interface-in-core-built)):

```powershell
python -m modularcharacter reviews <output_root>/runs/<run_id>
python -m modularcharacter decide <output_root>/runs/<run_id> <request ID> --decision approve|reject|request-changes --reviewer "<name>" --comment "<text>"
```

- `reviews` prints as JSON every review request of the run (`scope` `run`, with the run's ID as `scope_id`): the pose or segmentation the gate holds back, and each validation check that did not pass, with its findings, the files and their hashes, the pictures, whether a person can approve it, and what was decided so far. Since `reviews_version` 1.2 it also gives the report's stages (status, seconds, findings), the result of every validation check, and the report's `stop_request`. It reads the files as they are now and needs no Blender. Exit code `0` when the run is completed or everything asked is approved, `1` otherwise (a cancelled run included), `2` without a report.
- `decide` answers one request by its ID. `approve` records the same approval as the `approve` command, through the same code. `reject` and `request-changes` need a comment and are written to `review-decisions.json` beside the approvals; they let nothing pass, and they withdraw an approval of the same request that stood. `--keep-pairs` with an approval of crossings keeps them for other assemblies ([Validation](VALIDATION.md#keeping-an-approved-crossing)).
- **A "no" starts nothing.** `reject` and `request-changes` run no stage again, repair nothing and delete nothing. `reviews` then shows, for that request, who said no with their comment (`held_back`) and what a person can do (`next_steps`): change the input, the labels or the configuration and give `run` with them, which with changed inputs or labels is another run with its own ID and reviews; or approve the request after all, which is possible while its files are unchanged.
- The ID of a request is derived from its files and findings. When they change, a decision for the old ID is refused (exit code `1`, `stale_request`).
- Neither command runs a stage. After an approval the run is given again, as above. A run does not go on by itself. When the report says how the run was given, `reviews` names the command for that (`resume_command`), and `decide` repeats it in `next` once everything asked is approved.
- While the run is going, `reviews` reports the state `running` with what the marker says (`running`: process, host, stage) and lists no request, and `decide` is refused (exit code `1`, `running`): the files a decision would be about may be about to change. A marker whose process is gone gives the state `interrupted`; the requests are then listed from the files as they are and can be answered, and an approval holds for those files only, as always. While the run is going, `running.stop_request` says whether somebody asked it to stop.
- A run that was asked to stop and did has the state `cancelled`. Its requests, if its plan has any, are listed and can be answered as always: a decision is about files and bound to their hashes, not to how the run ended. `resume_command` names the command that gives it again.

### A plan or a workspace without a run

A plan or an asset workspace that the single commands made (`extract`, `segment`, `plan`, `assemble`, `validate`) has no run report. Since `reviews_version` 1.3 both commands take one in place of a run:

```powershell
python -m modularcharacter reviews --workspace <output_root>/<asset_id>
python -m modularcharacter reviews --plan <output_root>/assemblies/<assembly_id>
python -m modularcharacter reviews --steps <output_root>
python -m modularcharacter decide --plan <output_root>/assemblies/<assembly_id> <request ID> --decision approve --reviewer "<name>"
```

- The listing has the fields of a run's, those of a run null, and says what it is of: `scope` is `workspace` or `plan`, `scope_id` the asset or assembly ID. The requests are built by the same code as a run's: the same IDs for the same files and findings, the same rules, the same records in the same places. A request approved through a run is approved here, and the other way round.
- `--workspace` asks for the pose of an asset whose parts were extracted or segmented there and whose pose profile did not pass, and for a segmentation that did not simply complete: the reviews a plan's gate would turn on for its parts, before there is a plan. `workspace` says what is there (`manifest_sha256`, `source`, `derived_from`, `extraction`, `pose`, `segmentation` with its parts, whether `run` would keep it (`stands`) and how many shells a vote left open).
- `--plan` asks for what the plan's gate turns on, for the checks its validation sent to review (each of `seams`, `intersections`, `pose_deformation`, `bone_influences`, `engine_import`, `garment_slots`), and for the body regions of a plan that binds a body reconstruction ([Body-region review requests](BODY_REGION_REVIEW_RUN_INTEGRATION.md)); when the files of that binding changed, the listing is `stale` and has no requests. `--workspace` does not ask for body regions: only a plan's binding names the report and its artifacts. `plan` says how far it is (`sha256`, `status`, `policy`, `part_count`, `accepted`, `rejected` with the reason codes, `assets`, `output`, `export`). The pictures are those in `review/validation/` beside the plan, which `validate --review-pictures` draws; a run's pictures are with the run.
- `state` says only what is asked of a person: `clear` when nothing is (no request, and nothing failed), `review_required`, `approved`, `rejected`, `changes_requested`, `failed` for what no approval answers (a part rejected for another reason than a review, an extraction, assembly or validation that failed), or `stale` for a plan whose body reconstruction evidence changed. How far the work is stands in `plan.status` or `workspace`. Exit code `0` for `clear` and `approved`, `1` otherwise.
- A plan that is `rejected` and whose reviews are all approved has the state `approved` and says in `next_steps` that `plan` is to be given again: the approvals are there, the plan was written before them.
- `--steps` lists every asset workspace and every plan under an output root in one call, the one changed last first: `{"scope": "steps", "root", "items": [{"kind", "id", "state", "status", "requests", "waiting", "problem", "modified"}]}`. One that cannot be read is listed with why. Exit code `0`.
- `decide --plan` and `decide --workspace` record as for a run. There is no run to give again; `next` says so.

## For a program: the single steps

`inspect`, `pose`, `extract`, `plan`, `assemble`, `validate` and `export` take `--json`: one JSON object on standard output and the sentences on standard error, with the exit codes as they are. Exit code `1` alone does not tell a plan the gate rejected from a Blender that failed; the object does.

| Field | Meaning |
|---|---|
| `step_version` | `1.0` |
| `command` | The command |
| `status` | `completed` (exit `0`); `stopped` (exit `1`): the command did its work and the result is not one that passes (a rejected plan, a validation that needs review or failed); `failed` (exit `1`): the work could not be done; `error` (exit `2`): it could not be carried out as given |
| `reason` | Null with `completed` and `stopped`. With `failed`: `blender_failed`, or `conflict` when a record changed meanwhile. With `error`: `bad_input` or `blender_not_found` |
| `message` | With `failed` and `error`, the sentence printed as `error: ...` |
| `result` | The word of the record the step wrote: the pose profile's status (`extract`, `pose`), the plan's status (`plan`, `assemble`), the validation's result (`validate`), `exported` (`export`) |
| `kept` | True when nothing was done again because what was there still stands |
| `workspace`, `asset_id`, `source_file`, `converted_from`, `part_count` | Of `inspect`, `pose`, `extract`: the workspace the result is in (the converted copy's when the pose was converted) |
| `plan`, `assembly_id`, `output`, `export`, `validated`, `validation_approvals`, `pictures` | Of `plan`, `assemble`, `validate`, `export`: the plan file, the assembled file, the export folder, whether the export is of a plan the checks alone validated, the checks whose approval by a person it rests on instead (what the sentence "Validated with approvals" says; empty otherwise), the pictures `validate --review-pictures` drew |

Nothing in it is a decision: the fields are what the command prints as sentences. `segment`, `material`, `face` and `texture-contamination` have no `--json`.

Options that make a step safe to give again, which `run` always applied inside and the plain commands did not have:

- `extract --keep-unchanged`: parts extracted before from the same file with the same settings and unchanged since are not extracted again. Extracting again writes the same files anew and ends an approval of them.
- `plan --keep-assembled`: a plan that was assembled from the same parts with the same decisions, whose assembled file is unchanged, is left as it is. `assemble --keep-assembled`: a plan that is assembled, in the format asked for, with its file unchanged, is not assembled again; approvals of its validation are of that file.
- `validate --review-pictures`: when the result needs review and a check waits for a person or cannot be approved, draw the assembled character and what each check marks into `review/validation/` beside the plan, with the `pictures.json` an approval's `--reviewed` is checked against. Once every check that needs review has an approval that stands, nothing is drawn again, as in `run`: the pictures a person named stay. What Blender prints is kept in `logs/validation_pictures.log` beside the plan. Without the option `validate` draws nothing, as before.

Options that hold a rule against a configuration file:

- `plan --require-pose-profile`: a Pose Profile is required of every part whatever `compatibility.require_pose_profile` says. Together with `--allow-unknown-pose` it is a usage error.
- `export --require-validated`: a plan that is not validated is exported only on approvals of every check its validation sent to review, whatever `export.require_validated` says. Together with `--allow-unvalidated` it is a usage error.

`run` sets both by itself. A program that gives the single steps passes them, so that no configuration file it is handed can relax a gate; the ComfyUI extension's step nodes do ([ComfyUI Extension](COMFYUI_EXTENSION.md#9-the-single-steps-as-nodes-not-yet-run-in-comfyui)).

## For a program: `versions`

```powershell
python -m modularcharacter versions
python -m modularcharacter --version
```

`versions` prints one JSON object and exits `0`. It reads no file and needs no Blender. A program asks it before it relies on a field of another command, to know whether this pipeline is new enough; the ComfyUI extension's setup check does ([ComfyUI Extension](COMFYUI_EXTENSION.md#8-the-setup-check-the-settings-view-and-refusals-that-say-why)).

| Field | Meaning |
|---|---|
| `versions_version` | The version of this object, `1.0` |
| `tool` | `name` (`modularcharacter`) and `version`, the package's version: what `--version` prints as plain text |
| `python` | The version of the Python that ran the command |
| `interfaces` | The version of what each thing for a program says of itself: `reviews_version` (`reviews`), `result_version` (`run --json`, `resume --json`), `step_version` (`--json` of the single steps), `run_report_version` (`schema_version` of `run-report.json`), `marker_version` (`running.json`), `stop_version` (`stop-request.json`) |
| `commands` | The commands a program can give and read the answer of: `assemble`, `body-review`, `decide`, `export`, `extract`, `inspect`, `plan`, `pose`, `resume`, `reviews`, `run`, `stop`, `validate`, `versions` |

A pipeline from before this command answers `versions` with exit code `2` and the usage on standard error; `--version` works there too.

## Limits

- **A person still finishes the labels.** A character whose body and clothing are one mesh object gets no category from extraction and, without labels or words, fails at the gate (`category_unknown`); the report says so. With words the local models label the shells they are sure of, less than half the surface of the real character tried, and the rest is named by hand.
- Segmentation in a run is for one asset, with `segment`'s defaults.
- Of material refinement only the numbers of a profile are part of the run (repainting and baking are not). Face repair, customization parameters and the Unreal import are not part of the run.
- No stage is retried by itself. A stage that fails in Blender fails the run; `resume` tries it again.
- Tested on generated fixtures. The one real character at hand, with labels given per shell, stops at the gate for its two reviews (converted pose, segmentation); with development test approvals of both, which are not a sign-off, the same command goes on through assembly and stops at validation for the intersections of body and clothing (26 seconds the first time, 6 the second). No real character has completed a run.
