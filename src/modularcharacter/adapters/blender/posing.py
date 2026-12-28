"""Pose a character bone by bone and watch its meshes. Blender only.

`validate` measures an assembled character with this and `convert` a garment that was
given another body's weights, so that the two can be compared. Nothing here decides:
the numbers are judged by the caller.
"""
from __future__ import annotations

import math
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Vector

from modularcharacter.adapters.blender.crossing import Solid, measure_crossings
from modularcharacter.adapters.blender.review import (
    review_object,
    vertex_factors,
    write_review_file,
)
from modularcharacter.adapters.blender.scene import (
    armature_bones,
    character_size,
    edge_bone_labels,
    triangles_of,
    world_matrix,
)
from modularcharacter.adapters.blender.weight_storage import StoredWeights, carried_bones
from modularcharacter.core.pose.classify import classify_rest_pose
from modularcharacter.core.rigging.cape import chain_row
from modularcharacter.core.rigging.fingerprint import world_rest_matrices
from modularcharacter.core.validation.compound import (
    compound_poses,
    mirrored_bone_pairs,
    weight_symmetry,
)
from modularcharacter.core.validation.deformation import (
    area_and_volume,
    find_tears,
    ratio,
    summarize_edge_changes,
)

FOLLOW_OFFSET = Vector((0.37, -0.21, 0.53))


def world_positions(obj, evaluated: bool) -> numpy.ndarray:
    """Vertex positions in world space, at rest or as the current pose deforms them."""
    if evaluated:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        depsgraph.update()
        mesh = obj.evaluated_get(depsgraph).data
    else:
        mesh = obj.data
    flat = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", flat)
    local = numpy.concatenate([flat.reshape(-1, 3), numpy.ones((len(mesh.vertices), 1))], axis=1)
    return (local @ numpy.array(obj.matrix_world).T)[:, :3]


def storable(value: float) -> float:
    """A number JSON can hold: one that is none becomes one no tolerance lets pass."""
    return round(value, 6) if math.isfinite(value) else 1e9


def edges_of(obj) -> numpy.ndarray:
    flat = numpy.empty(len(obj.data.edges) * 2, dtype=numpy.int64)
    obj.data.edges.foreach_get("vertices", flat)
    return flat.reshape(-1, 2)


def edge_lengths(points: numpy.ndarray, edges: numpy.ndarray) -> numpy.ndarray:
    return numpy.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)


def stored_apart(armature, stored: dict[str, StoredWeights]) -> dict[str, float]:
    """For each mesh, how far Unreal's 8-bit weights carry a vertex in the current pose, in cm."""
    carried = carried_bones(armature)
    return {name: weights.largest_distance_cm(carried) for name, weights in stored.items()}


def rest_again(armature) -> None:
    for bone in armature.pose.bones:
        bone.matrix_basis.identity()
    bpy.context.view_layer.update()


def bends_of(armature, meshes) -> dict[str, list]:
    """The deform bones that carry weight of any of the meshes, by what turns at once:
    one bone, or one row of the chains of a cape, which swing together."""
    weighted = set()
    for obj in meshes:
        names = {group.index: group.name for group in obj.vertex_groups}
        for vertex in obj.data.vertices:
            weighted.update(names[g.group] for g in vertex.groups if g.weight > 0)
    turns: dict[str, list] = {}
    for bone in armature.pose.bones:
        if bone.bone.use_deform and bone.name in weighted:
            turns.setdefault(chain_row(bone.name) or bone.name, []).append(bone)
    return turns


def bend(armature, turned, degrees: float) -> None:
    """Turn a bone about its own X axis; bones of a cape backwards, away from the body."""
    world = armature.matrix_world
    for bone in turned:
        if chain_row(bone.name):
            pivot = Matrix.Translation(world @ bone.bone.head_local)
            swing = pivot @ Matrix.Rotation(math.radians(degrees), 4, "X")
            bone.matrix = (world.inverted() @ swing @ pivot.inverted() @ world
                           @ bone.bone.matrix_local)
        else:
            bone.matrix_basis = Matrix.Rotation(math.radians(degrees), 4, "X")
    bpy.context.view_layer.update()


