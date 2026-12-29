# Bounded body-region displacement field

Issue: https://github.com/devforgood/ModularCharacter/issues/38

The pure-Python core exposes a deterministic graph-harmonic displacement proposal
for an already identified region. It is an intermediate fitting primitive, not a
body reconstruction system.

## Contract

- Input source vertices are read-only; output coordinates are a separate copy.
- The caller supplies the region vertex IDs, undirected adjacency edges, sparse
  per-vertex displacement anchors, and protected boundary vertices.
- Anchor displacements are hard constraints. Protected vertices remain at exactly
  zero displacement.
- Every other vertex takes the mean of its neighbours in the supplied graph. That is
  one sparse linear system, solved by conjugate gradients (method
  `bounded_harmonic_region_field_v2`). Version 1 averaged step by step for at most 500
  rounds, which was not enough from about 900 vertices on.
- `tolerance` (1e-10) is how far a vertex may be from that mean at the end, measured on
  the solution. A field that has not got there within `max_iterations` (5,000) is
  `needs_review`, and no vertex of it goes further than `max_displacement`.
- Every connected component must contain an anchor. Unsupported components fail
  closed rather than receiving guessed motion.
- Anchor magnitudes and the resulting field are bounded by `max_displacement`.
- A fixed starting point, limits and sorted vertex traversal make results
  deterministic for identical inputs.

## Deliberate limitations

This is unweighted graph-harmonic interpolation. It does not calculate anchors
from anatomy, perform ARAP/deformation-energy optimization, infer hidden surfaces,
detect triangle foldovers or self-intersections, or write Blender meshes. The
Blender adapter remains responsible for applying a reviewed candidate to a
derived mesh and validating topology/attributes. A candidate is never approval;
human review remains mandatory.

## Validation

The pure-Python tests cover bounded interpolation, exact protected-boundary
preservation, deterministic output, input immutability, unsupported disconnected
components, invalid constraints, non-convergence review status, and sheets of up to
3,600 vertices against the field known for them. These tests
use synthetic graphs and are not a substitute for licensed character visual
validation or Blender headless geometry tests.


## Blender adapter payload binding

`bind_displacement_candidate` converts the solver's `vertices` result into the
existing Blender adapter's `derived_vertices` + `mesh_binding` contract. The
caller must supply SHA-256 digests computed from the exact source asset and
topology, plus the expected source vertex count. The helper validates digest
format and count but does not calculate or authenticate the hashes itself.
The adapter still compares these values against the actual Blender source mesh
before creating a duplicate. The returned payload remains a candidate and must
pass adapter geometry checks and human approval.


## Input validation hardening

The solver rejects malformed container types, boolean coordinates/limits, non-finite
numeric controls, invalid adjacency edge containers, and malformed protected-index
metadata before attempting interpolation. Invalid public inputs consistently raise
`ValueError` rather than leaking incidental `TypeError` exceptions. This hardening
does not change the solver method or imply anatomical accuracy.
