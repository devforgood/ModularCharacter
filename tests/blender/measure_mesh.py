"""Print what the meshes and the skeleton of each file hold as JSON, for round-trip tests.

    blender --background --factory-startup --python measure_mesh.py -- <out.json> <file>...

Formats store a mesh differently: vertices are split at seams, polygons become
triangles, objects are renamed. So each file is described by what does not depend
on that, in world space, with every mesh of the file taken together:

    triangles         how many triangles the polygons make
    positions         how many different vertex positions there are
    area              surface area
    bounds            lowest and highest corner
    boundary_edges, non_manifold_edges   after welding vertices by position
    weights           total weight per bone, each vertex position counted once
    bones             name, parent and world rest head and tail of every bone
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    load_source,
    triangles_of,
)
from modularcharacter.core.inspection.topology import (  # noqa: E402
    topology_stats,
    weld_by_position,
)

WELD = 1e-5


def measure() -> dict:
    bpy.context.view_layer.update()
    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    bones = {}
    for armature in armatures:
        world = armature.matrix_world
        for bone in armature.data.bones:
            bones[bone.name] = {
                "parent": bone.parent.name if bone.parent else None,
                "head": [round(v, 5) for v in world @ bone.head_local],
                "tail": [round(v, 5) for v in world @ bone.tail_local],
            }
    points, polygons, triangles, area = [], [], 0, 0.0
    weights: dict[str, float] = {}
    seen = set()
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.data.polygons:
            continue
        world = obj.matrix_world
        offset = len(points)
        positions = [world @ vertex.co for vertex in obj.data.vertices]
        points.extend(tuple(position) for position in positions)
        polygons.extend(tuple(offset + index for index in polygon.vertices)
                        for polygon in obj.data.polygons)
        for a, b, c in triangles_of(obj):
            triangles += 1
            area += (positions[b] - positions[a]).cross(positions[c] - positions[a]).length / 2
        for vertex, position in zip(obj.data.vertices, positions, strict=True):
            key = tuple(round(v, 4) for v in position)
            if key in seen:
                continue
            seen.add(key)
            for group in vertex.groups:
                name = obj.vertex_groups[group.group].name
                if name in bones and group.weight > 0:
                    weights[name] = weights.get(name, 0.0) + group.weight
    mapping = weld_by_position(points, WELD)
    welded = topology_stats([tuple(mapping[index] for index in polygon) for polygon in polygons])
    return {
        "triangles": triangles,
        "positions": len(seen),
        "area": area,
        "bounds": [[min(p[axis] for p in points) for axis in range(3)],
                   [max(p[axis] for p in points) for axis in range(3)]] if points else None,
        "boundary_edges": welded["boundary_edge_count"],
        "non_manifold_edges": welded["non_manifold_edge_count"],
        "weights": {name: round(total, 4) for name, total in sorted(weights.items())},
        "bones": bones,
    }


def main() -> None:
    arguments = sys.argv[sys.argv.index("--") + 1:]
    output = Path(arguments[0]).resolve()
    files = {}
    for argument in arguments[1:]:
        source = Path(argument).resolve()
        if source.suffix.lower() == ".blend":
            bpy.ops.wm.open_mainfile(filepath=str(source))
        else:
            load_source(source)
        files[argument] = measure()
    output.write_text(json.dumps(files, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