def edge_factors(before: numpy.ndarray, after: numpy.ndarray) -> numpy.ndarray:
    """By what factor each edge changed length, shorter or longer."""
    both = (before > 1e-9) & (after > 1e-9)
    return numpy.where(both, numpy.maximum(
        after / numpy.where(both, before, 1.0), before / numpy.where(both, after, 1.0)),
        numpy.where((before > 1e-9) | (after > 1e-9), 1e9, 1.0))


def pose_tests(armature, meshes, bend_degrees: float, limit: float, tear_limits: dict,
               stored: dict[str, StoredWeights], review_file: Path | None = None) -> dict:
    """Move the whole skeleton, then turn each bone, and watch the meshes."""
    rest = {obj.name: world_positions(obj, evaluated=True) for obj in meshes}
    edges = {obj.name: edges_of(obj) for obj in meshes}
    rest_lengths = {name: edge_lengths(rest[name], edges[name]) for name in rest}
    finite = all(numpy.isfinite(points).all() for points in rest.values())

    # 1. Shift every root bone: a fully and correctly weighted vertex moves exactly as far.
    offset = armature.matrix_world.inverted().to_3x3() @ FOLLOW_OFFSET
    for bone in armature.pose.bones:
        if bone.parent is None:
            bone.matrix = Matrix.Translation(offset) @ bone.matrix
    bpy.context.view_layer.update()
    follow = {}
    for obj in meshes:
        moved = world_positions(obj, evaluated=True)
        finite &= bool(numpy.isfinite(moved).all())
        error = numpy.linalg.norm(moved - rest[obj.name] - numpy.array(FOLLOW_OFFSET), axis=1)
        follow[obj.name] = storable(float(error.max())) if len(error) else 0.0
    rest_again(armature)

    # 2. Turn each bone that carries weight about its own X axis.
    turns = bends_of(armature, meshes)
    size = character_size(armature, meshes)
    midpoints = {name: (rest[name][edges[name][:, 0]] + rest[name][edges[name][:, 1]]) / 2
                 for name in rest}
    worst = {"max_edge_stretch": 1.0, "worst_bone": None, "worst_mesh": None, "tears": None}
    worst_key, worst_shape, torn_poses = None, None, []
    worst_stored = {"name": None, "largest_distance_cm": dict.fromkeys(stored, 0.0)}
    world = armature.matrix_world
    for label, turned in turns.items():
        joints = numpy.array([world @ bone.bone.head_local for bone in turned])
        bend(armature, turned, bend_degrees)
        apart = stored_apart(armature, stored)
        if worst_stored["name"] is None or max(apart.values()) > max(
                worst_stored["largest_distance_cm"].values()):
            worst_stored = {"name": f"bend {label}", "largest_distance_cm": apart}
        for obj in meshes:
            bent = world_positions(obj, evaluated=True)
            if not (numpy.isfinite(bent).all() and numpy.isfinite(rest[obj.name]).all()):
                finite = False      # it fails for that; there are no lengths to compare
                continue
            before, after = rest_lengths[obj.name], edge_lengths(bent, edges[obj.name])
            usable = (before > 1e-9) & (after > 1e-9)
            collapsed = bool(((before > 1e-9) & (after <= 1e-9)).any())
            stretch = 1e9 if collapsed else (
                float(numpy.maximum(after[usable] / before[usable],
                                    before[usable] / after[usable]).max()) if usable.any() else 1.0)
            over = (before > 1e-9) | (after > 1e-9)
            over &= numpy.maximum(before, after) > limit * numpy.minimum(before, after)
            tears = find_tears(
                before[over].tolist(), after[over].tolist(),
                numpy.linalg.norm(midpoints[obj.name][over][:, None] - joints, axis=2)
                .min(axis=1).tolist(),
                size=size, edge_count=len(before), stretch_limit=limit, limits=tear_limits)
            if tears["torn"]:
                torn_poses.append({"bone": label, "mesh": obj.name, **tears})
            key = (tears["torn"], tears["largest_change"], stretch)
            if stretch > 1.0 and (worst_key is None or key > worst_key):
                worst_key = key
                worst = {"max_edge_stretch": round(stretch, 6), "worst_bone": label,
                         "worst_mesh": obj.name, "tears": tears}
                worst_shape = (obj, bent, after)
        for bone in turned:
            bone.matrix_basis.identity()
    rest_again(armature)
    if worst_shape is not None:  # how much of the mesh the worst edge speaks for
        obj, bent, after = worst_shape
        points, pairs = rest[obj.name], edges[obj.name]
        triangles = triangles_of(obj)
        area_before, volume_before = area_and_volume(points.tolist(), triangles)
        area_after, volume_after = area_and_volume(bent.tolist(), triangles)
        worst["edge_changes"] = summarize_edge_changes(
            rest_lengths[obj.name].tolist(), after.tolist(), limit=limit,
            midpoints=((points[pairs[:, 0]] + points[pairs[:, 1]]) / 2).tolist(),
            labels=edge_bone_labels(obj), reference_size=size)
        worst["surface_area_ratio"] = ratio(area_after, area_before)
        worst["volume_ratio"] = ratio(volume_after, volume_before)
        if review_file is not None and worst["tears"]["torn"]:
            factors = edge_factors(rest_lengths[obj.name], after)
            per_vertex = vertex_factors(pairs.tolist(), factors.tolist(), len(points))
            write_review_file(review_file, [
                review_object(f"{obj.name}_bent", obj, bent.tolist(), per_vertex, limit)])
            worst["review_file"] = review_file.name
    return {"finite": bool(finite), "follow_error": follow, "bones_tested": sum(map(len, turns.values())),
            "skeleton_size": round(size, 6), "torn_poses": torn_poses,
            "stored_weights": worst_stored if turns else None, **worst}


