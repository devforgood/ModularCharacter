# Body-region review and approval record

This contract records a review of one reconstructed body region. It is deliberately separate from pose, segmentation and assembly-validation approvals: a body region is identified within a reconstruction report and is bound to the exact report, source mesh, candidate mesh and topology examined.

## Record contract

`modularcharacter.core.approval.body_reconstruction.make_body_region_approval` accepts only a region whose `geometry_validation.status` is `needs_review`. A `candidate` has nothing to approve; a `failed` result cannot be waived. The record includes the region ID, reviewer, decision time, kind, note, sorted review findings and four lowercase SHA-256 digests.

The four file labels are mandatory:

- `report`: the complete reconstruction report containing the region and findings;
- `source_mesh`: the immutable input mesh;
- `candidate_mesh`: the derived mesh actually inspected;
- `topology`: the topology binding used by the geometry checks.

`standing_body_region_approval` returns true only while the region ID, findings and all four current hashes still match. Any changed artifact or finding makes the approval stale. The helper records an approval; it does not authenticate the reviewer, mutate geometry, or authorize export by itself.

Schema: [body-region-approval.schema.json](../schemas/body-region-approval.schema.json).

## Integration boundary

This module is the Core record and the rule for when an approval is stale. Built on it:

- `body-region-approvals.json` and `body-region-decisions.json` in the workspace, and the export gate ([Body-region approval persistence and export gate](BODY_REGION_APPROVAL_STORE.md));
- `modularcharacter body-review list|decide`, and `reviews` / `decide` for a run made with `--body-reconstruction` ([Run](RUN.md#body-reconstruction-review-in-a-run));
- the ComfyUI review panel, through the same `reviews` / `decide` ([ComfyUI Extension](COMFYUI_EXTENSION.md)).

The assembly gives the body part the candidate's vertex positions ([Assembly](ASSEMBLY.md#body-candidate)), and an approval releases the export of it. A candidate with other vertices or faces than its source mesh fails the assembly: new surface cannot be carried over yet.

No Blender execution or real-character visual review is claimed by these pure-Python tests.
