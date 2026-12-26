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

This slice establishes the Core record and stale-approval rule. It does **not yet** add a CLI command, persistence file, ComfyUI route/panel action, or a reconstruction export gate. The existing `reviews` / `decide` interface currently supports pose, segmentation and assembly validation requests only. Those integrations must be added before this record can be created from the ComfyUI review panel or used to release a reconstructed body.

No Blender execution or real-character visual review is claimed by these pure-Python tests.