def profile_bones(armature) -> list[dict]:
    """The armature's bones as the pose classifier takes them: world-space rest
    matrices. The chains of a cape or skirt hang from the body and are no limbs."""
    bones = armature_bones(armature)
    rest = world_rest_matrices(bones, world_matrix(armature))
    return [{"name": bone["name"], "parent_name": bone["parent"],
             "use_deform": bone["use_deform"], "rest_matrix": rest[bone["name"]]}
            for bone in bones if not chain_row(bone["name"])]


def planned_poses(armature) -> dict:
    """The compound poses for the limbs the classifier finds on this armature."""
    bones = profile_bones(armature)
    return compound_poses(bones, classify_rest_pose(bones))


def take_pose(armature, pose: dict) -> None:
    """Put the armature, at rest, into one of the `planned_poses`."""
    to_armature = armature.matrix_world.to_quaternion().inverted()
    for turn in pose["turns"]:
        bone = armature.pose.bones[turn["bone"]]
        # The axis is given in the world at rest; the bone turns in its own frame.
        axis = bone.bone.matrix_local.to_3x3().inverted() @ (
            to_armature @ Vector(turn["axis"]))
        bone.matrix_basis = Matrix.Rotation(math.radians(turn["degrees"]), 4, axis)
    bpy.context.view_layer.update()


