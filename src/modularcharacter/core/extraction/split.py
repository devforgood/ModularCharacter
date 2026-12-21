"""Planning a split of one mesh into parts by material assignment.

Works on plain index data: a polygon is a sequence of vertex indices, and
`material_indices[i]` is the material slot of polygon i.
"""
from __future__ import annotations

from collections.abc import Sequence

from modularcharacter.core.inspection.topology import Polygon, polygon_edges


def polygons_by_material(material_indices: Sequence[int]) -> dict[int, list[int]]:
    """Group polygon indices by material slot, slots in ascending order."""
    groups: dict[int, list[int]] = {}
    for polygon_index, material_index in enumerate(material_indices):
        groups.setdefault(material_index, []).append(polygon_index)
    return dict(sorted(groups.items()))


def seam_edge_counts(
    polygons: Sequence[Polygon],
    material_indices: Sequence[int],
    vertex_mapping: Sequence[int] | None = None,
) -> dict[int, int]:
    """For each material slot, count the edges it shares with another slot.

    Those are the edges a split by material cuts open: each becomes a new
    boundary edge on both resulting parts. Pass the result of `weld_by_position`
    as `vertex_mapping` so that vertices duplicated at UV or normal seams still
    count as one edge.
    """
    edge_materials: dict[tuple[int, int], set[int]] = {}
    for polygon, material_index in zip(polygons, material_indices, strict=True):
        if vertex_mapping is not None:
            polygon = [vertex_mapping[index] for index in polygon]
        for edge in set(polygon_edges(polygon)):
            edge_materials.setdefault(edge, set()).add(material_index)

    counts = {material_index: 0 for material_index in sorted(set(material_indices))}
    for materials in edge_materials.values():
        if len(materials) > 1:
            for material_index in materials:
                counts[material_index] += 1
    return counts
