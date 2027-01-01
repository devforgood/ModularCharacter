"""Deterministic discovery of closed manifold boundary loops."""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.inspection.files import sha256_file


class BodyPriorBoundaryError(ValueError):
    """A boundary-loop discovery request cannot be completed safely."""


def discover_body_prior_boundary_loops(mesh_path: Path) -> dict[str, Any]:
    """Discover closed boundary components without modifying the input mesh.

    Components with branching or open-chain vertices are reported separately and
    never converted into candidate loops. Loop winding is canonicalized by
    starting at the smallest vertex index and selecting the lexicographically
    smaller of the two possible directions.
    """
    mesh = Path(mesh_path).expanduser().resolve()
    if not mesh.is_file():
        raise BodyPriorBoundaryError("mesh must exist")

    try:
        vertices, faces = _read_ascii_ply(mesh)
    except (OSError, ValueError) as error:
        raise BodyPriorBoundaryError(f"cannot read mesh: {error}") from error

    edge_counts: dict[tuple[int, int], int] = defaultdict(int)
    for face in faces:
        for start, end in (
            (face[0], face[1]),
            (face[1], face[2]),
            (face[2], face[0]),
        ):
            edge_counts[tuple(sorted((start, end)))] += 1

    boundary_edges = [edge for edge, count in edge_counts.items() if count == 1]
    adjacency: dict[int, set[int]] = defaultdict(set)
    for left, right in boundary_edges:
        adjacency[left].add(right)
        adjacency[right].add(left)

    unseen = set(adjacency)
    loops: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    while unseen:
        seed = min(unseen)
        component: set[int] = set()
        pending = [seed]
        while pending:
            current = pending.pop()
            if current in component:
                continue
            component.add(current)
            pending.extend(adjacency[current] - component)
        unseen.difference_update(component)

        invalid_degrees = sorted(
            (index, len(adjacency[index]))
            for index in component
            if len(adjacency[index]) != 2
        )
        if invalid_degrees:
            rejected.append({
                "vertex_indices": sorted(component),
                "reason": "boundary component is open or branched",
                "invalid_vertex_degrees": [
                    {"vertex_index": index, "degree": degree}
                    for index, degree in invalid_degrees
                ],
            })
            continue

        start = min(component)
        first = min(adjacency[start])
        ordered = [start, first]
        previous, current = start, first
        while True:
            following = next(
                neighbor for neighbor in adjacency[current]
                if neighbor != previous
            )
            if following == start:
                break
            if following in ordered:
                rejected.append({
                    "vertex_indices": sorted(component),
                    "reason": "boundary traversal repeated a vertex before closure",
                })
                ordered = []
                break
            ordered.append(following)
            previous, current = current, following

        if not ordered:
            continue
        if set(ordered) != component or len(ordered) < 3:
            rejected.append({
                "vertex_indices": sorted(component),
                "reason": "boundary traversal did not cover one simple loop",
            })
            continue

        reverse = [start, *reversed(ordered[1:])]
        if tuple(reverse) < tuple(ordered):
            ordered = reverse

        points = [vertices[index] for index in ordered]
        perimeter = sum(
            math.dist(points[index], points[(index + 1) % len(points)])
            for index in range(len(points))
        )
        centroid = [
            sum(point[axis] for point in points) / len(points)
            for axis in range(3)
        ]
        bounds = {
            "min": [min(point[axis] for point in points) for axis in range(3)],
            "max": [max(point[axis] for point in points) for axis in range(3)],
        }
        loops.append({
            "vertex_indices": ordered,
            "vertex_count": len(ordered),
            "perimeter": perimeter,
            "centroid": centroid,
            "bounds": bounds,
        })

    loops.sort(
        key=lambda loop: (
            -loop["perimeter"],
            loop["vertex_indices"][0],
            tuple(loop["vertex_indices"]),
        )
    )
    return {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "mesh_sha256": sha256_file(mesh),
        "boundary_edge_count": len(boundary_edges),
        "closed_loop_count": len(loops),
        "rejected_component_count": len(rejected),
        "loops": loops,
        "rejected_components": rejected,
        "review_reasons": [
            "discovered loops are geometric candidates, not anatomical labels",
            "loop pairing and vertex correspondence require explicit review",
            "no resampling, stitching, fairing, or source-mesh modification is performed",
        ],
    }