def compound_pose_tests(armature, meshes, others, limit: float, tear_limits: dict,
                        at_rest: list[dict], stored: dict[str, StoredWeights]) -> dict:
    """Pose several bones at once and measure what each pose does: how far edges
    change, whether a mesh tears, and where meshes cut into each other that do not
    at rest. `meshes` follow the armature; `others` have faces and do not.
    Measured and recorded; nothing here is judged."""
    planned = planned_poses(armature)
    if planned["status"] != "measured":
        return planned
    rest = {obj.name: world_positions(obj, evaluated=True) for obj in meshes}
    edges = {obj.name: edges_of(obj) for obj in meshes}
    rest_lengths = {name: edge_lengths(rest[name], edges[name]) for name in rest}
    midpoints = {name: (rest[name][edges[name][:, 0]] + rest[name][edges[name][:, 1]]) / 2
                 for name in rest}
    size = character_size(armature, meshes)
    crossing_at_rest = {(pair["a"], pair["b"]): pair["face_pairs"] for pair in at_rest}
    still = [Solid(obj) for obj in others]
    measured = []
    for pose in planned["poses"]:
        take_pose(armature, pose)
        joints = numpy.array([turn["pivot"] for turn in pose["turns"]])
        apart = stored_apart(armature, stored)
        finite, per_mesh, solids = True, {}, []
        for obj in meshes:
            bent = world_positions(obj, evaluated=True)
            if not (numpy.isfinite(bent).all() and numpy.isfinite(rest[obj.name]).all()):
                finite = False
                per_mesh[obj.name] = {"max_edge_stretch": 1e9, "tears": find_tears(
                    [], [], [], size=size, edge_count=len(edges[obj.name]),
                    stretch_limit=limit, limits=tear_limits)}
                continue
            before, after = rest_lengths[obj.name], edge_lengths(bent, edges[obj.name])
            usable = (before > 1e-9) & (after > 1e-9)
            collapsed = bool(((before > 1e-9) & (after <= 1e-9)).any())
            stretch = 1e9 if collapsed else (
                float(numpy.maximum(after[usable] / before[usable],
                                    before[usable] / after[usable]).max()) if usable.any() else 1.0)
            over = (before > 1e-9) | (after > 1e-9)
            over &= numpy.maximum(before, after) > limit * numpy.minimum(before, after)
            tears = find_tears(
                before[over].tolist(), after[over].tolist(),
                numpy.linalg.norm(midpoints[obj.name][over][:, None] - joints, axis=2)
                .min(axis=1).tolist(),
                size=size, edge_count=len(before), stretch_limit=limit, limits=tear_limits)
            per_mesh[obj.name] = {"max_edge_stretch": round(stretch, 6), "tears": tears}
            solids.append(Solid(obj, bent))
        found, _ = measure_crossings(sorted(solids + still, key=lambda solid: solid.obj.name))
        for pair in found:
            pair["face_pairs_at_rest"] = crossing_at_rest.get((pair["a"], pair["b"]), 0)
        measured.append({
            "name": pose["name"], "skipped": pose["skipped"],
            "turns": [{"bone": turn["bone"], "role": turn["role"], "degrees": turn["degrees"]}
                      for turn in pose["turns"]],
            "finite": finite, "stored_weights_cm": apart, "meshes": per_mesh,
            "torn_meshes": sorted(name for name, entry in per_mesh.items()
                                  if entry["tears"]["torn"]),
            # Only the pairs that cross in this pose; each says how many of its
            # triangle pairs cross at rest.
            "intersections": [pair for pair in found if pair["face_pairs"]],
        })
        for bone in armature.pose.bones:
            bone.matrix_basis.identity()
    bpy.context.view_layer.update()
    return {"status": "measured", "reason": None, "missing": planned["missing"],
            "poses": measured}


def weight_symmetries(armature, meshes) -> dict:
    """For each mesh, how alike the bones of each mirrored pair are weighted."""
    pairs = mirrored_bone_pairs(profile_bones(armature))
    found = {}
    for obj in meshes:
        names = {group.index: group.name for group in obj.vertex_groups}
        totals: dict[str, float] = {}
        for vertex in obj.data.vertices:
            for group in vertex.groups:
                name = names[group.group]
                totals[name] = totals.get(name, 0.0) + group.weight
        found[obj.name] = weight_symmetry(pairs, totals)
    return {"mirrored_bone_pairs": len(pairs), "meshes": found}
