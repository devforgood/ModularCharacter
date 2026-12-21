"""Mesh topology diagnostics over plain index data.

A polygon is a sequence of vertex indices. Nothing here depends on Blender.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence

Edge = tuple[int, int]
Polygon = Sequence[int]


def polygon_edges(polygon: Polygon) -> Iterator[Edge]:
    """Yield the edges of a polygon as (low, high) vertex index pairs.

    Edges whose two ends are the same vertex are skipped; they appear when
    welding collapses part of a polygon.
    """
    count = len(polygon)
    for position in range(count):
        first = polygon[position]
        second = polygon[(position + 1) % count]
        if first != second:
            yield (first, second) if first < second else (second, first)


def _islands(polygon_list: list[Polygon]) -> tuple[list[int], dict[Edge, int]]:
    """Return each polygon's island root and how many polygons use each edge."""
    parent = list(range(len(polygon_list)))

    def find(index: int) -> int:
        root = index
        while parent[root] != root:
            root = parent[root]
        while parent[index] != root:
            parent[index], index = root, parent[index]
        return root

    edge_owner: dict[Edge, int] = {}
    edge_uses: dict[Edge, int] = {}
    for index, polygon in enumerate(polygon_list):
        for edge in set(polygon_edges(polygon)):
            edge_uses[edge] = edge_uses.get(edge, 0) + 1
            owner = edge_owner.setdefault(edge, index)
            if owner != index:
                root_a, root_b = find(owner), find(index)
                if root_a != root_b:
                    parent[root_b] = root_a
    return [find(index) for index in range(len(polygon_list))], edge_uses


def topology_stats(polygons: Iterable[Polygon]) -> dict[str, int]:
    """Count polygon islands, boundary edges and non-manifold edges.

    Two polygons belong to the same island when they share an edge. Sharing
    only a vertex does not connect them. A boundary edge is used by exactly one
    polygon, a non-manifold edge by more than two.
    """
    roots, edge_uses = _islands(list(polygons))
    return {
        "connected_component_count": len(set(roots)),
        "boundary_edge_count": sum(1 for uses in edge_uses.values() if uses == 1),
        "non_manifold_edge_count": sum(1 for uses in edge_uses.values() if uses > 2),
    }


def island_polygon_counts(polygons: Iterable[Polygon]) -> list[int]:
    """Number of polygons in each island, largest first."""
    roots, _ = _islands(list(polygons))
    sizes: dict[int, int] = {}
    for root in roots:
        sizes[root] = sizes.get(root, 0) + 1
    return sorted(sizes.values(), reverse=True)


def weld_by_position(
    positions: Sequence[Sequence[float]], tolerance: float
) -> list[int]:
    """Map each vertex to the index of a welded vertex shared by co-located vertices.

    Positions are snapped to a grid of size `tolerance`, so vertices at the same
    place always merge. Vertices closer than `tolerance` but on opposite sides of
    a grid line do not; this is meant for duplicated vertices, not for closing gaps.
    A tolerance of zero or less merges only exactly equal positions.
    """
    welded_index: dict[tuple, int] = {}
    mapping: list[int] = []
    for position in positions:
        if tolerance > 0:
            key = tuple(round(value / tolerance) for value in position)
        else:
            key = tuple(position)
        mapping.append(welded_index.setdefault(key, len(welded_index)))
    return mapping


def same_indexed_mesh(
    positions: Sequence[Sequence[float]], triangles: Iterable[Polygon],
    other_positions: Sequence[Sequence[float]], other_triangles: Iterable[Polygon],
    tolerance: float,
) -> bool:
    """Whether two meshes are the same vertex by vertex and triangle by triangle.

    True when both have the same number of vertices, no vertex is further than
    `tolerance` from the one with its index, and the triangles join the same
    indices with the same winding. Unlike counts after `weld_by_position`, this
    does not change when rounding in a file moves a vertex across a grid line.
    False says nothing: a format may split or reorder the vertices of an
    unchanged mesh.
    """
    def canonical(found: Iterable[Polygon]) -> list[tuple[int, ...]]:
        rotated = []
        for triangle in found:
            start = min(range(len(triangle)), key=triangle.__getitem__)
            rotated.append((*triangle[start:], *triangle[:start]))
        return sorted(rotated)

    if len(positions) != len(other_positions):
        return False
    if any(sum((a - b) ** 2 for a, b in zip(first, second, strict=True)) > tolerance ** 2
           for first, second in zip(positions, other_positions, strict=True)):
        return False
    return canonical(triangles) == canonical(other_triangles)


def welded_topology_stats(
    polygons: Iterable[Polygon], positions: Sequence[Sequence[float]], tolerance: float
) -> dict[str, float | int]:
    """Topology counts after welding vertices by position."""
    mapping = weld_by_position(positions, tolerance)
    welded = [tuple(mapping[index] for index in polygon) for polygon in polygons]
    return {
        "tolerance": tolerance,
        "vertex_count": len(set(mapping)),
        **topology_stats(welded),
    }
