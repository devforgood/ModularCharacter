# Run: the stages in one command

`run` takes one or more asset files from extraction to export and writes one report. It is the stages' own commands in a row, with nothing added and nothing skipped.

```powershell
python -m modularcharacter run <asset> [<asset> ...] [--name NAME] [--mode objects|materials]
```

- The first asset gives the target skeleton; the parts of all assets are planned against it.
- `--config`, `--output-root` and `--blender` are as in the other commands.

Exit codes: `0` the run completed and the export was written, `1` it stopped (needs review, or failed), `2` bad input. The report is written in every case but the last.

## Stages

| Stage | What runs | Passes when |
|---|---|---|
| `extract` | `extract` for each asset: inspection, pose classification and conversion, part extraction | every asset gave at least one part |
| `plan` | `plan` over all workspaces, target the first | the gate accepted every part |
| `assemble` | `assemble` | Blender assembled the plan |
| `validate` | `validate` | every check passed |
| `export` | `export` | the files were written and read back |

The run stops at the first stage that does not pass. Later stages are recorded as `not_run`.

## What it never does

- **It does not relax the gate.** The pose requirement is on in a run even when the configuration sets `compatibility.require_pose_profile: false`.
- **It does not export an unvalidated plan.** `export.require_validated` is on in a run whatever the configuration says. The diagnostic `export --allow-unvalidated` stays a separate, deliberate command.
- **It approves nothing.** When only reviews stand in the way at the gate (`pose_not_validated`, `segmentation_needs_review`), the run ends `needs_review` and names the `approve` command a person can use after looking ([Compatibility Gate](COMPATIBILITY.md#approvals)). Running again then goes on. A validation result cannot be approved.

## Running again

The run ID is derived from the hashes of the inputs, the name and the extraction mode, so the same run again has the same ID and replaces its report.

An asset is not extracted again when its workspace is still what the earlier extraction left: the same source hash, the same recorded settings, the same tool version, and every recorded file present with its recorded hash. The stage then says so. This matters for approvals: extracting again writes the same results under new dates, and an approval holds only for the files it was given for. Files that a person or a later command adds to the workspace (`approvals.json`, `segmentation/`, `review/`, the deformation profile) do not count as a change. Anything else that differs, a part edited by hand for one, causes a new extraction, and approvals of the old files then no longer apply.

Planning, assembly, validation and export are always run again.

## The report

`<output_root>/runs/<run_id>/run-report.json` ([schema](../schemas/run-report.schema.json), version 1.0):

| Field | Meaning |
|---|---|
| `status` | `completed`, `needs_review` or `failed` |
| `stopped_at` | The stage that did not pass, or null |
| `inputs` | File name and SHA-256 of each asset |
| `policy` | The two requirements above (always true) and the IDs of the approvals the plan rested on |
| `workspaces`, `plan` | Where the assets' workspaces and the assembly plan are, from the output root |
| `stages` | For each stage: status, findings (the sentences the stage's own command prints), the files it wrote or updated with their hashes when the stage ended, start time and seconds |
| `next_steps` | What a person can do when the run stopped |

The plan file is written again by each later stage, so its hash under `assemble` is not its hash after `validate`.

## Limits

- **No segmentation.** A character whose body and clothing are one mesh object gets no category from extraction and fails at the gate (`category_unknown`); the report says so. `segment --separate` needs labels a person or a model gives and is run by hand ([Segmentation](SEGMENTATION.md)); its parts are then planned with `plan`, not with `run`.
- Material refinement, face repair, customization parameters and the Unreal import are not part of the run.
- No stage is retried. A stage that fails in Blender fails the run.
- Tested on generated fixtures. On the one real character at hand it stops at the gate as described above; no real character has completed a run.
