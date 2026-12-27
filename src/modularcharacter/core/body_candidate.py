"""Carry the vertex positions of an approved body candidate over to a part.

A candidate mesh is the source mesh with vertices moved and nothing else changed. A
part is the same surface as a file format stored it, with vertices split at seams or
in another order, and with the weights, UVs and materials the candidate lacks. So only
the difference between candidate and source is taken, found by place. Whatever does not
fit exactly is refused: nothing here guesses which vertex was meant.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import NamedTuple

Point = tuple[float, float, float]


class CandidateError(ValueError):
    """The candidate cannot be carried over to this mesh."""


class Surface(NamedTuple):
    """World positions of a mesh, its polygons, and those polygons as triangles."""
    points: Sequence[Point]
    polygons: Sequence[tuple[int, ...]]
    triangles: Sequence[tuple[int, int, int]]


def _faces(faces, name=lambda index: index) -> Counter:
    """Faces regardless of their order and of the corner each starts with, not of winding."""
    found = []
    for face in faces:
        named = tuple(name(index) for index in face)
        found.append(min(named[start:] + named[:start] for start in range(len(named))))
    return Counter(found)


class _Places:
    """Which of some points lie within a tolerance of a place."""

    def __init__(self, points: Sequence[Point], tolerance: float) -> None:
        self.points, self.tolerance = points, tolerance
        self.cells = defaultdict(list)
        for index, point in enumerate(points):
            self.cells[self._cell(point)].append(index)

    def _cell(self, point: Point) -> tuple[int, ...]:
        return tuple(math.floor(value / self.tolerance) for value in point)

    def near(self, point: Point) -> list[int]:
        """Their indices, nearest first."""
        x, y, z = self._cell(point)
        found = [(math.dist(point, self.points[index]), index)
                 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                 for index in self.cells.get((x + dx, y + dy, z + dz), ())]
        return [index for distance, index in sorted(found) if distance <= self.tolerance]


def candidate_moves(source: Surface, candidate: Surface) -> list[Point]:
    """How far the candidate moved each vertex of the source."""
    if not source.points or not source.polygons:
        raise CandidateError("the source mesh has no faces")
    if any(not math.isfinite(value) for surface in (source, candidate)
           for point in surface.points for value in point):
        raise CandidateError("a vertex position is not a finite number")
    if (len(source.points) != len(candidate.points)
            or _faces(source.polygons) != _faces(candidate.polygons)):
        raise CandidateError(
            f"the candidate ({len(candidate.points)} vertices, {len(candidate.polygons)} "
            f"faces) does not have the vertices and faces of the source mesh "
            f"({len(source.points)}, {len(source.polygons)}); only moved vertices can be "
            "carried over")
    return [tuple(b - a for a, b in zip(old, new, strict=True))
            for old, new in zip(source.points, candidate.points, strict=True)]


def matching_vertices(part: Surface, source: Surface, tolerance: float
                      ) -> list[list[int]] | None:
    """For each vertex of the part the source vertices in its place, nearest first; None
    when the two are not the same surface face by face."""
    places = _Places(source.points, tolerance)
    found = [places.near(point) for point in part.points]
    if not all(found):
        return None
    # Vertices in one place count as one: a format splits them, or joins them.
    one = [places.near(point) for point in source.points]
    group = [min(indices) for indices in one]
    for source_faces, part_faces in ((source.polygons, part.polygons),
                                     (source.triangles, part.triangles)):
        if _faces(source_faces, group.__getitem__) == _faces(
                part_faces, lambda index: group[found[index][0]]):
            return found
    return None


def part_moves(matches: Sequence[Sequence[int]], moves: Sequence[Point], tolerance: float
               ) -> list[Point]:
    """How far to move each vertex of the part."""
    result = []
    for indices in matches:
        first = moves[indices[0]]
        if any(math.dist(first, moves[index]) > tolerance for index in indices[1:]):
            raise CandidateError(
                "the candidate moves vertices apart that lie in one place in the source "
                "mesh; which of them the part's vertex is cannot be told")
        result.append(first)
    return result
