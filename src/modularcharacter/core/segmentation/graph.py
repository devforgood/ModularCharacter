"""Which faces of a mesh touch which, across an edge.

Two graphs are kept apart. The raw one joins faces that use the same two vertex
indices. The welded one also joins faces whose edges only lie in the same place,
as they do where a UV or normal seam has split the vertices. Labels are smoothed
over the welded graph; the vertices themselves are never merged.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from modularcharacter.core.segmentation.features import (
    Point, angle_between, distance, face_geometry,
)


@dataclass(frozen=True)
class Link:
    """Two faces that share an edge."""
    first: int
    second: int
    edge: tuple[int, int]   # welded vertex indices
    length: float
    dihedral: float         # degrees between the two normals; 0 is flat
    raw: bool               # the faces share the edge's vertex indices as well as its place


@dataclass
class FaceGraph:
    face_count: int
    welded: list[int]                     # vertex index -> welded vertex index
    links: list[Link]
    neighbors: list[list[int]]            # face -> indices into links
    vertex_faces: dict[int, list[int]]    # welded vertex -> faces that use it
    face_vertices: list[tuple[int, ...]]  # face -> its welded vertices
    place: dict[int, Point]               # welded vertex -> where it stands
    centers: list[tuple[float, float, float]]
    normals: list[tuple[float, float, float]]
    areas: list[float]
    boundary_edge_count: int = 0
    non_manifold_edge_count: int = 0
    curvature: list[float] = field(default_factory=list)
    # the faces at each edge that more than two faces share, after welding
    non_manifold_edges: list[tuple[int, ...]] = field(default_factory=list)

    def other(self, link_index: int, face: int) -> int:
        link = self.links[link_index]
        return link.second if link.first == face else link.first

    def components(self, *, raw_only: bool = False) -> list[int]:
        """A component number for every face, numbered in order of first face."""
        parent = list(range(self.face_count))

        def find(index: int) -> int:
            root = index
            while parent[root] != root:
                root = parent[root]
            while parent[index] != root:
                parent[index], index = root, parent[index]
            return root

        for link in self.links:
            if raw_only and not link.raw:
                continue
            first, second = find(link.first), find(link.second)
            if first != second:
                parent[max(first, second)] = min(first, second)
        numbers: dict[int, int] = {}
        return [numbers.setdefault(find(face), len(numbers)) for face in range(self.face_count)]


def build_face_graph(
    positions: Sequence[Point],
    polygons: Sequence[Sequence[int]],
    welded: Sequence[int] | None = None,
) -> FaceGraph:
    """The face graph of a mesh. `welded` is the result of `weld_by_position`;
    without it only faces that share vertex indices are joined."""
    mapping = list(welded) if welded is not None else list(range(len(positions)))
    centers, normals, areas = face_geometry(positions, polygons)
    users: dict[tuple[int, int], list[tuple[int, tuple[int, int]]]] = {}
    vertex_faces: dict[int, list[int]] = {}
    face_vertices: list[tuple[int, ...]] = []
    for face, polygon in enumerate(polygons):
        raw_edges = {}
        count = len(polygon)
        for position in range(count):
            a, b = polygon[position], polygon[(position + 1) % count]
            wa, wb = mapping[a], mapping[b]
            if wa != wb:
                raw_edges[(wa, wb) if wa < wb else (wb, wa)] = (a, b) if a < b else (b, a)
        for edge, raw_edge in raw_edges.items():
            users.setdefault(edge, []).append((face, raw_edge))
        face_vertices.append(tuple(dict.fromkeys(mapping[index] for index in polygon)))
        for vertex in face_vertices[-1]:
            vertex_faces.setdefault(vertex, []).append(face)

    # A welded vertex stands where its first member stands.
    place: dict[int, Point] = {}
    for index, target in enumerate(mapping):
        place.setdefault(target, positions[index])

    graph = FaceGraph(len(polygons), mapping, [], [[] for _ in polygons], vertex_faces,
                      face_vertices, place, centers, normals, areas)
    for edge, faces in users.items():
        if len(faces) == 1:
            graph.boundary_edge_count += 1
            continue
        if len(faces) > 2:
            graph.non_manifold_edge_count += 1
            graph.non_manifold_edges.append(tuple(face for face, _ in faces))
        length = distance(place[edge[0]], place[edge[1]])
        for position, (first, first_raw) in enumerate(faces):
            for second, second_raw in faces[position + 1:]:
                graph.neighbors[first].append(len(graph.links))
                graph.neighbors[second].append(len(graph.links))
                graph.links.append(Link(first, second, edge, length,
                                        angle_between(normals[first], normals[second]),
                                        first_raw == second_raw))
    # How sharply the surface bends at a face: the mean angle to its neighbours,
    # weighted by the length of the shared edges.
    for face in range(graph.face_count):
        total = sum(graph.links[index].length for index in graph.neighbors[face])
        graph.curvature.append(
            sum(graph.links[index].dihedral * graph.links[index].length
                for index in graph.neighbors[face]) / total if total > 0.0 else 0.0)
    return graph


def component_summary(graph: FaceGraph, *, raw_only: bool = False) -> list[dict]:
    """Face count and area of every component, largest area first."""
    numbers = graph.components(raw_only=raw_only)
    found: dict[int, dict] = {}
    for face, number in enumerate(numbers):
        entry = found.setdefault(number, {"face_count": 0, "area": 0.0})
        entry["face_count"] += 1
        entry["area"] += graph.areas[face]
    return sorted(found.values(), key=lambda entry: (-entry["area"], -entry["face_count"]))
