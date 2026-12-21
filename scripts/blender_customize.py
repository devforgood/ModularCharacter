"""Blender background-mode application of a customization preset to a character.

Normally started by `python -m modularcharacter customize`; see docs/PARAMETERS.md.
Opens the character's review file, sets morph target weights and moves bones as
the job says, measures the result against the file as it was, and writes a
preview of the changed shape as plain meshes. The input file is not changed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import export_glb, load_source  # noqa: E402


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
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


def overlaps(meshes, points: dict) -> dict:
    trees = {}
    for obj in meshes:
        if numpy.isfinite(points[obj.name]).all():
            trees[obj.name] = BVHTree.FromPolygons(
                [Vector(point) for point in points[obj.name]],
                [tuple(polygon.vertices) for polygon in obj.data.polygons])
    found = {}
    for index, first in enumerate(meshes):
        for second in meshes[index + 1:]:
            if first.name in trees and second.name in trees:
                found[(first.name, second.name)] = len(
                    trees[first.name].overlap(trees[second.name]))
    return found


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    load_source(args.input.expanduser().resolve())
    scene = bpy.context.scene
    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    if len(armatures) != 1:
        raise RuntimeError(f"Expected one armature in the character, found {len(armatures)}.")
    armature = armatures[0]
    meshes = sorted((obj for obj in scene.objects if obj.type == "MESH" and obj.data.polygons),
                    key=lambda obj: obj.name)
    by_name = {obj.name: obj for obj in meshes}

    before = {obj.name: world_positions(obj) for obj in meshes}
    before_edges = {obj.name: edge_lengths(obj, before[obj.name]) for obj in meshes}
    before_overlaps = overlaps(meshes, before)

    for morph in job["morph_targets"]:
        obj = by_name.get(morph["mesh_name"])
        keys = obj.data.shape_keys if obj else None
        if keys is None or morph["morph_target"] not in keys.key_blocks:
            raise RuntimeError(f"{morph['mesh_name']} has no morph target "
                               f"{morph['morph_target']!r}.")
        block = keys.key_blocks[morph["morph_target"]]
        block.slider_max = max(block.slider_max, morph["weight"])
        block.value = morph["weight"]
    to_armature = armature.matrix_world.inverted().to_3x3()
    for moved in job["bones"]:
        bone = armature.pose.bones.get(moved["bone"])
        if bone is None:
            raise RuntimeError(f"The character has no bone {moved['bone']!r}.")
        bone.matrix = Matrix.Translation(to_armature @ Vector(moved["offset"])) @ bone.matrix
        bpy.context.view_layer.update()

    after = {obj.name: world_positions(obj) for obj in meshes}
    finite = all(bool(numpy.isfinite(points).all()) for points in after.values())
    described = []
    for obj in meshes:
        moved, rest = after[obj.name], before[obj.name]
        entry = {"name": obj.name, "max_displacement": 0.0, "max_edge_stretch": 1.0}
        if numpy.isfinite(moved).all() and len(moved):
            entry["max_displacement"] = round(
                float(numpy.linalg.norm(moved - rest, axis=1).max()), 6)
            was, now = before_edges[obj.name], edge_lengths(obj, moved)
            usable = (was > 1e-9) & (now > 1e-9)
            if ((was > 1e-9) & (now <= 1e-9)).any():
                entry["max_edge_stretch"] = 1e9
            elif usable.any():
                entry["max_edge_stretch"] = round(float(numpy.maximum(
                    now[usable] / was[usable], was[usable] / now[usable]).max()), 6)
            low, high = moved.min(axis=0), moved.max(axis=0)
            entry["bounds_world"] = {"min": [round(float(v), 6) for v in low],
                                     "max": [round(float(v), 6) for v in high]}
        described.append(entry)
    after_overlaps = overlaps(meshes, after)

    # The preview is the changed shape as plain meshes: no skeleton, no morph targets.
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    frozen = []
    for obj in meshes:
        data = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
        frozen.append((obj.name, data, obj.matrix_world.copy()))
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for name, data, matrix in frozen:
        data.name = name
        copy = bpy.data.objects.new(name, data)
        copy.matrix_world = matrix
        scene.collection.objects.link(copy)
    export_glb(Path(job["preview"]))

    args.result.write_text(json.dumps({
        "blender": {"version": bpy.app.version_string},
        "finite": finite,
        "meshes": described,
        "intersections": [
            {"a": pair[0], "b": pair[1], "face_pairs": after_overlaps.get(pair, 0),
             "baseline_face_pairs": count}
            for pair, count in sorted(before_overlaps.items())],
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
