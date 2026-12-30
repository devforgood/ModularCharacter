"""Files for a person to look at when a deformation check needs review. Blender only.

A review file holds copies of the meshes in the shape that was measured, each
with a colour attribute that shows how much the edges at every vertex changed
length: white where nothing changed, yellow towards the limit, red over it.
`tools/render_views.py --color-attribute edge_change` draws it. Nothing reads
these files back, and writing one never changes a result.
"""
from __future__ import annotations

from collections.abc import Sequence
from math import pi
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

ATTRIBUTE = "edge_change"
CROSSING_ATTRIBUTE = "intersection"
SEAM_ATTRIBUTE = "open_edges"
# Open edges: blue where the asset as it was given has the edge too, yellow where
# it does not or that is not known, red where the edge ends at a fold.
SEAM_COLOURS = {"asset": (0.0, 0.3, 1.0, 1.0), "other": (1.0, 0.8, 0.0, 1.0),
                "fold": (1.0, 0.0, 0.0, 1.0)}
# How thick an open edge is drawn, as a share of the mesh's diagonal: an edge is too
# thin to see in a picture of a whole character, and a fold is what a person looks for.
SEAM_WIDTHS = {"asset": 0.0015, "other": 0.003, "fold": 0.005}
OVER_LIMIT = (1.0, 0.0, 0.0, 1.0)


def vertex_factors(edges: Sequence[Sequence[int]], factors: Sequence[float],
                   vertex_count: int) -> list[float]:
    """For each vertex, the largest change factor among the edges that meet there."""
    worst = [1.0] * vertex_count
    for (first, second), factor in zip(edges, factors, strict=True):
        if factor > worst[first]:
            worst[first] = factor
        if factor > worst[second]:
            worst[second] = factor
    return worst


def colour(factor: float, limit: float) -> tuple[float, float, float, float]:
    if factor > limit:
        return OVER_LIMIT
    share = (factor - 1.0) / (limit - 1.0) if limit > 1.0 else 0.0
    return (1.0, 1.0, 1.0 - max(0.0, min(1.0, share)), 1.0)


def review_object(name: str, source, positions: Sequence[Sequence[float]],
                  factors: Sequence[float], limit: float,
                  crossing_vertices: Sequence[int] | None = None):
    """A static copy of `source`'s faces at world `positions`, coloured by `factors`.
    With `crossing_vertices` it has the colour attribute `intersection` as well, in which
    those are red."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(point) for point in positions], [],
                     [tuple(polygon.vertices) for polygon in source.data.polygons])
    mesh.update()
    attribute = mesh.color_attributes.new(ATTRIBUTE, "FLOAT_COLOR", "POINT")
    for item, factor in zip(attribute.data, factors, strict=True):
        item.color = colour(factor, limit)
    if crossing_vertices is not None:
        mark_crossing(mesh, crossing_vertices)
    # Adding an attribute may move the others: look it up again.
    mesh.color_attributes.active_color = mesh.color_attributes[ATTRIBUTE]
    mesh.color_attributes.render_color_index = 0
    # Custom properties say what the colours mean to whoever opens the file.
    mesh["edge_change_limit"] = limit
    mesh["edge_change_max"] = max(factors, default=1.0)
    return bpy.data.objects.new(name, mesh)


def mark_crossing(mesh, crossing_vertices: Sequence[int]):
    """Add the colour attribute `intersection`: these vertices red, the others white."""
    attribute = mesh.color_attributes.new(CROSSING_ATTRIBUTE, "FLOAT_COLOR", "POINT")
    marked = set(crossing_vertices)
    for index, item in enumerate(attribute.data):
        item.color = OVER_LIMIT if index in marked else (1.0, 1.0, 1.0, 1.0)
    mesh["intersection_vertex_count"] = len(marked)
    return attribute


def crossing_object(name: str, source, positions: Sequence[Sequence[float]],
                    crossing_vertices: Sequence[int]):
    """A static copy of `source`'s faces at world `positions`; the corners of the
    faces that cross another part are red in the colour attribute `intersection`."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(point) for point in positions], [],
                     [tuple(polygon.vertices) for polygon in source.data.polygons])
    mesh.update()
    mesh.color_attributes.active_color = mark_crossing(mesh, crossing_vertices)
    mesh.color_attributes.render_color_index = 0
    return bpy.data.objects.new(name, mesh)


def seam_object(name: str, source, positions: Sequence[Sequence[float]],
                edges: Sequence[tuple[int, int, str]]):
    """A static copy of `source`'s faces at world `positions`, white, with a bar along
    each open edge (`edges`: two vertex indices and a key of SEAM_COLOURS) in the
    colour of its kind, in the colour attribute `open_edges`. The bars are vertices
    and faces of their own after the copy's, so the copy's first vertices are the
    source's; how many edges of each kind there are is kept on the mesh."""
    points = [Vector(point) for point in positions]
    faces = [tuple(polygon.vertices) for polygon in source.data.polygons]
    low = Vector(min(point[axis] for point in points) for axis in range(3))
    high = Vector(max(point[axis] for point in points) for axis in range(3))
    diagonal = (high - low).length or 1.0
    colours = [(1.0, 1.0, 1.0, 1.0)] * len(points)
    for first, second, kind in edges:
        start, end = points[first], points[second]
        along = end - start
        if along.length == 0.0:
            continue
        side = along.orthogonal().normalized() * (SEAM_WIDTHS[kind] * diagonal)
        turn = Quaternion(along.normalized(), 2.0 * pi / 3.0)
        base = len(points)
        for _ in range(3):
            points += [start + side, end + side]
            side = turn @ side
        colours += [SEAM_COLOURS[kind]] * 6
        faces += [(base + 2 * corner, base + 2 * corner + 1,
                   base + (2 * corner + 3) % 6, base + (2 * corner + 2) % 6)
                  for corner in range(3)]
        faces += [(base, base + 2, base + 4), (base + 1, base + 5, base + 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(point) for point in points], [], faces)
    mesh.update()
    attribute = mesh.color_attributes.new(SEAM_ATTRIBUTE, "FLOAT_COLOR", "POINT")
    for item, colour in zip(attribute.data, colours, strict=True):
        item.color = colour
    mesh.color_attributes.active_color = attribute
    mesh.color_attributes.render_color_index = 0
    for kind in SEAM_COLOURS:
        mesh[f"open_edges_{kind}"] = sum(1 for edge in edges if edge[2] == kind)
    return bpy.data.objects.new(name, mesh)


def write_review_file(path: Path, objects: Sequence) -> None:
    """Write `objects` to their own .blend without touching the open scene, then drop them.

    They are written inside a scene of their own, so that opening the file shows them.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    scene = bpy.data.scenes.new("Review")
    for obj in objects:
        scene.collection.objects.link(obj)
    bpy.data.libraries.write(str(path), {scene}, fake_user=True)
    bpy.data.scenes.remove(scene)
    for obj in objects:
        mesh = obj.data
        bpy.data.objects.remove(obj)
        bpy.data.meshes.remove(mesh)
    if not path.is_file():
        raise RuntimeError(f"Blender did not write {path.name}.")
