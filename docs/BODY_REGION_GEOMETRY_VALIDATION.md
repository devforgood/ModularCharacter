# Body-region geometry candidate validation

This pure-Python layer provides local geometric checks for a proposed deformed
triangle mesh. It is intentionally separate from field generation and Blender
mesh mutation.

## Checks

- Compare source and derived triangle normals. Faces whose normal turns
  orthogonal or reverses beyond the configured dot threshold require review.
- Detect source and derived triangles with area at or below a configurable
  epsilon.
- Measure the difference between endpoint displacement vectors on caller-
  supplied boundary edges. Edges over the configured discontinuity threshold
  require review.
- Validate vertex counts, finite coordinates, triangle/edge indices and
  duplicate topology records.

## Status semantics

The validators return `candidate` only when these local checks pass.
Any detected issue returns `needs_review`. A passing result is not proof of
global mesh validity or reconstruction correctness.

## Explicit limitations

The checks do not detect non-adjacent triangle self-intersections, manifold
violations, UV/material/normal attribute loss, skin-weight changes, or
surface-level tangent continuity. Boundary edges must be identified by the
caller. Blender adapter checks and licensed-asset visual review remain
mandatory before approval.
