"""Open edges of a mesh as places, so that those of two files can be compared.

A count of open edges says how many there are; two meshes can have as many in
different places. Here an open edge is the two points it joins, and two edges are
the same when both ends lie within a tolerance of each other.
"""
from __future__ import annotations

import numpy
from mathutils import Vector
from mathutils.kdtree import KDTree

from modularcharacter.core.inspection.topology import weld_by_position


def _open_edges(obj, points: numpy.ndarray, weld_tolerance: float
                ) -> tuple[numpy.ndarray, numpy.ndarray]:
    """The open edges as pairs of vertex indices (n, 2), and for each whether it ends
    at an edge more than two polygons use."""
    mapping = weld_by_position([tuple(point) for point in points.tolist()], weld_tolerance)
    uses: dict[tuple[int, int], int] = {}
    first: dict[tuple[int, int], tuple[int, int]] = {}
    for polygon in obj.data.polygons:
        corners = tuple(polygon.vertices)
        welded = tuple(mapping[index] for index in corners)
        seen = set()
        for position in range(len(corners)):
            a, b = welded[position], welded[(position + 1) % len(corners)]
            if a == b:
                continue
            edge = (a, b) if a < b else (b, a)
            if edge in seen:
                continue
            seen.add(edge)
            uses[edge] = uses.get(edge, 0) + 1
            first.setdefault(edge, (corners[position], corners[(position + 1) % len(corners)]))
    crowded = {end for edge, count in uses.items() if count > 2 for end in edge}
    opened = [edge for edge, count in uses.items() if count == 1]
    return (numpy.array([first[edge] for edge in opened], dtype=numpy.int64).reshape(-1, 2),
            numpy.array([edge[0] in crowded or edge[1] in crowded for edge in opened],
                        dtype=bool))


def open_edge_vertices(obj, points: numpy.ndarray, weld_tolerance: float) -> numpy.ndarray:
    """The open edges of a mesh object as pairs of vertex indices (n, 2), counted as
    `validate` and the part records count them: after welding vertices at the same
    place, an edge one polygon uses. `points` are the positions the welding goes by."""
    return _open_edges(obj, points, weld_tolerance)[0]


def open_edges_at_folds(obj, points: numpy.ndarray, weld_tolerance: float) -> int:
    """How many open edges end at an edge that more than two polygons use. Such an
    edge is the free side of a face folded onto others or of a fin, not the rim of
    an opening like a sleeve."""
    return int(_open_edges(obj, points, weld_tolerance)[1].sum())


def open_edges(obj, points: numpy.ndarray, weld_tolerance: float) -> numpy.ndarray:
    """The open edges of a mesh object as pairs of points (n, 2, 3)."""
    return points[open_edge_vertices(obj, points, weld_tolerance)].reshape(-1, 2, 3)


def edge_offset(edge: numpy.ndarray, other: numpy.ndarray) -> float:
    """How far the ends of two edges lie apart, taking the ends in the order that
    brings them closer: the larger of the two distances."""
    straight = max(numpy.linalg.norm(edge[0] - other[0]), numpy.linalg.norm(edge[1] - other[1]))
    crossed = max(numpy.linalg.norm(edge[0] - other[1]), numpy.linalg.norm(edge[1] - other[0]))
    return float(min(straight, crossed))


def match_edges(edges: numpy.ndarray, reference: numpy.ndarray, limit: float) -> list[int]:
    """For every edge the index of the reference edge at the same place, or -1.

    Both ends have to lie within `limit` of the reference edge's, in either order. A
    reference edge is given to one edge only, so two edges at one place do not both
    count as the one the reference has."""
    if not len(edges) or not len(reference):
        return [-1] * len(edges)
    middles = reference.mean(axis=1)
    tree = KDTree(len(reference))
    for index, point in enumerate(middles):
        tree.insert(Vector(point), index)
    tree.balance()
    taken: set[int] = set()
    found = []
    for edge in edges:
        match = -1
        for _, index, _ in tree.find_range(Vector(edge.mean(axis=0)), limit):
            if index in taken:
                continue
            if edge_offset(edge, reference[index]) <= limit:
                match = index
                break
        if match >= 0:
            taken.add(match)
        found.append(match)
    return found
