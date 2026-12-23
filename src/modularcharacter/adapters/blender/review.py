"""Files for a person to look at when a deformation check needs review. Blender only.

A review file holds copies of the meshes in the shape that was measured, each
with a colour attribute that shows how much the edges at every vertex changed
length: white where nothing changed, yellow towards the limit, red over it.
`tools/render_views.py --color-attribute edge_change` draws it. Nothing reads
these files back, and writing one never changes a result.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import bpy

ATTRIBUTE = "edge_change"
CROSSING_ATTRIBUTE = "intersection"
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
                  factors: Sequence[float], limit: float):
    """A static copy of `source`'s faces at world `positions`, coloured by `factors`."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(point) for point in positions], [],
                     [tuple(polygon.vertices) for polygon in source.data.polygons])
    mesh.update()
    attribute = mesh.color_attributes.new(ATTRIBUTE, "FLOAT_COLOR", "POINT")
    for item, factor in zip(attribute.data, factors, strict=True):
        item.color = colour(factor, limit)
    mesh.color_attributes.active_color = attribute
    mesh.color_attributes.render_color_index = 0
    # Custom properties say what the colours mean to whoever opens the file.
    mesh["edge_change_limit"] = limit
    mesh["edge_change_max"] = max(factors, default=1.0)
    return bpy.data.objects.new(name, mesh)


def crossing_object(name: str, source, positions: Sequence[Sequence[float]],
                    crossing_vertices: Sequence[int]):
    """A static copy of `source`'s faces at world `positions`; the corners of the
    faces that cross another part are red in the colour attribute `intersection`."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(point) for point in positions], [],
                     [tuple(polygon.vertices) for polygon in source.data.polygons])
    mesh.update()
    attribute = mesh.color_attributes.new(CROSSING_ATTRIBUTE, "FLOAT_COLOR", "POINT")
    marked = set(crossing_vertices)
    for index, item in enumerate(attribute.data):
        item.color = OVER_LIMIT if index in marked else (1.0, 1.0, 1.0, 1.0)
    mesh.color_attributes.active_color = attribute
    mesh.color_attributes.render_color_index = 0
    mesh["intersection_vertex_count"] = len(marked)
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
