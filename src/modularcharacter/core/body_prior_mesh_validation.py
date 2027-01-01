"""Topology audit for body-prior composite candidates.

This is a conservative, Blender-independent audit. It detects degenerate triangles,
duplicate faces, boundary edges, non-manifold edges and connected components. It
does not detect geometric self-intersections, repair seams, or approve a mesh.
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


def validate_body_prior_mesh_topology(mesh_path: Path) -> dict[str, Any]:
    """Return a hash-bound topology audit without modifying the candidate."""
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
        ab = tuple(b[i] - a[i] for i in range(3))
        ac = tuple(c[i] - a[i] for i in range(3))
        cross = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        area_twice = math.sqrt(sum(component * component for component in cross))
        if not math.isfinite(area_twice) or area_twice <= 1e-12:
            zero_area_face_indices.append(face_index)

        for left, right in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            edge_counts[tuple(sorted((left, right)))] += 1
            union(left, right)

    boundary_edges = [edge for edge, count in edge_counts.items() if count == 1]
    non_manifold_edges = [edge for edge, count in edge_counts.items() if count > 2]
    used_vertices = {index for face in faces for index in face}
    components = {find(index) for index in used_vertices}
    unused_vertex_count = len(vertices) - len(used_vertices)

    topology_valid = (
        duplicate_face_count == 0
        and not zero_area_face_indices
        and not non_manifold_edges
    )
    return {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "body_prior_edge_incidence_audit_v1",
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
            "unused_vertex_count": unused_vertex_count,
            "boundary_edges_sample": [list(edge) for edge in boundary_edges[:100]],
            "non_manifold_edges_sample": [list(edge) for edge in non_manifold_edges[:100]],
            "zero_area_face_indices_sample": zero_area_face_indices[:100],
        },
        "review_reasons": [
            "boundary edges are reported and are not automatically stitched",
            "geometric self-intersections and triangle-triangle distances are not tested",
            "surface normals, UVs, materials, skin weights and anatomical coverage are not validated",
            "human review is required; this report is not an approval",
        ],
    }
