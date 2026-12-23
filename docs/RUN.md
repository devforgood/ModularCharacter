# Run: the stages in one command

`run` takes one or more asset files from extraction to export and writes one report. It is the stages' own commands in a row, with nothing added and nothing skipped.

```powershell
python -m modularcharacter run <asset> [<asset> ...] [--name NAME] [--mode objects|materials]
python -m modularcharacter run <asset> --segment-shell-labels shell-labels.json
```

- The first asset gives the target skeleton; the parts of all assets are planned against it.
- `--segment-labels FILE` or `--segment-shell-labels FILE` divides the one asset into a part per label before planning, for a character whose body and clothing are one mesh object ([below](#segmentation-in-a-run)).
- `--config`, `--output-root` and `--blender` are as in the other commands.

Exit codes: `0` the run completed and the export was written, `1` it stopped (needs review, or failed), `2` bad input. The report is written in every case but the last.

## Stages

| Stage | What runs | Passes when |
|---|---|---|
| `extract` | `extract` for each asset: inspection, pose classification and conversion, part extraction | every asset gave at least one part |
| `segment` | `segment --job-workspace --separate` with the given labels; `skipped` when none were given | the parts were written and kept what the source had. A segmentation that needs review does not stop the run here: the gate decides |
| `plan` | `plan` over all workspaces, or over the segmented parts, target the first workspace | the gate accepted every part |
| `assemble` | `assemble` | Blender assembled the plan |
| `validate` | `validate` | every check passed |
| `export` | `export` | the files were written and read back |

The run stops at the first stage that does not pass. Later stages are recorded as `not_run`.

## Segmentation in a run

With a label file the run divides the asset where `segment` would: the file `extract` worked on (the A-pose copy, when the pose was converted), inside that asset's job workspace, so that the parts carry its pose profile. The labels are a person's or a model's and are made beforehand ([Segmentation](SEGMENTATION.md)); the run takes one file of them, per face (`--segment-labels`) or per shell (`--segment-shell-labels`), and uses `segment`'s defaults. Cutting along the boundary, masks and models are not offered here.

- It takes one input. Its body and clothing parts are planned against its own skeleton.
- A segmentation that needs review is recorded as such and passed on to `plan`, where the gate rejects its parts with `segmentation_needs_review` until a person has approved it. The run then names the `approve` command.
- A failed segmentation, one that wrote no parts, or a label file `segment` cannot use fails the run at this stage.
- Run again, the asset is not segmented again when the report in the workspace is of the same file, the same label file and the same tool version, and every part file is the one its record describes. Other labels are another run with another ID, and write a new segmentation over the old one: an approval of the old one then no longer applies.

## What it never does

- **It does not relax the gate.** The pose requirement is on in a run even when the configuration sets `compatibility.require_pose_profile: false`.
- **It does not export an unvalidated plan.** `export.require_validated` is on in a run whatever the configuration says. The diagnostic `export --allow-unvalidated` stays a separate, deliberate command.
- **It approves nothing.** When only reviews stand in the way at the gate (`pose_not_validated`, `segmentation_needs_review`), the run ends `needs_review` and names the `approve` command a person can use after looking ([Compatibility Gate](COMPATIBILITY.md#approvals)). Running again then goes on. A validation result cannot be approved.

## Running again

The run ID is derived from the hashes of the inputs, the name, the extraction mode and the label file, so the same run again has the same ID and replaces its report.

An asset is not extracted again when its workspace is still what the earlier extraction left: the same source hash, the same recorded settings, the same tool version, and every recorded file present with its recorded hash. The stage then says so. This matters for approvals: extracting again writes the same results under new dates, and an approval holds only for the files it was given for. Files that a person or a later command adds to the workspace (`approvals.json`, `segmentation/`, `review/`, the deformation profile) do not count as a change. Anything else that differs, a part edited by hand for one, causes a new extraction, and approvals of the old files then no longer apply.

Planning, assembly, validation and export are always run again.

## The report

`<output_root>/runs/<run_id>/run-report.json` ([schema](../schemas/run-report.schema.json), version 1.1; 1.0 had no `segment` stage and no `segmentation_labels`):

| Field | Meaning |
|---|---|
| `status` | `completed`, `needs_review` or `failed` |
| `stopped_at` | The stage that did not pass, or null |
| `inputs` | File name and SHA-256 of each asset |
| `segmentation_labels` | Kind, file name and SHA-256 of the label file, or null |
| `policy` | The two requirements above (always true) and the IDs of the approvals the plan rested on |
| `workspaces`, `plan` | Where the assets' workspaces and the assembly plan are, from the output root |
| `stages` | For each stage: status (`passed`, `needs_review`, `failed`, `not_run`, or `skipped` for a stage not asked for), findings (the sentences the stage's own command prints), the files it wrote or updated with their hashes when the stage ended, start time and seconds |
| `next_steps` | What a person can do when the run stopped |

The plan file is written again by each later stage, so its hash under `assemble` is not its hash after `validate`.

## Limits

- **Labels are not made here.** A character whose body and clothing are one mesh object gets no category from extraction and, without a label file, fails at the gate (`category_unknown`); the report says so. Making the labels (by shell from pictures, with masks or a model) stays a step before the run.
- Segmentation in a run is for one asset, with `segment`'s defaults.
- Material refinement, face repair, customization parameters and the Unreal import are not part of the run.
- No stage is retried. A stage that fails in Blender fails the run.
- Tested on generated fixtures. The one real character at hand, with labels given per shell, stops at the gate for its two reviews (converted pose, segmentation); with development test approvals of both, which are not a sign-off, the same command goes on through assembly and stops at validation for the intersections of body and clothing (26 seconds the first time, 6 the second). No real character has completed a run.
