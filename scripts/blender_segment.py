"""Blender background-mode mesh dump for segmentation.

Run inside Blender; see docs/SEGMENTATION.md. Reads an asset and writes, for
every mesh object, what it carries and the geometry the face graph is built
from. Nothing in the scene is changed and nothing is saved. The graph, the label
refinement and the boundary measurements are in
src/modularcharacter/core/segmentation and run without Blender.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import load_source, world_matrix  # noqa: E402

GROUP_WEIGHT = 0.5   # a vertex belongs to a label's group from this weight up
# Attributes Blender keeps for itself; everything else on a mesh is somebody's data.
BUILT_IN_ATTRIBUTES = {"position", "material_index", "sharp_edge", "sharp_face", "crease_edge",
                       "crease_vert", "bevel_weight_edge", "bevel_weight_vert", "uv_seam",
                       "custom_normal", "freestyle_edge", "freestyle_face"}


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, help=(
        'JSON: {"vertex_groups": {group: label}, "default_label": label}'))
    return parser.parse_args(raw)


def attribute_inventory(obj) -> dict:
    mesh = obj.data
    colors = {attribute.name for attribute in mesh.color_attributes}
    uvs = {layer.name for layer in mesh.uv_layers}
    groups = {group.name for group in obj.vertex_groups}
    return {
        "uv_layers": [layer.name for layer in mesh.uv_layers],
        "color_attributes": sorted(colors),
        "vertex_groups": [group.name for group in obj.vertex_groups],
        "shape_keys": ([key.name for key in mesh.shape_keys.key_blocks]
                       if mesh.shape_keys else []),
        "custom_split_normals": bool(mesh.has_custom_normals),
        "other_attributes": sorted(
            attribute.name for attribute in mesh.attributes
            if attribute.name not in BUILT_IN_ATTRIBUTES | colors | uvs | groups
            and not attribute.name.startswith(".")),
    }


def armature_of(obj) -> str | None:
    for modifier in obj.modifiers:
        if modifier.type == "ARMATURE" and modifier.object is not None:
            return modifier.object.name
    return None


def uv_areas(mesh, polygons: list[list[int]], starts: list[int]) -> list[float] | None:
    """Area of each face in the active UV layer."""
    layer = mesh.uv_layers.active
    if layer is None:
        return None
    coordinates = numpy.empty(len(mesh.loops) * 2, dtype=numpy.float64)
    layer.data.foreach_get("uv", coordinates)
    coordinates = coordinates.reshape(-1, 2)
    areas = []
    for start, polygon in zip(starts, polygons, strict=True):
        corner = coordinates[start:start + len(polygon)]
        following = numpy.roll(corner, -1, axis=0)
        areas.append(round(abs(float(numpy.sum(
            corner[:, 0] * following[:, 1] - following[:, 0] * corner[:, 1]))) / 2.0, 8))
    return areas


def group_weights(obj) -> list[dict[int, float]]:
    return [{element.group: element.weight for element in vertex.groups}
            for vertex in obj.data.vertices]


def dominant_groups(weights: list[dict[int, float]], polygons: list[list[int]]) -> list[int]:
    """Per face, the vertex group with most weight on its vertices; -1 without any."""
    found = []
    for polygon in polygons:
        totals: dict[int, float] = {}
        for vertex in polygon:
            for group, weight in weights[vertex].items():
                totals[group] = totals.get(group, 0.0) + weight
        found.append(max(sorted(totals), key=totals.get) if totals else -1)
    return found


def labels_from_groups(obj, weights: list[dict[int, float]], polygons: list[list[int]],
                       wanted: dict[str, str], default: str) -> dict | None:
    """Label a face when every vertex of it is in one label's vertex groups.

    A face in the groups of two labels says two things and stays `unknown`.
    """
    indices = {obj.vertex_groups[name].index: label
               for name, label in wanted.items() if name in obj.vertex_groups}
    if not indices:
        return None
    labels, conflicts = [], 0
    for polygon in polygons:
        claimed = None
        for vertex in polygon:
            mine = {indices[group] for group, weight in weights[vertex].items()
                    if group in indices and weight >= GROUP_WEIGHT}
            claimed = mine if claimed is None else claimed & mine
        if not claimed:
            labels.append(default)
        elif len(claimed) == 1:
            labels.append(next(iter(claimed)))
        else:
            labels.append("unknown")
            conflicts += 1
    return {"labels": labels, "conflicting_face_count": conflicts,
            "groups_found": sorted(name for name in wanted if name in obj.vertex_groups)}


def describe(obj, job: dict) -> dict:
    mesh = obj.data
    positions = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", positions)
    matrix = numpy.array(obj.matrix_world, dtype=numpy.float64)
    positions = positions.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
    polygons = [list(polygon.vertices) for polygon in mesh.polygons]
    starts = [polygon.loop_start for polygon in mesh.polygons]
    weights = group_weights(obj)
    entry = {
        "name": obj.name,
        "vertex_count": len(mesh.vertices),
        "edge_count": len(mesh.edges),
        "polygon_count": len(mesh.polygons),
        "loop_count": len(mesh.loops),
        "materials": [slot.material.name if slot.material else None
                      for slot in obj.material_slots],
        "attributes": attribute_inventory(obj),
        "armature": armature_of(obj),
        "world_matrix": world_matrix(obj),
        "positions": numpy.round(positions, 6).tolist(),
        "polygons": polygons,
        "material_indices": [polygon.material_index for polygon in mesh.polygons],
        "dominant_groups": dominant_groups(weights, polygons),
        "uv_areas": uv_areas(mesh, polygons, starts),
        "group_labels": None,
    }
    if job.get("vertex_groups"):
        entry["group_labels"] = labels_from_groups(
            obj, weights, polygons, job["vertex_groups"], job.get("default_label", "unknown"))
    return entry


def main() -> None:
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8")) if args.job else {}
    if args.input.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(args.input))
        note = None
    else:
        note = load_source(args.input)
    objects = [describe(obj, job) for obj in sorted(bpy.data.objects, key=lambda o: o.name)
               if obj.type == "MESH" and obj.data.polygons]
    args.output.write_text(json.dumps({
        "blender": bpy.app.version_string,
        "python": sys.version.split()[0],
        "import_note": note,
        "objects": objects,
    }), encoding="utf-8")
    print(f"Segmentation mesh dump: {args.output}")


if __name__ == "__main__":
    main()
