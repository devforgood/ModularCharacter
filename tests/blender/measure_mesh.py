"""Measure mesh topology and attributes across Blender file round trips.

The attribute fingerprints are independent of vertex/loop indices and object
names. They compare world-space corner data so FBX/GLB vertex splitting and
reordering do not create false positives.
"""
from __future__ import annotations

import hashlib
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
PRECISION = 4


def quantized(values) -> tuple[float, ...]:
    # Adding 0.0 turns -0.0 into 0.0; the two are equal but are written differently.
    return tuple(round(float(value), PRECISION) + 0.0 for value in values)


def fingerprint(value) -> str:
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def canonical_triangle(corners: list) -> tuple:
    """Canonicalize cyclic rotations while preserving triangle winding."""
    rotations = [tuple(corners[index:] + corners[:index]) for index in range(3)]
    return min(rotations)


def mesh_attributes(objects: list) -> dict:
    """Fingerprints for UVs, split normals, per-face materials and skin weights."""
    uv_triangles, normal_triangles, material_triangles = [], [], []
    weighted_vertices = set()
    bone_names = {bone.name for armature in bpy.data.objects if armature.type == "ARMATURE"
                  for bone in armature.data.bones}
    uv_layer_names = set()
    triangle_count = 0

    for obj in objects:
        mesh = obj.data
        mesh.calc_loop_triangles()
        world = obj.matrix_world
        normal_matrix = world.to_3x3().inverted_safe().transposed()
        uv_layers = list(mesh.uv_layers)
        uv_layer_names.update(layer.name for layer in uv_layers)
        group_names = {group.index: group.name for group in obj.vertex_groups}

        for vertex in mesh.vertices:
            influences = sorted(
                (group_names[item.group], round(float(item.weight), PRECISION))
                for item in vertex.groups
                if item.group in group_names and group_names[item.group] in bone_names
                and item.weight > 0
            )
            if influences:
                weighted_vertices.add((
                    quantized(world @ vertex.co),
                    tuple(influences),
                ))

        material_names = [
            slot.material.name if slot.material else None for slot in obj.material_slots
        ]
        for triangle in mesh.loop_triangles:
            triangle_count += 1
            corners, uv_corners, normal_corners = [], [], []
            for loop_index in triangle.loops:
                loop = mesh.loops[loop_index]
                position = quantized(world @ mesh.vertices[loop.vertex_index].co)
                normal = normal_matrix @ loop.normal
                normal.normalize()
                corners.append(position)
                normal_corners.append((position, quantized(normal)))
                uv_corners.append((
                    position,
                    tuple(quantized(layer.data[loop_index].uv) for layer in uv_layers),
                ))

            polygon = mesh.polygons[triangle.polygon_index]
            material_index = polygon.material_index
            material = (material_names[material_index]
                        if material_index < len(material_names) else None)
            material_triangles.append((
                canonical_triangle(corners),
                material if material is not None else "<no-material>",
            ))
            uv_triangles.append(canonical_triangle(uv_corners))
            normal_triangles.append(canonical_triangle(normal_corners))

    return {
        "triangle_count": triangle_count,
        "uv_layer_names": sorted(uv_layer_names),
        "uv_corner_fingerprint": fingerprint(sorted(uv_triangles)),
        "split_normal_fingerprint": fingerprint(sorted(normal_triangles)),
        "material_assignment_fingerprint": fingerprint(sorted(material_triangles)),
        "weighted_vertex_count": len(weighted_vertices),
        "skin_weight_fingerprint": fingerprint(sorted(weighted_vertices)),
    }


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
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.polygons]
    for obj in meshes:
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
        "attributes": mesh_attributes(meshes),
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
