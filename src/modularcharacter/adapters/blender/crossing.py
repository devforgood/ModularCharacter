"""Where meshes cut into each other at rest: measured the same way wherever it is asked.

`validate` measures an assembly with this, and the baseline of an asset's own parts
is measured with it when they are extracted or separated, so that the two can be
compared.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from modularcharacter.adapters.blender.scene import triangles_of
from modularcharacter.core.rigging.fingerprint import SAME_POSITION_SHARE
from modularcharacter.core.validation.intersections import summarize_crossing


def rest_positions(obj) -> numpy.ndarray:
    """Vertex positions in world space, at rest."""
    mesh = obj.data
    flat = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", flat)
    local = numpy.concatenate([flat.reshape(-1, 3), numpy.ones((len(mesh.vertices), 1))], axis=1)
    return (local @ numpy.array(obj.matrix_world).T)[:, :3]


class Solid:
    """A mesh as triangles in world space, with what a crossing is described by: at
    rest, or with `points` where a pose has moved its vertices to."""

    def __init__(self, obj, points: numpy.ndarray | None = None) -> None:
        self.obj = obj
        self.points = rest_positions(obj) if points is None else points
        self.triangles = triangles_of(obj)
        self.tree = BVHTree.FromPolygons([Vector(point) for point in self.points],
                                         self.triangles, all_triangles=True)

    def areas(self) -> list[float]:
        if not self.triangles:
            return []
        corners = self.points[numpy.array(self.triangles)]
        cross = numpy.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        return (numpy.linalg.norm(cross, axis=1) / 2.0).tolist()

    def bones(self) -> list[str | None]:
        """For each triangle, the vertex group most of its corners are weighted to most."""
        names = {group.index: group.name for group in self.obj.vertex_groups}
        dominant = []
        for vertex in self.obj.data.vertices:
            strongest = max(vertex.groups, key=lambda g: g.weight, default=None)
            dominant.append(names.get(strongest.group) if strongest else None)
        found = []
        for triangle in self.triangles:
            first, second, third = (dominant[index] for index in triangle)
            found.append(second if second == third else first)
        return found

    def distances(self, faces, other: Solid) -> dict[int, float]:
        """For each of these triangles, how far its farthest corner is from `other`."""
        far: dict[int, float] = {}
        reach: dict[int, float] = {}
        for face in faces:
            worst = 0.0
            for index in self.triangles[face]:
                if index not in reach:
                    nearest = other.tree.find_nearest(Vector(self.points[index]))
                    reach[index] = nearest[3] if nearest[3] is not None else 0.0
                worst = max(worst, reach[index])
            far[face] = worst
        return far


def self_crossing_pairs(points: Sequence, triangles: Sequence[Sequence[int]],
                        places: Sequence[int]) -> set[tuple[int, int]]:
    """The pairs of a mesh's triangles that cross each other at these `points`. Triangles
    that share a vertex, or meet in one of the `places` (for each vertex, which place it
    is in) as at a seam where a format split the vertices, are neighbours and not told."""
    if len(triangles) < 2:
        return set()
    tree = BVHTree.FromPolygons([Vector(point) for point in points], triangles,
                                all_triangles=True)
    at = [{places[index] for index in triangle} for triangle in triangles]
    return {(first, second) for first, second in tree.overlap(tree)
            if first < second and at[first].isdisjoint(at[second])}


def shared_faces(solid: Solid, other: Solid, tolerance: float) -> dict:
    """The triangles of `solid` that lie on `other` corner on corner: every corner within
    `tolerance` of a vertex of `other`, and the middle of its surface. Two formats may cut
    one polygon into other triangles, so triangles are not compared with triangles."""
    corners = KDTree(len(other.points))
    for index, point in enumerate(other.points):
        corners.insert(Vector(point), index)
    corners.balance()
    on_vertex = [corners.find(Vector(point))[2] <= tolerance for point in solid.points]
    areas = solid.areas()
    faces, area = 0, 0.0
    for triangle, size in zip(solid.triangles, areas, strict=True):
        if not all(on_vertex[index] for index in triangle):
            continue
        middle = Vector(solid.points[list(triangle)].mean(axis=0))
        distance = other.tree.find_nearest(middle)[3]
        if distance is not None and distance <= tolerance:
            faces, area = faces + 1, area + size
    whole = sum(areas)
    return {"faces": faces, "area": round(area, 9),
            "area_share": round(area / whole, 6) if whole else 0.0}


def measure_shared_surfaces(solids: list[Solid]) -> dict[tuple[str, str], dict]:
    """By pair of mesh names, the surface the two have in the same place, for the pairs
    that have any: the same mesh twice, or a mesh and a part that was cut out of it."""
    found = {}
    for index, first in enumerate(solids):
        for second in solids[index + 1:]:
            if not first.triangles or not second.triangles:
                continue
            both = numpy.concatenate([first.points, second.points])
            tolerance = SAME_POSITION_SHARE * float((both.max(axis=0) - both.min(axis=0)).max())
            in_a = shared_faces(first, second, tolerance)
            in_b = shared_faces(second, first, tolerance)
            if in_a["faces"] or in_b["faces"]:
                found[first.obj.name, second.obj.name] = {
                    "in_a": in_a, "in_b": in_b, "tolerance": round(tolerance, 9)}
    return found


def measure_crossings(solids: list) -> tuple[list[dict], dict[str, set[int]]]:
    """Every pair of meshes: how many of their triangles cross, where and how far;
    and, by mesh name, the vertices of the triangles that cross another mesh."""
    found = []
    marked: dict[str, set[int]] = {}
    for index, first in enumerate(solids):
        for second in solids[index + 1:]:
            pairs = first.tree.overlap(second.tree)
            entry = {"a": first.obj.name, "b": second.obj.name, "face_pairs": len(pairs)}
            if pairs:
                in_a = sorted({pair[0] for pair in pairs})
                in_b = sorted({pair[1] for pair in pairs})
                both = numpy.concatenate([first.points, second.points])
                entry.update(summarize_crossing(
                    pairs, areas=(first.areas(), second.areas()),
                    bones=(first.bones(), second.bones()),
                    distances=(first.distances(in_a, second), second.distances(in_b, first)),
                    extent=float(both[:, 2].max() - both[:, 2].min())))
                for solid, faces in ((first, in_a), (second, in_b)):
                    marked.setdefault(solid.obj.name, set()).update(
                        vertex for face in faces for vertex in solid.triangles[face])
            found.append(entry)
    return found, marked
