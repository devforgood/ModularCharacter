# Body-region review requests

`modularcharacter.core.review.body_reconstruction.body_region_request` adapts one region in a schema 1.1 Body Reconstruction report into the read-only request shape consumed by review clients. It identifies the region, carries its geometry findings, and binds the request identity to four caller-supplied SHA-256 digests: report, source mesh, candidate mesh and topology.

Only a `needs_review` geometry result with all four valid hashes is approvable. `failed` is never approvable; `candidate` is not a human-approval task. Missing or malformed artifact bindings fail closed. The request ID changes when any hash or finding changes. Existing approval records count as standing only when all four hashes and the accepted findings match exactly.

This is the Core request adapter. `modularcharacter reviews` and `decide`, the ComfyUI review panel and `body-review list|decide` build their body-region requests with it, and the dedicated writer keeps the decisions: see [Body-region approval persistence and export gate](BODY_REGION_APPROVAL_STORE.md) and [Body reconstruction review in a run](RUN.md#body-reconstruction-review-in-a-run).
