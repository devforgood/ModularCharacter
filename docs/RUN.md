# Run: the stages in one command

`run` takes one or more asset files from extraction to export and writes one report. It is the stages' own commands in a row, with nothing added and nothing skipped.

```powershell
python -m modularcharacter run <asset> [<asset> ...] [--name NAME] [--mode objects|materials]
python -m modularcharacter run <asset> --segment-shell-labels shell-labels.json
python -m modularcharacter run <asset> --segment-words words.json
python -m modularcharacter run <asset> --refine-material Jacket_MAT=worn_leather
```

- The first asset gives the target skeleton; the parts of all assets are planned against it.
- `--segment-labels FILE`, `--segment-shell-labels FILE` or `--segment-words FILE` divides the one asset into a part per label before planning, for a character whose body and clothing are one mesh object ([below](#segmentation-in-a-run)).
- `--refine-material NAME=PROFILE` (may be given several times) refines that material of the one asset with that profile before extraction ([below](#material-refinement-in-a-run)).
- `--config`, `--output-root` and `--blender` are as in the other commands.

Exit codes: `0` the run completed and the export was written, `1` it stopped (needs review, or failed), `2` bad input. The report is written in every case but the last.

## Stages

| Stage | What runs | Passes when |
|---|---|---|
| `materials` | `material refine --mode parameters --material NAME=PROFILE` on the one asset; `skipped` when no material was named | the refinement completed: every named material was refined and the check of what the copy kept passed |
| `extract` | `extract` for each asset, or for the refined copy: inspection, pose classification and conversion, part extraction | every asset gave at least one part |
| `segment` | `segment --job-workspace --separate` with the given labels; `skipped` when none were given | the parts were written and kept what the source had. A segmentation that needs review does not stop the run here: the gate decides |
| `plan` | `plan` over all workspaces, or over the segmented parts, target the first workspace | the gate accepted every part |
| `assemble` | `assemble` | Blender assembled the plan |
| `validate` | `validate` | every check passed |
| `export` | `export` | the files were written and read back |

The run stops at the first stage that does not pass. Later stages are recorded as `not_run`.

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

The run ID is derived from the hashes of the inputs, the name, the extraction mode, the label file and the profiles given for materials, so the same run again has the same ID and replaces its report.

A material refinement is kept the same way ([above](#material-refinement-in-a-run)). An asset is not extracted again when its workspace is still what the earlier extraction left: the same source hash, the same recorded settings, the same tool version, and every recorded file present with its recorded hash. The stage then says so. This matters for approvals: extracting again writes the same results under new dates, and an approval holds only for the files it was given for. Files that a person or a later command adds to the workspace (`approvals.json`, `segmentation/`, `review/`, the deformation profile) do not count as a change. Anything else that differs, a part edited by hand for one, causes a new extraction, and approvals of the old files then no longer apply.

Planning, assembly, validation and export are always run again.

## The report

`<output_root>/runs/<run_id>/run-report.json` ([schema](../schemas/run-report.schema.json), version 1.4; 1.0 had no `segment` stage and no `segmentation_labels`, 1.1 no kind `words`, 1.2 no `materials` stage and no `material_refinement`, 1.3 no `policy.validation_approvals`):

| Field | Meaning |
|---|---|
| `status` | `completed`, `needs_review` or `failed` |
| `stopped_at` | The stage that did not pass, or null |
| `inputs` | File name and SHA-256 of each asset |
| `segmentation_labels` | Kind, file name and SHA-256 of the label file, or null |
| `material_refinement` | The profile ID per named material, or null |
| `policy` | The two requirements above (always true) and the IDs of the approvals the plan rested on |
| `workspaces`, `plan` | Where the assets' workspaces and the assembly plan are, from the output root |
| `stages` | For each stage: status (`passed`, `needs_review`, `failed`, `not_run`, or `skipped` for a stage not asked for), findings (the sentences the stage's own command prints), the files it wrote or updated with their hashes when the stage ended, start time and seconds |
| `next_steps` | What a person can do when the run stopped |

The plan file is written again by each later stage, so its hash under `assemble` is not its hash after `validate`.

## The review page

Beside the report every run writes `runs/<run_id>/review.html`, and prints its path: one page, in Korean, that a person opens in a browser to see how far the run came and what waits for them. It is a static file without scripts that loads nothing from the network; it shows what the report and the plan say and decides nothing.

- For every stage: its status, its findings, and the pictures drawn for it.
- For validation, every check with its status and findings, the figures behind a seam finding (`seam_origins`), the pictures, the review file to open in Blender, and then one of three: the approval that stands (who, when, of what kind), the `approve` command to record one, or that the check cannot be approved by a person (a failed check, or one that is not `seams`, `intersections` or `pose_deformation`).
- What a person can do next, as the report lists it.

When the run stops at validation it draws into `runs/<run_id>/review/validation/`: the assembled character (`assembled.png`) and each review file `validate` wrote in its colours (`seams.png`, `intersections.png`, `pose_deformation.png`), from the front, the side and the back side by side, and a closer sheet on what a file marks red (`<check>_detail.png`). These are the pictures `approve --subject validation --reviewed` takes. They are drawn again on every such stop and the earlier ones removed; where Blender cannot render, the stop says so, the page has no pictures, and the review files remain.

The page is written again by every run with the same inputs, so after an approval it shows the approval and the stages that then ran. It cannot approve anything itself: that takes the command it names. A screen with buttons for that is planned and does not exist ([Roadmap](ROADMAP.md#order-of-work)).

## For a program: `reviews` and `decide`

What the page shows a person, two commands give a program, such as the planned ComfyUI extension or an agent ([ComfyUI Extension](COMFYUI_EXTENSION.md#3-the-interface-in-core-built)):

```powershell
python -m modularcharacter reviews <output_root>/runs/<run_id>
python -m modularcharacter decide <output_root>/runs/<run_id> <request ID> --decision approve|reject|request-changes --reviewer "<name>" --comment "<text>"
```

- `reviews` prints as JSON every review request of the run: the pose or segmentation the gate holds back, and each validation check that did not pass, with its findings, the files and their hashes, the pictures, whether a person can approve it, and what was decided so far. It reads the files as they are now and needs no Blender. Exit code `0` when the run is completed or everything asked is approved, `1` otherwise, `2` without a report.
- `decide` answers one request by its ID. `approve` records the same approval as the `approve` command, through the same code. `reject` and `request-changes` need a comment and are written to `review-decisions.json` beside the approvals; they let nothing pass, and they withdraw an approval of the same request that stood.
- The ID of a request is derived from its files and findings. When they change, a decision for the old ID is refused (exit code `1`, `stale_request`).
- Neither command runs a stage. After an approval the run is given again, as above. A run does not go on by itself.

## Limits

- **A person still finishes the labels.** A character whose body and clothing are one mesh object gets no category from extraction and, without labels or words, fails at the gate (`category_unknown`); the report says so. With words the local models label the shells they are sure of, less than half the surface of the real character tried, and the rest is named by hand.
- Segmentation in a run is for one asset, with `segment`'s defaults.
- Of material refinement only the numbers of a profile are part of the run (repainting and baking are not). Face repair, customization parameters and the Unreal import are not part of the run.
- No stage is retried. A stage that fails in Blender fails the run.
- Tested on generated fixtures. The one real character at hand, with labels given per shell, stops at the gate for its two reviews (converted pose, segmentation); with development test approvals of both, which are not a sign-off, the same command goes on through assembly and stops at validation for the intersections of body and clothing (26 seconds the first time, 6 the second). No real character has completed a run.
