"""Blender background-mode measurement of bone-driven parameters on part files.

Normally started by `python -m modularcharacter parameters`; see docs/PARAMETERS.md.
For each part file and each parameter, moves the parameter's bones to value 1
and to value -1 and measures the meshes. Decides nothing and changes no file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    load_part_file,
    reset_to_empty_scene,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    return parser.parse_args(raw)


def world_positions(obj) -> numpy.ndarray:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    mesh = obj.evaluated_get(depsgraph).data
    flat = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", flat)
    local = numpy.concatenate([flat.reshape(-1, 3), numpy.ones((len(mesh.vertices), 1))], axis=1)
    return (local @ numpy.array(obj.matrix_world).T)[:, :3]


def edge_lengths(obj, points: numpy.ndarray) -> numpy.ndarray:
    flat = numpy.empty(len(obj.data.edges) * 2, dtype=numpy.int64)
    obj.data.edges.foreach_get("vertices", flat)
    edges = flat.reshape(-1, 2)
    return numpy.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)


def reset(armature) -> None:
    for bone in armature.pose.bones:
        bone.matrix_basis.identity()
    bpy.context.view_layer.update()


def measure(armature, meshes, bindings: list[dict]) -> dict:
    """The worst of value 1 and value -1 for one parameter."""
    reset(armature)
    rest = {obj.name: world_positions(obj) for obj in meshes}
    rest_edges = {obj.name: edge_lengths(obj, rest[obj.name]) for obj in meshes}
    to_armature = armature.matrix_world.inverted().to_3x3()
    worst = {"joint_error": 0.0, "max_edge_stretch": 1.0, "max_displacement": 0.0,
             "finite": True}
    for value in (1.0, -1.0):
        reset(armature)
        expected = {}
        for binding in bindings:
            bone = armature.pose.bones[binding["bone"]]
            offset = Vector(binding["offset"]) * value
            expected[bone.name] = armature.matrix_world @ bone.head + offset
            bone.matrix = Matrix.Translation(to_armature @ offset) @ bone.matrix
            bpy.context.view_layer.update()
        for name, place in expected.items():
            head = armature.matrix_world @ armature.pose.bones[name].head
            worst["joint_error"] = max(worst["joint_error"], (head - place).length)
        for obj in meshes:
            moved = world_positions(obj)
            if not numpy.isfinite(moved).all():
                worst["finite"] = False
                continue
            if len(moved):
                shift = float(numpy.linalg.norm(moved - rest[obj.name], axis=1).max())
                worst["max_displacement"] = max(worst["max_displacement"], shift)
            before, after = rest_edges[obj.name], edge_lengths(obj, moved)
            usable = (before > 1e-9) & (after > 1e-9)
            if ((before > 1e-9) & (after <= 1e-9)).any():
                worst["max_edge_stretch"] = 1e9
            elif usable.any():
                ratio = numpy.maximum(after[usable] / before[usable],
                                      before[usable] / after[usable])
                worst["max_edge_stretch"] = max(worst["max_edge_stretch"], float(ratio.max()))
    reset(armature)
    return {key: (round(value, 6) if isinstance(value, float) else value)
            for key, value in worst.items()}


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    result = {"blender": {"version": bpy.app.version_string}, "parts": {}, "skipped": {}}
    for part in job["parts"]:
        reset_to_empty_scene()
        load_part_file(Path(part["file"]))
        armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
        meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.polygons
                  and any(m.type == "ARMATURE" and armatures and m.object == armatures[0]
                          for m in obj.modifiers)]
        if len(armatures) != 1 or not meshes:
            result["skipped"][part["part_id"]] = "no mesh bound to exactly one skeleton"
            continue
        armature = armatures[0]
        measured = {}
        for parameter, bindings in job["parameters"].items():
            if all(binding["bone"] in armature.pose.bones for binding in bindings):
                measured[parameter] = measure(armature, meshes, bindings)
        result["parts"][part["part_id"]] = measured
    args.result.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
