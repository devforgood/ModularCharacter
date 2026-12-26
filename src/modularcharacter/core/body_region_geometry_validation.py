"""Pure-Python geometric safety checks for proposed body-region deformation."""
from __future__ import annotations

import math
from collections.abc import Sequence


Vector3 = tuple[float, float, float]


def _point(name: str, value: Sequence[float]) -> Vector3:
    if isinstance(value, (str, bytes)) or len(value) != 3:
        raise ValueError(f"{name} must contain exactly three coordinates")
    result = tuple(float(component) for component in value)
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f"{name} must contain only finite coordinates")
    return result  # type: ignore[return-value]


def _cross(a: Vector3, b: Vector3) -> Vector3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _subtract(a: Vector3, b: Vector3) -> Vector3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _length(value: Vector3) -> float:
    return math.sqrt(sum(component * component for component in value))


def _face_area_and_normal(vertices: Sequence[Vector3], face: tuple[int, int, int]):
    a, b, c = (vertices[index] for index in face)
    cross = _cross(_subtract(b, a), _subtract(c, a))
    magnitude = _length(cross)
    return magnitude * 0.5, cross


def validate_deformed_triangles(
    source_vertices: Sequence[Sequence[float]],
    derived_vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    *,
    area_epsilon: float = 1e-12,
    min_normal_dot: float = 1e-6,
) -> dict:
    """Compare source and derived triangle geometry without mutating either mesh.

    A face is flagged when its derived area is too small or its normal has
    rotated to an orthogonal/opposite direction relative to the source normal.
    This is a local orientation/degeneracy check, not a global intersection test.
    """
    if not math.isfinite(area_epsilon) or area_epsilon <= 0:
        raise ValueError("area_epsilon must be finite and greater than zero")
    if not math.isfinite(min_normal_dot) or not -1.0 <= min_normal_dot < 1.0:
        raise ValueError("min_normal_dot must be finite and in [-1, 1)")
    source = [_point(f"source vertex {i}", p) for i, p in enumerate(source_vertices)]
    derived = [_point(f"derived vertex {i}", p) for i, p in enumerate(derived_vertices)]
    if not source or len(source) != len(derived):
        raise ValueError("source and derived meshes must have the same non-zero vertex count")

    normalized_faces = []
    seen = set()
    for face_index, face in enumerate(triangles):
        if isinstance(face, (str, bytes)) or len(face) != 3:
            raise ValueError(f"triangle {face_index} must contain exactly three indices")
        if any(isinstance(i, bool) or not isinstance(i, int) for i in face):
            raise ValueError(f"triangle {face_index} indices must be integers")
        if len(set(face)) != 3:
            raise ValueError(f"triangle {face_index} contains repeated vertex indices")
        if any(i < 0 or i >= len(source) for i in face):
            raise ValueError(f"triangle {face_index} contains an out-of-range index")
        key = tuple(sorted(face))
        if key in seen:
            raise ValueError(f"duplicate triangle {key}")
        seen.add(key)
        normalized_faces.append(tuple(face))
    if not normalized_faces:
        raise ValueError("at least one triangle is required")

    degenerate_source = []
    degenerate_derived = []
    flipped = []
    face_metrics = []
    for index, face in enumerate(normalized_faces):
        source_area, source_normal = _face_area_and_normal(source, face)
        derived_area, derived_normal = _face_area_and_normal(derived, face)
        if source_area <= area_epsilon:
            degenerate_source.append(index)
            continue
        if derived_area <= area_epsilon:
            degenerate_derived.append(index)
            face_metrics.append({
                "face_index": index, "source_area": source_area,
                "derived_area": derived_area, "normal_dot": None,
            })
            continue
        dot = sum(source_normal[axis] * derived_normal[axis] for axis in range(3))
        normal_dot = dot / (_length(source_normal) * _length(derived_normal))
        if normal_dot <= min_normal_dot:
            flipped.append(index)
        face_metrics.append({
            "face_index": index, "source_area": source_area,
            "derived_area": derived_area, "normal_dot": normal_dot,
        })

    issues = []
    if degenerate_source:
        issues.append("source_contains_degenerate_triangles")
    if degenerate_derived:
        issues.append("derived_contains_degenerate_triangles")
    if flipped:
        issues.append("triangle_orientation_changed")
    return {
        "status": "candidate" if not issues else "needs_review",
        "triangle_count": len(normalized_faces),
        "degenerate_source_face_indices": degenerate_source,
        "degenerate_derived_face_indices": degenerate_derived,
        "orientation_changed_face_indices": flipped,
        "face_metrics": face_metrics,
        "review_reasons": issues,
        "limitations": [
            "does_not_detect_non_adjacent_triangle_self_intersections",
            "does_not_validate_manifoldness_or_uvs",
            "local_face_normal_comparison_only",
            "requires_human_visual_review",
        ],
    }


