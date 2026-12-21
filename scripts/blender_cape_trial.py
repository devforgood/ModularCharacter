"""Blender side of tools/try_cape.py.

    prepare  read an exported character and say which bones the trial moves
    measure  hold the frames Unreal simulated against the mesh at rest: how far
             edges of the cloth stretch, how the chains swing and settle; and keep some frames as files to look at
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
from modularcharacter.core.rigging.cape import chain_row  # noqa: E402
from modularcharacter.core.rigging.fingerprint import build_skeleton_profile  # noqa: E402

# What the motion of CapeLibrary.cpp does without an animation: from, to, and a moment
# worth a picture, in seconds.
PHASES = [{"name": name, "start": start, "end": end, "picture": picture}
          for name, start, end, picture in (
              ("stand", 0.5, 1.0, 0.9), ("run", 1.0, 3.0, 2.7), ("stop", 3.0, 4.5, 3.3),
              ("bow", 4.5, 6.0, 5.7), ("rise", 6.0, 7.0, 6.9), ("turn", 7.0, 8.5, 7.3),
              ("settle", 8.5, 9.6, 9.4))]
# What differs from the defaults in CapeLibrary.h. A skirt hangs around the legs and has
# no room to swing in; light or free to swing far out behind it comes through the cape in
# a quick turn; and in front a knee parts its chains and stays outside unless they are tied
# to the thigh.
SETTINGS = {"cape": {}, "skirt": {"inward": 10.0, "inward_below": 10.0, "outward": 35.0,
                                  "mass": 3.0, "angular_damping": 8.0, "tie_slack": 0.35,
                                  "outward_in_front": 70.0, "leg_slack": 0.06}}


# Chains further apart than this around the body, in degrees, have an opening between them.
OPENING = 75.0


def closed(armature, roots: list[str]) -> bool:
    """Whether chains go all the way around the bone they hang on."""
    bones = [armature.data.bones[root] for root in roots]
    middle = armature.matrix_world @ bones[0].parent.head_local
    angles = sorted(numpy.degrees(numpy.arctan2(at.x, -at.y)) for at in (
        armature.matrix_world @ bone.head_local - middle for bone in bones))
    return bool(max(numpy.diff([*angles, angles[0] + 360.0])) < OPENING)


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
                   if chain_row(name) and not chain_row(parent or ""))
    if not roots:
        raise SystemExit(f"{fbx.name} has no cape or skirt bones; convert it with "
                         "pose.cape_bones or pose.skirt_bones on.")
    profile = build_skeleton_profile(armature.name, armature_bones(armature),
                                     world_matrix(armature), asset_id="trial", unit_scale=1.0)
    found = classify_rest_pose([bone for bone in profile["bones"] if not chain_row(bone["name"])])
    if not found["leg_bones"]:
        raise SystemExit("No legs were found: " + found["reasons"][0])
    knees = {mark["name"]: Vector(mark["position"]) for mark in found["landmarks"]}
    cloths: dict[str, list[str]] = {}
    for root in roots:
        cloths.setdefault(root.partition("_")[0], []).append(root)
    roles = {}
    for side, thigh in found["leg_bones"].items():
        below = [bone for bone in armature.data.bones[thigh].children_recursive]
        calf = min(below, key=lambda bone, side=side: (
            (armature.matrix_world @ bone.head_local) - knees[f"{side}_knee"]).length)
        roles[f"{side}_thigh"], roles[f"{side}_calf"] = [thigh], [calf.name]
    hips = parents[found["leg_bones"]["left"]]
    # Up to the bone the highest cloth hangs on, or the first that arms hang on.
    spine, bone = [], max((parents[root] for root in roots), key=lambda name: (
        armature.data.bones[name].head_local - armature.data.bones[hips].head_local).length)
    if bone == hips and found["arm_bones"]:
        bone = parents[parents[found["arm_bones"]["left"]]]
    while bone and bone != hips:
        spine.insert(0, bone)
        bone = parents[bone]
    roles["spine"] = spine
    (work / "job.json").write_text(json.dumps(
        {"name": manifest["name"], "fbx": str(fbx.resolve()), "roles": roles,
         "arms": sorted((found["arm_bones"] or {}).values()),
         "cloths": [{"name": name, "chain_roots": found_roots,
                     "closed": name.startswith("skirt") and closed(armature, found_roots),
                     "settings": SETTINGS[name.rstrip("0123456789")]}
                    for name, found_roots in cloths.items()]}, indent=1),
        encoding="utf-8")


def points(path: Path) -> numpy.ndarray:
    """Unreal's centimetres, Y flipped, as Blender's metres."""
    return numpy.fromfile(path, dtype=numpy.float32).reshape(-1, 3) * (0.01, -0.01, 0.01)


class Cover:
    """Counts the vertices of the legs that cloth hides at rest and no longer does."""

    DIRECTIONS = [Vector((numpy.cos(turn), numpy.sin(turn), lift)).normalized()
                  for turn in numpy.linspace(0.0, 2.0 * numpy.pi, 16, endpoint=False)
                  for lift in (0.0, 0.5)]

    def __init__(self, mesh, rest: numpy.ndarray, share: numpy.ndarray, legs: set[str]) -> None:
        self.faces = [tuple(polygon.vertices) for polygon in mesh.data.polygons]
        names = {group.index: group.name for group in mesh.vertex_groups}
        follow = [index for index, vertex in enumerate(mesh.data.vertices)
                  if share[index] < 0.01 and vertex.groups
                  and names[max(vertex.groups, key=lambda g: g.weight).group] in legs]
        self.hidden = follow[::max(1, len(follow) // 1500)]
        self.hidden = [index for index, open_ways in zip(
            self.hidden, self.open_ways(rest), strict=True) if open_ways == 0]

    def open_ways(self, shape: numpy.ndarray) -> list[int]:
        """For each vertex looked at, in how many directions nothing lies before it."""
        surface = BVHTree.FromPolygons([Vector(point) for point in shape], self.faces)
        found = []
        for index in self.hidden:
            at = Vector(shape[index])
            found.append(sum(surface.ray_cast(at + 0.002 * way, way)[0] is None
                             for way in self.DIRECTIONS))
        return found

    def uncovered(self, shape: numpy.ndarray) -> float:
        """The share that can be seen from at least a quarter of all around."""
        ways = self.open_ways(shape)
        return sum(way >= len(self.DIRECTIONS) / 4 for way in ways) / max(len(ways), 1)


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

    groups = {group.index for group in mesh.vertex_groups if chain_row(group.name)}
    share = numpy.array([sum(g.weight for g in vertex.groups if g.group in groups)
                         / max(sum(g.weight for g in vertex.groups), 1e-9)
                         for vertex in mesh.data.vertices])
    lifted = points(work / "lifted.f32")
    tree = KDTree(len(lifted))
    for index, point in enumerate(lifted):
        tree.insert(point, index)
    tree.balance()
    matched = [tree.find(point) for point in rest + share[:, None] * (0.0, 0.0, 10.0)]
    if max(match[2] for match in matched) > 5e-3:
        raise RuntimeError("Unreal's mesh is not the exported one.")
    same = numpy.array([match[1] for match in matched])
    if abs(points(work / "rest.f32")[same] - rest).max() > 1e-3:
        raise RuntimeError("Unreal's mesh at rest is not the exported one.")

    edges = numpy.empty(len(mesh.data.edges) * 2, dtype=numpy.int32)
    mesh.data.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    edges = edges[(share[edges] > 0.01).any(axis=1)]
    before = numpy.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    belongs = {}
    for piece in job["cloths"]:
        own = {group.index for group in mesh.vertex_groups
               if group.name.startswith(piece["name"] + "_")}
        held = numpy.array([any(g.group in own and g.weight > 0.01 for g in vertex.groups)
                            for vertex in mesh.data.vertices])
        belongs[piece["name"]] = held[edges].any(axis=1)
    tips = {name: unreal["bones"].index(unreal_name(name, bone=True))
            for name in (bone.name for bone in armature.data.bones)
            if name.startswith(job["cloths"][0]["name"] + "_")
            and not armature.data.bones[name].children}
    rate = unreal["frames_per_second"]
    result = {"name": job["name"], "skeleton_size": round(size, 4), "cloth_vertices": int((share > 0.9).sum()),
              "physics_asset": unreal["physics_asset"]}
    plan = job.get("phases", PHASES)
    legs = {name for key in ("left_thigh", "left_calf", "right_thigh", "right_calf")
            for name in job["roles"][key]}
    cover = Cover(mesh, rest, share, legs)
    # A clip carries the character away; it is drawn, and its cape followed, from the hips.
    root = unreal["bones"].index(unreal_name(job["hips"], bone=True)) if "hips" in job else None
    for label in unreal["frames"]:
        frames, paths = [], []
        for number in range(unreal["frames"][label]):
            shape = points(work / label / f"frame_{number:03d}.f32")[same]
            joints = points(work / label / f"bones_{number:03d}.f32")
            after = numpy.linalg.norm(shape[edges[:, 0]] - shape[edges[:, 1]], axis=1)
            longer = numpy.maximum(before, after) > 1.5 * numpy.minimum(before, after)
            change = numpy.where(longer, abs(after - before), 0.0) / size
            each = {name: round(float(change[of].max(initial=0.0)), 4)
                    for name, of in belongs.items()}
            hips = joints[root] * (1.0, 1.0, 0.0) if root is not None else numpy.zeros(3)
            paths.append(numpy.array([joints[index] for index in tips.values()]) - hips)
            frames.append({"time": round(number / rate, 3),
                           "largest_change": round(float(change.max()), 4),
                           "by_cloth": each,
                           "long_changes": int((change > 0.03).sum()),
                           "uncovered": round(cover.uncovered(shape), 4)
                           if label == "simulated" and number % 3 == 0 else None})
            for phase in plan:
                moment = phase.get("picture", (phase["start"] + phase["end"]) / 2)
                if label == "simulated" and number == round(moment * rate):
                    keep(mesh, shape - hips, share, numpy.unique(edges[change > 0.03]),
                         work / f"{phase['name']}.blend")
        moved = numpy.array(paths)
        speed = numpy.linalg.norm(numpy.diff(moved, axis=0), axis=2) * rate
        phases = {}
        for phase in plan:
            start, end = phase["start"], phase["end"]
            chosen = [index for index, frame in enumerate(frames) if start <= frame["time"] < end]
            if not chosen:
                continue
            offset = moved[chosen] - moved[round(0.9 * rate)]
            phases[phase["name"]] = {
                "largest_change": max(frames[i]["largest_change"] for i in chosen),
                "by_cloth": {name: max(frames[i]["by_cloth"][name] for i in chosen)
                             for name in belongs},
                "long_changes": max(frames[i]["long_changes"] for i in chosen),
                "uncovered": max((frames[i]["uncovered"] for i in chosen
                                  if frames[i]["uncovered"] is not None), default=None),
                "depth_cm": max(depth for index, depth in enumerate(unreal["depths_cm"][label])
                                if start <= index / 60 < end),
                "crossed": max(number for index, number in enumerate(unreal["crossed"][label])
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
