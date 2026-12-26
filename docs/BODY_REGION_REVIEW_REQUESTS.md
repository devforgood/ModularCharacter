# Body-region review requests

`modularcharacter.core.review.body_reconstruction.body_region_request` adapts one region in a schema 1.1 Body Reconstruction report into the read-only request shape consumed by review clients. It identifies the region, carries its geometry findings, and binds the request identity to four caller-supplied SHA-256 digests: report, source mesh, candidate mesh and topology.

Only a `needs_review` geometry result with all four valid hashes is approvable. `failed` is never approvable; `candidate` is not a human-approval task. Missing or malformed artifact bindings fail closed. The request ID changes when any hash or finding changes. Existing approval records count as standing only when all four hashes and the accepted findings match exactly.

This is the Core request adapter, not yet a full ComfyUI integration. The caller must locate and hash the exact artifacts and persist the result through the dedicated body-region approval writer. The current run-level `reviews` / `decide` CLI and ComfyUI review panel are not modified by this slice; do not expose an approval button until those paths use this request adapter and the body-specific writer.