def validate_boundary_displacement(
    source_vertices: Sequence[Sequence[float]],
    derived_vertices: Sequence[Sequence[float]],
    boundary_edges: Sequence[Sequence[int]],
    *,
    max_endpoint_displacement_delta: float = 0.01,
) -> dict:
    """Measure displacement discontinuity along caller-identified seam edges."""
    if (not math.isfinite(max_endpoint_displacement_delta)
            or max_endpoint_displacement_delta < 0):
        raise ValueError("max_endpoint_displacement_delta must be finite and non-negative")
    source = [_point(f"source vertex {i}", p) for i, p in enumerate(source_vertices)]
    derived = [_point(f"derived vertex {i}", p) for i, p in enumerate(derived_vertices)]
    if not source or len(source) != len(derived):
        raise ValueError("source and derived meshes must have the same non-zero vertex count")

    seen = set()
    violations = []
    metrics = []
    for edge_index, edge in enumerate(boundary_edges):
        if isinstance(edge, (str, bytes)) or len(edge) != 2:
            raise ValueError(f"boundary edge {edge_index} must contain two indices")
        left, right = edge
        if (isinstance(left, bool) or isinstance(right, bool)
                or not isinstance(left, int) or not isinstance(right, int)):
            raise ValueError("boundary edge indices must be integers")
        if left == right or min(left, right) < 0 or max(left, right) >= len(source):
            raise ValueError(f"boundary edge {edge_index} has invalid vertex indices")
        key = (min(left, right), max(left, right))
        if key in seen:
            raise ValueError(f"duplicate boundary edge {key}")
        seen.add(key)
        left_delta = _subtract(derived[left], source[left])
        right_delta = _subtract(derived[right], source[right])
        discontinuity = _length(_subtract(left_delta, right_delta))
        metrics.append({"edge": [left, right], "displacement_delta": discontinuity})
        if discontinuity > max_endpoint_displacement_delta:
            violations.append(edge_index)

    return {
        "status": "candidate" if not violations else "needs_review",
        "boundary_edge_count": len(metrics),
        "violating_boundary_edge_indices": violations,
        "max_displacement_delta": max(
            (item["displacement_delta"] for item in metrics), default=0.0
        ),
        "edge_metrics": metrics,
        "review_reasons": (
            ["boundary_displacement_discontinuity"] if violations else []
        ),
        "limitations": [
            "boundary_edges_must_be_supplied_by_caller",
            "does_not_measure_surface_tangent_or_normal_continuity",
            "requires_human_visual_review",
        ],
    }


def validate_triangle_topology(
    vertex_count: int,
    triangles: Sequence[Sequence[int]],
    *,
    allow_boundary_edges: bool = True,
) -> dict:
    """Validate edge incidence and winding for a triangle-only surface.

    Open boundaries are reported and may be allowed because partial body
    surfaces can legitimately be open. Edges used by more than two faces,
    inconsistent winding across a shared edge, duplicate faces, and isolated
    vertices require review. This is a combinatorial check, not a geometric
    self-intersection or manifold-neighbourhood proof.
    """
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, int) or vertex_count < 3:
        raise ValueError("vertex_count must be an integer >= 3")
    if not isinstance(allow_boundary_edges, bool):
        raise ValueError("allow_boundary_edges must be a boolean")

    edge_uses: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    seen_faces: set[tuple[int, int, int]] = set()
    used_vertices: set[int] = set()
    face_count = 0
    for face_index, face in enumerate(triangles):
        if isinstance(face, (str, bytes)) or len(face) != 3:
            raise ValueError(f"triangle {face_index} must contain exactly three indices")
        if any(isinstance(i, bool) or not isinstance(i, int) for i in face):
            raise ValueError(f"triangle {face_index} indices must be integers")
        a, b, c = face
        if len({a, b, c}) != 3:
            raise ValueError(f"triangle {face_index} contains repeated vertex indices")
        if min(a, b, c) < 0 or max(a, b, c) >= vertex_count:
            raise ValueError(f"triangle {face_index} contains an out-of-range index")
        canonical = tuple(sorted((a, b, c)))
        if canonical in seen_faces:
            raise ValueError(f"duplicate triangle {canonical}")
        seen_faces.add(canonical)
        used_vertices.update((a, b, c))
        for start, end in ((a, b), (b, c), (c, a)):
            key = (min(start, end), max(start, end))
            direction = 1 if start < end else -1
            edge_uses.setdefault(key, []).append((face_index, direction, start))
        face_count += 1

    if face_count == 0:
        raise ValueError("at least one triangle is required")

    boundary_edges = []
    non_manifold_edges = []
    inconsistent_winding_edges = []
    for edge, uses in sorted(edge_uses.items()):
        if len(uses) == 1:
            boundary_edges.append(list(edge))
        elif len(uses) > 2:
            non_manifold_edges.append({
                "edge": list(edge),
                "face_indices": [use[0] for use in uses],
                "face_use_count": len(uses),
            })
        elif uses[0][1] == uses[1][1]:
            inconsistent_winding_edges.append({
                "edge": list(edge),
                "face_indices": [uses[0][0], uses[1][0]],
            })

    isolated_vertices = sorted(set(range(vertex_count)) - used_vertices)
    reasons = []
    if non_manifold_edges:
        reasons.append("edge_used_by_more_than_two_faces")
    if inconsistent_winding_edges:
        reasons.append("inconsistent_adjacent_face_winding")
    if isolated_vertices:
        reasons.append("isolated_vertices")
    if boundary_edges and not allow_boundary_edges:
        reasons.append("boundary_edges_not_allowed")

    return {
        "status": "candidate" if not reasons else "needs_review",
        "vertex_count": vertex_count,
        "triangle_count": face_count,
        "unique_edge_count": len(edge_uses),
        "boundary_edge_count": len(boundary_edges),
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold_edges,
        "inconsistent_winding_edges": inconsistent_winding_edges,
        "isolated_vertex_indices": isolated_vertices,
        "review_reasons": reasons,
        "limitations": [
            "boundary_edges_are_allowed_by_default_for_open_surfaces",
            "does_not_detect_geometric_self_intersections",
            "does_not_prove_vertex_link_neighbourhood_manifoldness",
            "does_not_check_surface_normals_or_degenerate_triangle_area",
            "requires_human_review_for_candidate_geometry",
        ],
    }


