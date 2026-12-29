"""Deterministic bounded harmonic displacement fields for body regions.

This pure-Python solver proposes vertex displacements only. It does not infer
anatomy, mutate meshes, create missing surfaces, or approve a reconstruction.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


Vector3 = tuple[float, float, float]


def _finite_positive(name: str, value: float) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite and greater than zero")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and greater than zero") from exc
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(f"{name} must be finite and greater than zero")
    return number


def _vector3(name: str, value: Sequence[float]) -> Vector3:
    if (isinstance(value, (str, bytes))
            or not isinstance(value, Sequence) or len(value) != 3):
        raise ValueError(f"{name} must contain exactly three coordinates")
    if any(isinstance(component, bool) for component in value):
        raise ValueError(f"{name} coordinates must be numeric, not boolean")
    try:
        result = tuple(float(component) for component in value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} coordinates must be numeric") from exc
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f"{name} must contain only finite coordinates")
    return result  # type: ignore[return-value]


def _norm(vector: Vector3) -> float:
    return math.sqrt(sum(component * component for component in vector))


def _index_set(name: str, values: Sequence[int]) -> set[int]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ValueError(f"{name} must be a sequence of vertex indices")
    result = set()
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must contain non-negative integer vertex indices")
        if value in result:
            raise ValueError(f"{name} contains duplicate vertex index {value}")
        result.add(value)
    return result


def _solve_harmonic(linked: list[list[int]], degree: list[float], pulled: list[float],
                    tolerance: float, max_iterations: int) -> tuple[list[float], int, bool]:
    """One coordinate of the field at the free vertices, by conjugate gradients.

    Solves `degree[i] * x[i] - sum(x[j] for j in linked[i]) = pulled[i]`: each value is
    the mean of its neighbours', `pulled` holding the sum over the fixed ones. It has
    converged when no value is further than `tolerance` from that mean, measured on the
    solution itself and not on the running residual, which rounding makes drift. Returns
    the values, the iterations used and whether they converged.
    """
    count = len(degree)
    values = [0.0] * count

    def left_over() -> list[float]:
        return [pulled[i] - degree[i] * values[i] + sum(values[j] for j in linked[i])
                for i in range(count)]

    def small(residual: list[float]) -> bool:
        return all(abs(residual[i]) <= tolerance * degree[i] for i in range(count))

    residual, used = left_over(), 0
    while not small(residual):
        scaled = [residual[i] / degree[i] for i in range(count)]
        direction = scaled
        strength = math.fsum(a * b for a, b in zip(residual, scaled, strict=True))
        while not small(residual):
            if used >= max_iterations:
                return values, used, False
            used += 1
            across = [degree[i] * direction[i] - sum(direction[j] for j in linked[i])
                      for i in range(count)]
            curvature = math.fsum(a * b for a, b in zip(direction, across, strict=True))
            if not curvature > 0.0:        # nothing left that numbers this small can tell
                return values, used, False
            step = strength / curvature
            values = [a + step * b for a, b in zip(values, direction, strict=True)]
            residual = [a - step * b for a, b in zip(residual, across, strict=True)]
            scaled = [residual[i] / degree[i] for i in range(count)]
            before, strength = strength, math.fsum(
                a * b for a, b in zip(residual, scaled, strict=True))
            direction = [a + strength / before * b
                         for a, b in zip(scaled, direction, strict=True)]
        residual = left_over()             # and once more from here if it only seemed small
    return values, used, True


def solve_bounded_region_displacement(
    source_vertices: Sequence[Sequence[float]],
    region_vertex_indices: Sequence[int],
    adjacency_edges: Sequence[Sequence[int]],
    anchor_displacements: Mapping[int, Sequence[float]],
    *,
    protected_vertex_indices: Sequence[int] = (),
    max_displacement: float = 0.05,
    tolerance: float = 1e-10,
    max_iterations: int = 5000,
) -> dict:
    """Solve a region-local harmonic displacement field with fixed constraints.

    Anchor displacements are hard constraints. Protected vertices are fixed at
    zero displacement. Every other region vertex takes the mean of its
    neighbours in the supplied undirected, unweighted graph. That is one sparse
    linear system, solved by deterministic conjugate gradients until no vertex is
    further than `tolerance` from that mean. A field that has not got there within
    `max_iterations` comes back as `needs_review`. Every connected component must
    contain an anchor; unsupported components fail closed instead of being
    extrapolated.

    The returned coordinates are a candidate copy. Inputs are never mutated.
    """
    limit = _finite_positive("max_displacement", max_displacement)
    epsilon = _finite_positive("tolerance", tolerance)
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if (isinstance(source_vertices, (str, bytes))
            or not isinstance(source_vertices, Sequence) or not source_vertices):
        raise ValueError("source_vertices must be a non-empty sequence")
    if not isinstance(anchor_displacements, Mapping):
        raise ValueError("anchor_displacements must be a mapping")
    if (isinstance(adjacency_edges, (str, bytes))
            or not isinstance(adjacency_edges, Sequence)):
        raise ValueError("adjacency_edges must be a sequence")

    vertices = [_vector3(f"source vertex {index}", point)
                for index, point in enumerate(source_vertices)]
    region = _index_set("region_vertex_indices", region_vertex_indices)
    if not region:
        raise ValueError("region_vertex_indices must not be empty")
    if any(index >= len(vertices) for index in region):
        raise ValueError("region contains an out-of-range vertex index")

    protected = _index_set("protected_vertex_indices", protected_vertex_indices)
    if not protected.issubset(region):
        raise ValueError("protected vertices must belong to the fitted region")

    anchors: dict[int, Vector3] = {}
    for index, displacement in anchor_displacements.items():
        if isinstance(index, bool) or not isinstance(index, int) or index not in region:
            raise ValueError(f"anchor vertex {index!r} is not in the fitted region")
        if index in protected:
            raise ValueError(f"anchor vertex {index} is protected")
        vector = _vector3(f"anchor displacement {index}", displacement)
        if _norm(vector) > limit:
            raise ValueError(f"anchor vertex {index} exceeds max_displacement")
        anchors[index] = vector
    if not anchors:
        raise ValueError("at least one displacement anchor is required")

    neighbors = {index: set() for index in region}
    seen_edges = set()
    for edge in adjacency_edges:
        if (isinstance(edge, (str, bytes))
                or not isinstance(edge, Sequence) or len(edge) != 2):
            raise ValueError("each adjacency edge must contain two vertex indices")
        left, right = edge
        if (isinstance(left, bool) or isinstance(right, bool)
                or not isinstance(left, int) or not isinstance(right, int)):
            raise ValueError("adjacency edge indices must be integers")
        if left == right:
            raise ValueError("self-edges are not allowed")
        if left not in region or right not in region:
            raise ValueError("adjacency edges must stay inside the fitted region")
        key = (min(left, right), max(left, right))
        if key in seen_edges:
            raise ValueError(f"duplicate adjacency edge {key}")
        seen_edges.add(key)
        neighbors[left].add(right)
        neighbors[right].add(left)

    # Reject disconnected islands without an observed displacement anchor.
    unseen = set(region)
    while unseen:
        start = min(unseen)
        component = set()
        stack = [start]
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            unseen.discard(current)
            stack.extend(sorted(neighbors[current] - component, reverse=True))
        if not component.intersection(anchors):
            raise ValueError("every connected region component requires an anchor")

    fixed = set(anchors) | protected
    displacement: dict[int, Vector3] = {
        index: (anchors[index] if index in anchors else (0.0, 0.0, 0.0))
        for index in fixed
    }
    for index in region - fixed:
        displacement[index] = (0.0, 0.0, 0.0)

    # A component without a free vertex has nothing to solve; every other free vertex
    # reaches an anchor, so the system below is symmetric positive definite.
    free = sorted(region - fixed)
    slot = {index: position for position, index in enumerate(free)}
    linked = [sorted(slot[other] for other in neighbors[index] if other in slot)
              for index in free]
    degree = [float(len(neighbors[index])) for index in free]
    solved, iterations, converged = [], 0, True
    for axis in range(3):
        pulled = [math.fsum(displacement[other][axis] for other in sorted(neighbors[index])
                            if other in fixed) for index in free]
        values, used, settled = _solve_harmonic(
            linked, degree, pulled, epsilon / 2.0, max_iterations)
        solved.append(values)
        iterations = max(iterations, used)
        converged = converged and settled
    for position, index in enumerate(free):
        vector = (solved[0][position], solved[1][position], solved[2][position])
        size = _norm(vector)
        if not converged and size > limit:
            # An unfinished solution may overshoot, which the finished one cannot. It
            # goes to review as it is, but never further than anything was allowed to.
            vector = tuple(component * limit / size for component in vector)
        displacement[index] = vector

    moved = {index: displacement[index] for index in sorted(region)}
    magnitudes = [_norm(vector) for vector in moved.values()]
    if any(value > limit + epsilon for value in magnitudes):
        raise ArithmeticError("solved displacement exceeded max_displacement")
    output_vertices = [list(point) for point in vertices]
    for index, vector in moved.items():
        output_vertices[index] = [vertices[index][axis] + vector[axis] for axis in range(3)]

    boundary_error = max((_norm(moved[index]) for index in protected), default=0.0)
    return {
        "status": "candidate" if converged else "needs_review",
        "method": "bounded_harmonic_region_field_v2",
        "vertices": output_vertices,
        "region_vertex_indices": sorted(region),
        "anchor_vertex_indices": sorted(anchors),
        "protected_vertex_indices": sorted(protected),
        "changed_vertex_count": sum(_norm(vector) > epsilon for vector in moved.values()),
        "max_displacement": max(magnitudes, default=0.0),
        "mean_displacement": sum(magnitudes) / len(magnitudes),
        "protected_boundary_max_displacement": boundary_error,
        "iterations": iterations,
        "converged": converged,
        "limitations": [
            "candidate_only_requires_human_approval",
            "graph_harmonic_interpolation_not_anatomical_inference",
            "unweighted_graph_ignores_edge_lengths",
            "does_not_detect_face_foldovers_or_self_intersections",
            "does_not_generate_missing_surfaces",
        ],
    }


def bind_displacement_candidate(
    displacement_result: Mapping,
    *,
    asset_sha256: str,
    topology_sha256: str,
    expected_vertex_count: int,
) -> dict:
    """Adapt a core field result to the Blender displacement adapter contract.

    Hashes must be computed by the caller from the exact source asset and mesh
    topology. This function binds provenance; it does not calculate or verify
    those hashes and does not approve the candidate.
    """
    import re

    if not isinstance(displacement_result, Mapping):
        raise ValueError("displacement_result must be a mapping")
    if displacement_result.get("status") not in {"candidate", "needs_review"}:
        raise ValueError("only candidate or needs_review fields can be bound")
    for name, value in (
        ("asset_sha256", asset_sha256),
        ("topology_sha256", topology_sha256),
    ):
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
    if (isinstance(expected_vertex_count, bool)
            or not isinstance(expected_vertex_count, int)
            or expected_vertex_count < 1):
        raise ValueError("expected_vertex_count must be a positive integer")
    vertices = displacement_result.get("vertices")
    if not isinstance(vertices, Sequence) or isinstance(vertices, (str, bytes)):
        raise ValueError("displacement_result.vertices must be a sequence")
    if len(vertices) != expected_vertex_count:
        raise ValueError("displacement vertex count does not match source binding")
    copied_vertices = []
    for index, point in enumerate(vertices):
        copied_vertices.append(list(_vector3(f"derived vertex {index}", point)))
    protected = displacement_result.get("protected_vertex_indices", [])
    protected_indices = sorted(_index_set("protected_vertex_indices", protected))
    if any(index >= expected_vertex_count for index in protected_indices):
        raise ValueError("protected vertex index is outside the source binding")
    return {
        "status": displacement_result["status"],
        "mesh_binding": {
            "asset_sha256": asset_sha256,
            "topology_sha256": topology_sha256,
            "vertex_count": expected_vertex_count,
        },
        "derived_vertices": copied_vertices,
        "protected_vertex_indices": protected_indices,
        "field_method": displacement_result.get("method"),
        "field_iterations": displacement_result.get("iterations"),
        "field_converged": displacement_result.get("converged"),
    }
