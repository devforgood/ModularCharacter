"""Topology and geometric-intersection audit for body-prior candidates.

The audit is Blender-independent and never modifies its input. Triangle intersection
uses an AABB sweep followed by a separating-axis test; face pairs sharing a vertex
are treated as adjacent and excluded. Results remain unapproved.
"""
from __future__ import annotations

import math
from collections import Counter
from pathlib import Path
from typing import Any

from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.inspection.files import sha256_file


class BodyPriorMeshValidationError(ValueError):
    """A candidate mesh cannot be audited safely."""


def _sub(left: tuple[float, float, float], right: tuple[float, float, float]):
    return tuple(left[i] - right[i] for i in range(3))


def _cross(left: tuple[float, float, float], right: tuple[float, float, float]):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(left[i] * right[i] for i in range(3))


def _triangles_intersect(
    left: tuple[tuple[float, float, float], ...],
    right: tuple[tuple[float, float, float], ...],
    tolerance: float,
) -> bool:
    left_edges = tuple(_sub(left[(i + 1) % 3], left[i]) for i in range(3))
    right_edges = tuple(_sub(right[(i + 1) % 3], right[i]) for i in range(3))
    left_normal = _cross(left_edges[0], left_edges[1])
    right_normal = _cross(right_edges[0], right_edges[1])
    axes = [left_normal, right_normal]
    # For coplanar triangles, edge cross edge axes collapse to the shared
    # plane normal. In-plane edge normals are also required to separate them.
    axes.extend(_cross(left_normal, edge) for edge in left_edges)
    axes.extend(_cross(right_normal, edge) for edge in right_edges)
    axes.extend(_cross(a, b) for a in left_edges for b in right_edges)
    for axis in axes:
        length_sq = _dot(axis, axis)
        if length_sq <= tolerance * tolerance:
            continue
        left_projection = [_dot(point, axis) for point in left]
        right_projection = [_dot(point, axis) for point in right]
        margin = tolerance * math.sqrt(length_sq)
        if (
            max(left_projection) < min(right_projection) - margin
            or max(right_projection) < min(left_projection) - margin
        ):
            return False
    return True


def _self_intersections(
    vertices: list[tuple[float, float, float]],
    faces: list[tuple[int, int, int]],
    tolerance: float = 1e-10,
) -> list[tuple[int, int]]:
    """Find non-adjacent intersecting triangle pairs using sweep-and-prune AABBs."""
    records = []
    for face_index, face in enumerate(faces):
        points = tuple(vertices[index] for index in face)
        records.append((
            min(point[0] for point in points),
            max(point[0] for point in points),
            tuple(min(point[axis] for point in points) for axis in range(3)),
            tuple(max(point[axis] for point in points) for axis in range(3)),
            face_index,
            face,
            points,
        ))
    records.sort(key=lambda item: item[0])
    active = []
    intersections = []
    for record in records:
        min_x, _max_x, mins, maxs, face_index, face, points = record
        active = [other for other in active if other[1] >= min_x - tolerance]
        for other in active:
            _, _, other_mins, other_maxs, other_index, other_face, other_points = other
            if set(face).intersection(other_face):
                continue
            if any(
                maxs[axis] < other_mins[axis] - tolerance
                or other_maxs[axis] < mins[axis] - tolerance
                for axis in (1, 2)
            ):
                continue
            if _triangles_intersect(points, other_points, tolerance):
                intersections.append((min(other_index, face_index), max(other_index, face_index)))
        active.append(record)
    return intersections


def validate_body_prior_mesh_topology(mesh_path: Path) -> dict[str, Any]:
    """Return a hash-bound topology and self-intersection audit."""
    mesh_path = Path(mesh_path).expanduser().resolve()
    if not mesh_path.is_file():
        raise BodyPriorMeshValidationError("candidate mesh file does not exist")
    try:
        vertices, faces = _read_ascii_ply(mesh_path)
    except (OSError, ValueError) as error:
        raise BodyPriorMeshValidationError(f"candidate mesh cannot be parsed: {error}") from error

    edge_counts: Counter[tuple[int, int]] = Counter()
    canonical_faces: set[tuple[int, int, int]] = set()
    duplicate_face_count = 0
    zero_area_face_indices: list[int] = []
    parent = list(range(len(vertices)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for face_index, face in enumerate(faces):
        canonical = tuple(sorted(face))
        if canonical in canonical_faces:
            duplicate_face_count += 1
        canonical_faces.add(canonical)
        a, b, c = (vertices[index] for index in face)
        area_twice = math.sqrt(_dot(_cross(_sub(b, a), _sub(c, a)), _cross(_sub(b, a), _sub(c, a))))
        if not math.isfinite(area_twice) or area_twice <= 1e-12:
            zero_area_face_indices.append(face_index)
        for left, right in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            edge_counts[tuple(sorted((left, right)))] += 1
            union(left, right)

    boundary_edges = [edge for edge, count in edge_counts.items() if count == 1]
    non_manifold_edges = [edge for edge, count in edge_counts.items() if count > 2]
    used_vertices = {index for face in faces for index in face}
    components = {find(index) for index in used_vertices}
    intersections = _self_intersections(vertices, faces)
    topology_valid = (
        duplicate_face_count == 0
        and not zero_area_face_indices
        and not non_manifold_edges
        and not intersections
    )
    return {
        "schema_version": "1.1",
        "status": "needs_review",
        "approval_ready": False,
        "method": "body_prior_topology_and_triangle_sat_audit_v2",
        "mesh": {
            "file": mesh_path.name,
            "sha256": sha256_file(mesh_path),
            "vertex_count": len(vertices),
            "triangle_count": len(faces),
        },
        "topology": {
            "topology_valid": topology_valid,
            "unique_edge_count": len(edge_counts),
            "boundary_edge_count": len(boundary_edges),
            "non_manifold_edge_count": len(non_manifold_edges),
            "duplicate_face_count": duplicate_face_count,
            "zero_area_face_count": len(zero_area_face_indices),
            "connected_component_count": len(components),
            "unused_vertex_count": len(vertices) - len(used_vertices),
            "self_intersection_pair_count": len(intersections),
            "boundary_edges_sample": [list(edge) for edge in boundary_edges[:100]],
            "non_manifold_edges_sample": [list(edge) for edge in non_manifold_edges[:100]],
            "zero_area_face_indices_sample": zero_area_face_indices[:100],
            "self_intersection_face_pairs_sample": [list(pair) for pair in intersections[:100]],
        },
        "review_reasons": [
            "boundary edges are reported and are not automatically stitched",
            "self-intersection test excludes face pairs sharing a vertex and uses a numeric tolerance",
            "surface normal continuity, UVs, materials, skin weights and anatomical coverage are not validated",
            "human review is required; this report is not an approval",
        ],
    }
