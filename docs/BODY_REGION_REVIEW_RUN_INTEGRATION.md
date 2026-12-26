# Body-region review in a run and ComfyUI

The run-level review interface can include body-region requests when the
assembly plan explicitly contains a `body_reconstruction` binding. The binding
is not inferred from a filename and the review panel cannot choose arbitrary
local paths.

Example:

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
be schema 1.1; its `source.sha256` must match the source mesh. The report file
must be byte-for-byte represented by the parsed report supplied to Core. The
request ID includes the asset, region, findings and all four hashes.

The same commands used by the ComfyUI panel now handle these requests:

- `python -m modularcharacter reviews <run>` lists them.
- `python -m modularcharacter decide <run> <request-id> --decision approve|reject|request-changes --reviewer <name>` records the answer.
- The panel labels the region and displays the findings, file hashes and candidate mesh path.
- The standalone `body-review list|decide` command is available when no run folder is involved.

An approval is stored in `body-region-approvals.json`; rejections and requests
for changes are stored in `body-region-decisions.json`. Every decision is
checked against the current report and artifact hashes. A later rejection
overrides an earlier approval for export; a later approval may answer the same
unchanged request again.

## Current boundary

The body reconstruction assessment function does not yet run as a stage of
`modularcharacter run`. A caller must create the report and add the binding to
the assembly plan. The run-level review and ComfyUI interfaces do not generate
the body report or discover artifacts on their own. Real Blender/ComfyUI
validation remains a separate acceptance step; the automated tests use
synthetic files and the extension's existing stand-in server.
