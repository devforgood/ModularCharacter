"""Blender background-mode measurement of an assembled character.

Normally started by `python -m modularcharacter validate`; see docs/VALIDATION.md.
Opens the assembled file, measures it and poses it. Decides nothing: the numbers
are judged by modularcharacter.core.validation.assembly. The file is not changed.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.review import (  # noqa: E402
    crossing_object,
    review_object,
    vertex_factors,
    write_review_file,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    edge_bone_labels,
    load_source,
    triangles_of,
    world_matrix,
)
from modularcharacter.core.inspection.topology import welded_topology_stats  # noqa: E402
from modularcharacter.core.rigging.cape import chain_row  # noqa: E402
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    bind_pose_fingerprint,
    deform_rest_matrices,
    structural_fingerprint,
)
from modularcharacter.core.validation.deformation import (  # noqa: E402
    area_and_volume,
    find_tears,
    ratio,
    skeleton_size,
    summarize_edge_changes,
)

from modularcharacter.core.validation.intersections import summarize_crossing  # noqa: E402

FOLLOW_OFFSET = Vector((0.37, -0.21, 0.53))


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--bend-degrees", type=float, default=30.0)
    parser.add_argument("--edge-stretch-limit", type=float, default=1.5)
    parser.add_argument("--tear-limits", type=json.loads, default={})
    parser.add_argument("--review-file", type=Path,
                        help="where to write the worst pose when a mesh tears")
    parser.add_argument("--intersection-review-file", type=Path,
                        help="where to write the parts that cross, with the crossing marked")
    parser.add_argument("--weld-tolerance", type=float, default=1e-5)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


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


def edges_of(obj) -> numpy.ndarray:
    flat = numpy.empty(len(obj.data.edges) * 2, dtype=numpy.int64)
    obj.data.edges.foreach_get("vertices", flat)
    return flat.reshape(-1, 2)


def edge_lengths(points: numpy.ndarray, edges: numpy.ndarray) -> numpy.ndarray:
    return numpy.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)


def describe_mesh(obj, armature, weld_tolerance: float) -> dict:
    mesh = obj.data
    bone_names = {bone.name for bone in armature.data.bones} if armature else set()
    bone_groups = {group.index for group in obj.vertex_groups if group.name in bone_names}
    unweighted, worst_sum = 0, 0.0
    for vertex in mesh.vertices:
        weights = [g.weight for g in vertex.groups if g.group in bone_groups and g.weight > 0]
        if not weights:
            unweighted += 1
        else:
            worst_sum = max(worst_sum, abs(sum(weights) - 1.0))
    polygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    positions = [tuple(point) for point in world_positions(obj, evaluated=False)]
    welded = welded_topology_stats(polygons, positions, weld_tolerance)
    used = sorted({polygon.material_index for polygon in mesh.polygons})
    slots = obj.material_slots
    return {
        "name": obj.name,
        "vertex_count": len(mesh.vertices),
        "polygon_count": len(mesh.polygons),
        "bound_to_skeleton": armature is not None and any(
            m.type == "ARMATURE" and m.object == armature for m in obj.modifiers),
        "unweighted_vertex_count": unweighted,
        "max_weight_sum_error": round(worst_sum, 6),
        "boundary_edge_count": welded["boundary_edge_count"],
        "non_manifold_edge_count": welded["non_manifold_edge_count"],
        "materials": [slots[index].material.name
                      if index < len(slots) and slots[index].material else None
                      for index in used],
    }


class Solid:
    """A mesh at rest as triangles in world space, with what a crossing is described by."""

    def __init__(self, obj) -> None:
        self.obj = obj
        self.points = world_positions(obj, evaluated=False)
        self.triangles = triangles_of(obj)
        self.tree = BVHTree.FromPolygons([Vector(point) for point in self.points],
                                         self.triangles, all_triangles=True)

    def areas(self) -> list[float]:
        if not self.triangles:
            return []
        corners = self.points[numpy.array(self.triangles)]
        cross = numpy.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        return (numpy.linalg.norm(cross, axis=1) / 2.0).tolist()

    def bones(self) -> list[str | None]:
        """For each triangle, the vertex group most of its corners are weighted to most."""
        names = {group.index: group.name for group in self.obj.vertex_groups}
        dominant = []
        for vertex in self.obj.data.vertices:
            strongest = max(vertex.groups, key=lambda g: g.weight, default=None)
            dominant.append(names.get(strongest.group) if strongest else None)
        found = []
        for triangle in self.triangles:
            first, second, third = (dominant[index] for index in triangle)
            found.append(second if second == third else first)
        return found

    def distances(self, faces, other: Solid) -> dict[int, float]:
        """For each of these triangles, how far its farthest corner is from `other`."""
        far: dict[int, float] = {}
        reach: dict[int, float] = {}
        for face in faces:
            worst = 0.0
            for index in self.triangles[face]:
                if index not in reach:
                    nearest = other.tree.find_nearest(Vector(self.points[index]))
                    reach[index] = nearest[3] if nearest[3] is not None else 0.0
                worst = max(worst, reach[index])
            far[face] = worst
        return far


def crossings(solids: list, review_file: Path | None) -> list[dict]:
    """Every pair of meshes: how many of their triangles cross, where and how far."""
    found = []
    marked: dict[str, set[int]] = {}
    for index, first in enumerate(solids):
        for second in solids[index + 1:]:
            pairs = first.tree.overlap(second.tree)
            entry = {"a": first.obj.name, "b": second.obj.name, "face_pairs": len(pairs)}
            if pairs:
                in_a = sorted({pair[0] for pair in pairs})
                in_b = sorted({pair[1] for pair in pairs})
                both = numpy.concatenate([first.points, second.points])
                entry.update(summarize_crossing(
                    pairs, areas=(first.areas(), second.areas()),
                    bones=(first.bones(), second.bones()),
                    distances=(first.distances(in_a, second), second.distances(in_b, first)),
                    extent=float(both[:, 2].max() - both[:, 2].min())))
                for solid, faces in ((first, in_a), (second, in_b)):
                    marked.setdefault(solid.obj.name, set()).update(
                        vertex for face in faces for vertex in solid.triangles[face])
            found.append(entry)
    if review_file is not None and marked:
        write_review_file(review_file, [
            crossing_object(f"{solid.obj.name}_crossing", solid.obj, solid.points.tolist(),
                            sorted(marked[solid.obj.name]))
            for solid in solids if solid.obj.name in marked])
    return found


def pose_tests(armature, meshes, bend_degrees: float, limit: float, tear_limits: dict,
               review_file: Path | None = None) -> dict:
    """Move the whole skeleton, then turn each bone, and watch the meshes."""
    rest = {obj.name: world_positions(obj, evaluated=True) for obj in meshes}
    edges = {obj.name: edges_of(obj) for obj in meshes}
    rest_lengths = {name: edge_lengths(rest[name], edges[name]) for name in rest}
    finite = all(numpy.isfinite(points).all() for points in rest.values())

    def reset():
        for bone in armature.pose.bones:
            bone.matrix_basis.identity()
        bpy.context.view_layer.update()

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
        follow[obj.name] = round(float(error.max()), 6) if len(error) else 0.0
    reset()

    # 2. Turn each bone that carries weight about its own X axis.
    weighted = set()
    for obj in meshes:
        names = {group.index: group.name for group in obj.vertex_groups}
        for vertex in obj.data.vertices:
            weighted.update(names[g.group] for g in vertex.groups if g.weight > 0)
    bones = [bone for bone in armature.pose.bones
             if bone.bone.use_deform and bone.name in weighted]
    size = skeleton_size([armature.matrix_world @ bone.head_local
                          for bone in armature.data.bones if bone.use_deform])
    midpoints = {name: (rest[name][edges[name][:, 0]] + rest[name][edges[name][:, 1]]) / 2
                 for name in rest}
    worst = {"max_edge_stretch": 1.0, "worst_bone": None, "worst_mesh": None, "tears": None}
    worst_key, worst_shape, torn_poses = None, None, []
    # The chains of a cape swing together: the bones of one row are turned at once,
    # backwards, away from the body.
    turns: dict[str, list] = {}
    for bone in bones:
        turns.setdefault(chain_row(bone.name) or bone.name, []).append(bone)
    world = armature.matrix_world
    for label, turned in turns.items():
        joints = numpy.array([world @ bone.bone.head_local for bone in turned])
        for bone in turned:
            if chain_row(bone.name):
                pivot = Matrix.Translation(world @ bone.bone.head_local)
                swing = pivot @ Matrix.Rotation(math.radians(bend_degrees), 4, "X")
                bone.matrix = (world.inverted() @ swing @ pivot.inverted() @ world
                               @ bone.bone.matrix_local)
            else:
                bone.matrix_basis = Matrix.Rotation(math.radians(bend_degrees), 4, "X")
        bpy.context.view_layer.update()
        for obj in meshes:
            bent = world_positions(obj, evaluated=True)
            finite &= bool(numpy.isfinite(bent).all())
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
    reset()
    if worst_shape is not None:  # how much of the mesh the worst edge speaks for
        obj, bent, after = worst_shape
        points, pairs = rest[obj.name], edges[obj.name]
        triangles = triangles_of(obj)
        area_before, volume_before = area_and_volume(points.tolist(), triangles)
        area_after, volume_after = area_and_volume(bent.tolist(), triangles)
        worst["edge_changes"] = summarize_edge_changes(
            rest_lengths[obj.name].tolist(), after.tolist(), limit=limit,
            midpoints=((points[pairs[:, 0]] + points[pairs[:, 1]]) / 2).tolist(),
            labels=edge_bone_labels(obj))
        worst["surface_area_ratio"] = ratio(area_after, area_before)
        worst["volume_ratio"] = ratio(volume_after, volume_before)
        if review_file is not None and worst["tears"]["torn"]:
            before = rest_lengths[obj.name]
            both = (before > 1e-9) & (after > 1e-9)
            factors = numpy.where(both, numpy.maximum(
                after / numpy.where(both, before, 1.0), before / numpy.where(both, after, 1.0)),
                numpy.where((before > 1e-9) | (after > 1e-9), 1e9, 1.0))
            per_vertex = vertex_factors(pairs.tolist(), factors.tolist(), len(points))
            write_review_file(review_file, [
                review_object(f"{obj.name}_bent", obj, bent.tolist(), per_vertex, limit)])
            worst["review_file"] = review_file.name
    return {"finite": bool(finite), "follow_error": follow, "bones_tested": len(bones),
            "skeleton_size": round(size, 6), "torn_poses": torn_poses, **worst}


def main():
    args = arguments()
    load_source(args.input.expanduser().resolve() if args.input else None)
    scene = bpy.context.scene
    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    meshes = sorted((obj for obj in scene.objects if obj.type == "MESH"), key=lambda o: o.name)
    armature = armatures[0] if len(armatures) == 1 else None

    result = {
        "blender": {"version": bpy.app.version_string},
        "armature_count": len(armatures),
        "other_objects": sorted(obj.name for obj in scene.objects
                                if obj.type not in ("MESH", "ARMATURE")),
        "meshes": [describe_mesh(obj, armature, args.weld_tolerance) for obj in meshes],
        "missing_images": sorted(
            image.name for image in bpy.data.images
            if image.source == "FILE" and image.packed_file is None
            and not Path(bpy.path.abspath(image.filepath)).is_file()
        ),
        "skeleton_fingerprint": None,
        "bind_pose_fingerprint": None,
        "rest_matrices": None,
        "pose": None,
        "intersections": [],
    }
    if armature is not None:
        bones = armature_bones(armature)
        result["skeleton_fingerprint"] = structural_fingerprint(bones)
        result["bind_pose_fingerprint"] = bind_pose_fingerprint(bones, world_matrix(armature))
        result["rest_matrices"] = deform_rest_matrices(bones, world_matrix(armature))
        bound = [obj for obj in meshes if obj.data.polygons and any(
            m.type == "ARMATURE" and m.object == armature for m in obj.modifiers)]
        if bound:
            result["pose"] = pose_tests(armature, bound, args.bend_degrees,
                                        args.edge_stretch_limit, args.tear_limits,
                                        args.review_file)

    result["intersections"] = crossings(
        [Solid(obj) for obj in meshes if obj.data.polygons], args.intersection_review_file)

    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Measured {len(meshes)} meshes.")


if __name__ == "__main__":
    main()
