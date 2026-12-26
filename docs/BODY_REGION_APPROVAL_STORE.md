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
The export-gate helper is deliberately separate from the general FBX exporter:
until a pipeline plan carries an explicit body-reconstruction report and its
artifact bindings, no implicit discovery or approval is attempted. The helper
must be called by that pipeline integration before export.

This is persistence and gate logic tested with synthetic files; it is not a
claim of validation on a real character or in Blender.