def validate_vertex_links(
    vertex_count: int,
    triangles: Sequence[Sequence[int]],
) -> dict:
    """Check that each used vertex has one path or cycle as its triangle link.

    For a 2-manifold triangle surface, an interior vertex link is one cycle
    and a boundary vertex link is one path. Disconnected or branching links
    expose bow-tie vertices and other non-manifold neighbourhoods that edge
    incidence alone can miss.
    """
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, int) or vertex_count < 3:
        raise ValueError("vertex_count must be an integer >= 3")

    links: dict[int, dict[int, set[int]]] = {index: {} for index in range(vertex_count)}
    seen_faces: set[tuple[int, int, int]] = set()
    for face_index, face in enumerate(triangles):
        if isinstance(face, (str, bytes)) or len(face) != 3:
            raise ValueError(f"triangle {face_index} must contain exactly three indices")
        if any(isinstance(i, bool) or not isinstance(i, int) for i in face):
            raise ValueError(f"triangle {face_index} indices must be integers")
        a, b, c = face
        if len({a, b, c}) != 3:
            raise ValueError(f"triangle {face_index} contains repeated vertex indices")
        if min(a, b, c) < 0 or max(a, b, c) >= vertex_count:
            raise ValueError(f"triangle {face_index} contains an out-of-range index")
        canonical = tuple(sorted((a, b, c)))
        if canonical in seen_faces:
            raise ValueError(f"duplicate triangle {canonical}")
        seen_faces.add(canonical)
        for center, left, right in ((a, b, c), (b, c, a), (c, a, b)):
            links[center].setdefault(left, set()).add(right)
            links[center].setdefault(right, set()).add(left)

    if not seen_faces:
        raise ValueError("at least one triangle is required")

    isolated = []
    invalid = []
    summaries = []
    for vertex, graph in links.items():
        if not graph:
            isolated.append(vertex)
            continue
        unseen = set(graph)
        components = []
        while unseen:
            start = min(unseen)
            stack = [start]
            component = set()
            unseen.remove(start)
            while stack:
                current = stack.pop()
                component.add(current)
                for neighbour in graph[current]:
                    if neighbour in unseen:
                        unseen.remove(neighbour)
                        stack.append(neighbour)
            components.append(component)

        degrees = [len(graph[node]) for node in graph]
        endpoints = sum(degree == 1 for degree in degrees)
        is_cycle = all(degree == 2 for degree in degrees)
        is_path = endpoints == 2 and all(1 <= degree <= 2 for degree in degrees)
        reasons = []
        if len(components) != 1:
            reasons.append("disconnected_vertex_link")
        if not (is_cycle or is_path):
            reasons.append("vertex_link_is_not_single_path_or_cycle")
        if reasons:
            invalid.append({
                "vertex_index": vertex,
                "component_count": len(components),
                "component_sizes": sorted(len(component) for component in components),
                "degree_histogram": {
                    str(degree): degrees.count(degree) for degree in sorted(set(degrees))
                },
                "reasons": reasons,
            })
        summaries.append({
            "vertex_index": vertex,
            "link_component_count": len(components),
            "link_type": "cycle" if is_cycle and len(components) == 1
                         else "path" if is_path and len(components) == 1
                         else "invalid",
        })

    reasons = []
    if isolated:
        reasons.append("isolated_vertices")
    if invalid:
        reasons.append("invalid_vertex_links")
    return {
        "status": "candidate" if not reasons else "needs_review",
        "vertex_count": vertex_count,
        "checked_vertex_count": vertex_count - len(isolated),
        "isolated_vertex_indices": isolated,
        "invalid_vertex_links": invalid,
        "vertex_link_summaries": summaries,
        "review_reasons": reasons,
        "limitations": [
            "checks combinatorial triangle links only",
            "does_not_detect_geometric_self_intersections",
            "does_not_validate_triangle_area_or_normal_orientation",
            "requires_human_review_for_candidate_geometry",
        ],
    }
