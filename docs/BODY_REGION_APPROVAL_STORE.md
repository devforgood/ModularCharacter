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
  and every `needs_review` region without a standing approval. `candidate`
  results need no human approval.

The caller must supply explicit paths for all four artifacts. Missing files,
wrong report schema, unknown regions and malformed evidence fail closed.
The FBX exporter calls the gate when an assembly plan carries an explicit\n`body_reconstruction` object. Its shape is:\n\n```json\n{\n  "body_reconstruction": {\n    "workspace": "../asset-workspace",\n    "report": "../asset-workspace/body-reconstruction-report.json",\n    "artifacts": {\n      "report": "../asset-workspace/body-reconstruction-report.json",\n      "source_mesh": "../asset-workspace/source.obj",\n      "candidate_mesh": "../asset-workspace/candidate.obj",\n      "topology": "../asset-workspace/topology.json"\n    }\n  }\n}\n```\n\nPaths are resolved relative to the assembly plan unless absolute. `artifacts.report`\nmust be the same path as `report`. `--allow-unvalidated` does not bypass this gate.\nPlans without this object retain the existing behavior; they do not imply that a\nbody reconstruction check was run.

This is persistence and gate logic tested with synthetic files; it is not a
claim of validation on a real character or in Blender.
