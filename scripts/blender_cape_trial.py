"""Blender side of tools/try_cape.py.

    prepare  read an exported character and say which bones the trial moves
    measure  hold the frames Unreal simulated against the mesh at rest: how far
             edges of the cape stretch, how much of it is inside the body, how the
             chains swing and settle; and keep some frames as files to look at
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    load_source,
    world_matrix,
)
from modularcharacter.core.export.naming import unreal_name  # noqa: E402
from modularcharacter.core.pose.classify import classify_rest_pose  # noqa: E402
from modularcharacter.core.rigging.cape import cape_row  # noqa: E402
from modularcharacter.core.rigging.fingerprint import build_skeleton_profile  # noqa: E402

# What the motion of CapeLibrary.cpp is doing, by the second it starts.
PHASES = (("stand", 0.5), ("run", 1.0), ("stop", 3.0), ("bow", 4.5), ("rise", 6.0),
          ("turn", 7.0), ("settle", 8.5))
PICTURES = {"stand": 0.9, "run": 2.7, "stop": 3.3, "bow": 5.7, "turn": 7.3, "end": 9.4}
INSIDE = 0.006  # of the height: deeper than this is through the body and not resting on it


def scene():
    armature, = (obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    mesh = max((obj for obj in bpy.data.objects if obj.type == "MESH"),
               key=lambda obj: len(obj.data.vertices))
    return armature, mesh


def prepare(export: Path, work: Path) -> None:
    manifest = json.loads((export / "export.json").read_text(encoding="utf-8"))
    fbx = export / manifest["combined"]["file"]
    load_source(fbx)
    armature, _ = scene()
    parents = {bone.name: bone.parent.name if bone.parent else None
               for bone in armature.data.bones}
    roots = sorted(name for name, parent in parents.items()
                   if cape_row(name) and not cape_row(parent or ""))
    if not roots:
        raise SystemExit(f"{fbx.name} has no cape bones; convert it with pose.cape_bones on.")
    profile = build_skeleton_profile(armature.name, armature_bones(armature),
                                     world_matrix(armature), asset_id="trial", unit_scale=1.0)
    found = classify_rest_pose([bone for bone in profile["bones"] if not cape_row(bone["name"])])
    if not found["leg_bones"]:
        raise SystemExit("No legs were found: " + found["reasons"][0])
    knees = {mark["name"]: Vector(mark["position"]) for mark in found["landmarks"]}
    roles = {"chain_roots": roots}
    for side, thigh in found["leg_bones"].items():
        below = [bone for bone in armature.data.bones[thigh].children_recursive]
        calf = min(below, key=lambda bone, side=side: (
            (armature.matrix_world @ bone.head_local) - knees[f"{side}_knee"]).length)
        roles[f"{side}_thigh"], roles[f"{side}_calf"] = [thigh], [calf.name]
    hips = parents[found["leg_bones"]["left"]]
    spine, bone = [], parents[roots[0]]
    while bone and bone != hips:
        spine.insert(0, bone)
        bone = parents[bone]
    roles["spine"] = spine
    (work / "job.json").write_text(json.dumps(
        {"name": manifest["name"], "fbx": str(fbx.resolve()), "roles": roles}, indent=1),
        encoding="utf-8")


def points(path: Path) -> numpy.ndarray:
    """Unreal's centimetres, Y flipped, as Blender's metres."""
    return numpy.fromfile(path, dtype=numpy.float32).reshape(-1, 3) * (0.01, -0.01, 0.01)


def measure(work: Path) -> None:
    job = json.loads((work / "job.json").read_text(encoding="utf-8"))
    unreal = json.loads((work / "unreal.json").read_text(encoding="utf-8"))
    load_source(Path(job["fbx"]))
    armature, mesh = scene()
    world = numpy.array(mesh.matrix_world)
    count = len(mesh.data.vertices)
    flat = numpy.empty(count * 3, dtype=numpy.float32)
    mesh.data.vertices.foreach_get("co", flat)
    rest = flat.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    heads = [armature.matrix_world @ bone.head_local for bone in armature.data.bones]
    size = max(head.z for head in heads) - min(head.z for head in heads)

    tree = KDTree(count)
    imported = points(work / "rest.f32")
    tree = KDTree(len(imported))
    for index, point in enumerate(imported):
        tree.insert(point, index)
    tree.balance()
    matched = [tree.find(point) for point in rest]
    if max(match[2] for match in matched) > 1e-3:
        raise RuntimeError("Unreal's mesh at rest is not the exported one.")
    same = numpy.array([match[1] for match in matched])

    groups = {group.index for group in mesh.vertex_groups if cape_row(group.name)}
    share = numpy.array([sum(g.weight for g in vertex.groups if g.group in groups)
                         / max(sum(g.weight for g in vertex.groups), 1e-9)
                         for vertex in mesh.data.vertices])
    edges = numpy.empty(len(mesh.data.edges) * 2, dtype=numpy.int32)
    mesh.data.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    edges = edges[(share[edges] > 0.01).any(axis=1)]
    before = numpy.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    free = numpy.where(share > 0.9)[0]
    body = [tuple(polygon.vertices) for polygon in mesh.data.polygons
            if all(share[index] == 0 for index in polygon.vertices)]

    def inside(shape: numpy.ndarray) -> set[int]:
        surface = BVHTree.FromPolygons([Vector(point) for point in shape], body)
        found = set()
        for index in free:
            place, normal, _, distance = surface.find_nearest(Vector(shape[index]), 0.08 * size)
            if place is not None and distance > INSIDE * size \
                    and (Vector(shape[index]) - place).normalized().dot(normal) < -0.5:
                found.add(int(index))
        return found

    already = inside(rest)  # as modelled
    tips = {name: unreal["bones"].index(unreal_name(name, bone=True))
            for name in (bone.name for bone in armature.data.bones)
            if cape_row(name) and not armature.data.bones[name].children}
    rate = unreal["frames_per_second"]
    result = {"name": job["name"], "skeleton_size": round(size, 4), "cape_vertices": len(free),
              "inside_at_rest": len(already), "physics_asset": unreal["physics_asset"]}
    for label in unreal["frames"]:
        frames, paths = [], []
        for number in range(unreal["frames"][label]):
            shape = points(work / label / f"frame_{number:03d}.f32")[same]
            joints = points(work / label / f"bones_{number:03d}.f32")
            after = numpy.linalg.norm(shape[edges[:, 0]] - shape[edges[:, 1]], axis=1)
            longer = numpy.maximum(before, after) > 1.5 * numpy.minimum(before, after)
            change = numpy.where(longer, abs(after - before), 0.0) / size
            paths.append(numpy.array([joints[index] for index in tips.values()]))
            frames.append({"time": round(number / rate, 3),
                           "largest_change": round(float(change.max()), 4),
                           "long_changes": int((change > 0.03).sum()),
                           "inside": len(inside(shape) - already) if number % 2 == 0 else None})
            for picture, moment in PICTURES.items():
                if label == "simulated" and number == round(moment * rate):
                    keep(mesh, shape, share, numpy.unique(edges[change > 0.03]),
                         work / f"{picture}.blend")
        moved = numpy.array(paths)
        speed = numpy.linalg.norm(numpy.diff(moved, axis=0), axis=2) * rate
        phases = {}
        for (phase, start), end in zip(PHASES, [*(p[1] for p in PHASES[1:]), 99.0], strict=True):
            chosen = [index for index, frame in enumerate(frames) if start <= frame["time"] < end]
            if not chosen:
                continue
            offset = moved[chosen] - moved[round(0.9 * rate)]
            phases[phase] = {
                "largest_change": max(frames[i]["largest_change"] for i in chosen),
                "long_changes": max(frames[i]["long_changes"] for i in chosen),
                "inside": max((frames[i]["inside"] for i in chosen
                               if frames[i]["inside"] is not None), default=None),
                "depth_cm": max(depth for index, depth in enumerate(unreal["depths_cm"][label])
                                if start <= index / 60 < end),
                "tips_back_m": round(float(offset[..., 1].mean(axis=1).max()), 3),
                "tips_up_m": round(float(offset[..., 2].mean(axis=1).max()), 3),
                "tip_speed_at_end": round(float(speed[min(chosen[-1], len(speed)) - 1].max()), 3)}
        result[label] = {"phases": phases, "frames": frames}
    (work / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


def keep(mesh, shape: numpy.ndarray, share: numpy.ndarray, torn: numpy.ndarray,
         path: Path) -> None:
    """Save one frame as a plain mesh, the cape tinted and overstretched edges red."""
    data = bpy.data.meshes.new(path.stem)
    data.from_pydata(shape.tolist(), [], [tuple(p.vertices) for p in mesh.data.polygons])
    colours = data.color_attributes.new("edge_change", "FLOAT_COLOR", "POINT")
    for index, value in enumerate(share):
        colours.data[index].color = (0.85, 0.85 - 0.25 * value, 0.85 - 0.45 * value, 1.0)
    for index in torn:
        colours.data[index].color = (1.0, 0.0, 0.0, 1.0)
    obj = bpy.data.objects.new(path.stem, data)
    holder = bpy.data.scenes.new(path.stem)
    holder.collection.objects.link(obj)
    bpy.data.libraries.write(str(path), {holder}, fake_user=True)
    bpy.data.scenes.remove(holder)
    bpy.data.objects.remove(obj)
    bpy.data.meshes.remove(data)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "measure"])
    parser.add_argument("--export", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.mode == "prepare":
        prepare(args.export, args.work)
    else:
        measure(args.work)


if __name__ == "__main__":
    main()
