# Body-region approval persistence and export gate

`body-region-approvals.json` is a separate, per-asset record. It does not share
`approvals.json` because body-region approval is scoped to a region and binds
four artifact hashes: the report, source mesh, candidate mesh and topology record.

Core APIs:
- `record_body_region_approval(...)` hashes the four supplied files at decision
  time and atomically records the approval. A replaced approval is retained in
  `superseded`.
- `standing_body_region_approvals(...)` returns only approvals whose hashes
  and accepted findings still match.
- `body_region_export_blockers(...)` refuses every `failed` geometry result
  and every `needs_review` region without a standing approval. A region assessment
  must also be `complete` or `intentionally_internal`; a geometry `candidate`
  only means the supplied mesh checks passed and does not prove anatomical
  completeness. Incomplete or uncertain assessments remain blocked pending a
  new assessment/report; they cannot be cleared by a geometry-only approval.

A report does not set its own bar: a candidate assessment made with `min_coverage`
below 0.95 or `min_confidence` below 0.75 is refused, and a geometry result counts only
when it holds all three checks (`geometry`, `topology`, `vertex_links`) and says exactly
what they do. These, like `failed` geometry, are nothing an approval can release.

The caller must supply explicit paths for all four artifacts. Missing files,
wrong report schema, unknown regions and malformed evidence fail closed.
The FBX exporter calls the gate when an assembly plan carries an explicit
`body_reconstruction` object. Its shape is:

```json
{
  "body_reconstruction": {
    "workspace": "../asset-workspace",
    "report": "../asset-workspace/body-reconstruction-report.json",
    "asset_id": "asset-id-from-report",
    "artifacts": {
      "report": "../asset-workspace/body-reconstruction-report.json",
      "source_mesh": "../asset-workspace/source.obj",
      "candidate_mesh": "../asset-workspace/candidate.obj",
      "topology": "../asset-workspace/topology.json"
    },
    "hashes": {
      "report": "<sha256 of report>",
      "source_mesh": "<sha256 of source mesh>",
      "candidate_mesh": "<sha256 of candidate mesh>",
      "topology": "<sha256 of topology>"
    }
  }
}
```

Paths are resolved relative to the assembly plan unless absolute. `artifacts.report`
must be the same path as `report`; `asset_id` must match `report.source.asset_id` and one of the assembly plan `parts[].source_asset_id` values. `hashes` must pin the exact four current files.
`run --body-reconstruction FILE` creates this hash-pinned plan object automatically.
`--allow-unvalidated` does not bypass this gate. The export also refuses an assembly that
does not record the candidate with these hashes ([Assembly](ASSEMBLY.md#body-candidate)).
Plans without this object retain the existing behavior; they do not imply that a
body reconstruction check was run.

This is persistence and gate logic tested with synthetic files; it is not a
claim of validation on a real character or in Blender.


## CLI

The dedicated command is available without Blender:

```powershell
python -m modularcharacter body-review list <workspace> <report.json> `
  --source-mesh <source.obj> --candidate-mesh <candidate.obj> --topology <topology.json>

python -m modularcharacter body-review decide <workspace> <report.json> <region_id> `
  --source-mesh <source.obj> --candidate-mesh <candidate.obj> --topology <topology.json> `
  --request-id <request_id> --decision approve|reject|request-changes --reviewer <name> `
  [--comment <text>] [--kind human|delegated|development]
```

`list` prints the current requests and their history as JSON. `decide`
recomputes the request from the current report and all four files before it
writes anything; an old request ID is refused. Rejections and requests for
changes require a comment and are persisted in `body-region-decisions.json`.
A later rejection supersedes an earlier approval for export purposes; a later
approval may answer the same unchanged request again.

The run-level `reviews` / `decide` interface and ComfyUI review panel also
consume this contract when the assembly plan carries `body_reconstruction`.
The plan must explicitly bind the report, workspace, four artifact paths and
four pinned hashes; the panel does not discover arbitrary files. The body
assessment is still not a pipeline stage: a caller must create the report and
artifacts, then supply their paths through `run --body-reconstruction FILE`.
The run injects the resolved binding and hashes into its plan; it does not
generate the report automatically.
