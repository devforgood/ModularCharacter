# Body-region review in a run and ComfyUI

The run-level review interface includes body-region requests when the run is
started with `--body-reconstruction FILE`. The binding is not inferred from a
filename and the review panel cannot choose arbitrary paths. The run resolves
the JSON file paths and injects the binding into the generated assembly plan.

```json
{
  "body_reconstruction": {
    "workspace": "../asset-workspace",
    "report": "../asset-workspace/body-reconstruction-report.json",
    "artifacts": {
      "report": "../asset-workspace/body-reconstruction-report.json",
      "source_mesh": "../asset-workspace/source.obj",
      "candidate_mesh": "../asset-workspace/candidate.obj",
      "topology": "../asset-workspace/topology.json"
    }
  }
}
```

All paths are relative to the assembly plan unless absolute. The report must
be schema 1.1; its `source.sha256` must match the source mesh, and its
`source.asset_id` must match a source asset in the assembly plan. The report file
must match the parsed report supplied to Core. The request ID includes the
asset, region, findings and all four hashes.

The same commands used by the ComfyUI panel handle these requests:

- `python -m modularcharacter reviews <run>` lists them.
- `python -m modularcharacter decide <run> <request-id> --decision approve|reject|request-changes --reviewer <name>` records the answer.
- The panel labels the region and displays findings, artifact hashes and the candidate mesh path.
- The standalone `body-review list|decide` command is available without a run folder.

Approvals are stored in `body-region-approvals.json`; rejections and requests
for changes are stored in `body-region-decisions.json`. Every decision is
checked against the current report and artifact hashes. A later rejection
overrides an earlier approval for export; a later approval may answer the same
unchanged request again.

## Current boundary

The body reconstruction assessment function is not yet a stage of
`modularcharacter run`. A caller must create the report and its four artifacts,
then pass the binding JSON file with `--body-reconstruction` when starting the
run. The run injects the resolved binding into the plan and includes the
artifact hashes in the run identity; do not edit the generated plan afterward.
The run-level review and ComfyUI interfaces do not generate the body report or
discover artifacts on their own. Real Blender/ComfyUI
validation remains a separate acceptance step; automated tests use synthetic
files and the extension's stand-in server.
