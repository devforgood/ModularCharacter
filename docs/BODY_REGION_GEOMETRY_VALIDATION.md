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


## Triangle topology checks

`validate_triangle_topology` performs a combinatorial surface check using
triangle edge incidence and directed winding:

- Edges used by more than two triangles are reported as non-manifold.
- Two adjacent faces traversing their shared edge in the same direction are
  reported as inconsistent winding.
- Boundary edges are counted and reported. They are allowed by default because
  partial body surfaces may be open; callers can make them review-blocking.
- Duplicate faces and isolated vertices are rejected or reported.

This is not a complete mathematical manifold proof: it does not inspect each
vertex's link neighbourhood, detect geometric self-intersections, or validate
face area. The Blender adapter's BVH checks and visual review remain necessary.


## Vertex-link neighbourhood checks

`validate_vertex_links` checks the local combinatorial neighbourhood around
each vertex. A valid interior vertex has one cycle in its link graph; a valid
boundary vertex has one path. Disconnected fans (including bow-tie vertices)
and branching/otherwise invalid link graphs require review. This supplements
edge-incidence checks, which alone can miss two surface fans touching only at
one vertex.

This remains a triangle-complex check. It does not detect geometric
self-intersections, degenerate face area, or normal inversion.
