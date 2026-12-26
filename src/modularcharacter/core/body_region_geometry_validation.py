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
