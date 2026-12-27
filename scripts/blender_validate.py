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

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.review import (  # noqa: E402
    crossing_object,
    seam_object,
    review_object,
    vertex_factors,
    write_review_file,
)
from modularcharacter.adapters.blender.crossing import (  # noqa: E402
    Solid,
    measure_crossings,
    measure_shared_surfaces,
)
from modularcharacter.adapters.blender.open_edges import (  # noqa: E402
    edge_offset,
    match_edges,
    open_edges_with_folds,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    bounds_of,
    edge_bone_labels,
    load_source,
    only_bone,
    triangles_of,
    world_matrix,
)
from modularcharacter.adapters.blender.weight_storage import (  # noqa: E402
    StoredWeights,
    carried_bones,
)
from modularcharacter.core.inspection.structure import root_bones, scale_findings  # noqa: E402
from modularcharacter.core.inspection.topology import welded_topology_stats  # noqa: E402
from modularcharacter.core.pose.classify import classify_rest_pose  # noqa: E402
from modularcharacter.core.rigging.cape import chain_row  # noqa: E402
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    bind_pose_fingerprint,
    deform_rest_matrices,
    structural_fingerprint,
    world_rest_matrices,
)
from modularcharacter.core.validation.compound import (  # noqa: E402
    compound_poses,
    mirrored_bone_pairs,
    weight_symmetry,
)
from modularcharacter.core.validation.deformation import (  # noqa: E402
    area_and_volume,
    find_tears,
    ratio,
    skeleton_size,
    summarize_edge_changes,
)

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
    parser.add_argument("--seam-review-file", type=Path,
                        help="where to write the meshes with their open edges marked")
    parser.add_argument("--seam-baseline", type=Path,
                        help="JSON file: where the open edges of the parts were, by part")
    parser.add_argument("--anchored", type=json.loads, default={},
                        help="JSON object: the bone of each mesh an anchor placed")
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


def storable(value: float) -> float:
    """A number JSON can hold: one that is none becomes one no tolerance lets pass."""
    return round(value, 6) if math.isfinite(value) else 1e9


def edges_of(obj) -> numpy.ndarray:
    flat = numpy.empty(len(obj.data.edges) * 2, dtype=numpy.int64)
    obj.data.edges.foreach_get("vertices", flat)
    return flat.reshape(-1, 2)


def edge_lengths(points: numpy.ndarray, edges: numpy.ndarray) -> numpy.ndarray:
    return numpy.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)


SMALL_WEIGHT = 1 / 255  # one step of a weight stored in 8 bits


def describe_mesh(obj, armature, weld_tolerance: float) -> dict:
    mesh = obj.data
    bone_names = {bone.name for bone in armature.data.bones} if armature else set()
    bone_groups = {group.index for group in obj.vertex_groups if group.name in bone_names}
    unweighted, worst_sum = 0, 0.0
    bones_per_vertex: dict[int, int] = {}  # number of bones -> vertices weighted to that many
    small_weights = 0
    for vertex in mesh.vertices:
        weights = [g.weight for g in vertex.groups if g.group in bone_groups and g.weight > 0]
        if not weights:
            unweighted += 1
        else:
            worst_sum = max(worst_sum, abs(sum(weights) - 1.0))
            bones_per_vertex[len(weights)] = bones_per_vertex.get(len(weights), 0) + 1
            small_weights += sum(1 for weight in weights if weight < SMALL_WEIGHT)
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
        "max_bone_influences": max(bones_per_vertex, default=0),
        "bone_influence_counts": {str(count): bones_per_vertex[count]
                                  for count in sorted(bones_per_vertex)},
        "small_weight_count": small_weights,
        "scale": [round(value, 6) for value in obj.scale],
        "scale_findings": scale_findings(obj.scale),
        # Its own scale and that of everything above it, the armature's too.
        "mirrored_in_scene": obj.matrix_world.is_negative,
        "morph_targets": ([key.name for key in mesh.shape_keys.key_blocks[1:]]
                          if mesh.shape_keys else []),
        "boundary_edge_count": welded["boundary_edge_count"],
        "non_manifold_edge_count": welded["non_manifold_edge_count"],
        "materials": [slots[index].material.name
                      if index < len(slots) and slots[index].material else None
                      for index in used],
    }


def compare_open_edges(obj, known: dict | None, weld_tolerance: float
                       ) -> tuple[dict | None, object | None]:
    """The open edges of a mesh against those its part had, by place: how many are
    edges the asset as it was given has, how many the part got when it was cut, how
    many the part does not have at all, and how many of the part's are missing.
    None when nothing is known of the part's (`known`).

    Also a copy of the mesh for a person to look at, with a bar along each open edge
    in the colour of its kind, when any of them is not plainly the asset's own."""
    points = world_positions(obj, evaluated=False)
    pairs, folds = open_edges_with_folds(obj, points, weld_tolerance)
    edges = points[pairs].reshape(-1, 2, 3)
    cut: set[int] = set()
    matched = [-1] * len(edges)
    if known is not None:
        reference = numpy.array(known["edges"], dtype=numpy.float64).reshape(-1, 2, 3)
        matched = match_edges(edges, reference, known["tolerance"])
        cut = set(known["not_as_given"])
    kinds = ["fold" if fold else "asset" if match >= 0 and match not in cut else "other"
             for fold, match in zip(folds, matched, strict=True)]
    drawn = [(int(pair[0]), int(pair[1]), kind)
             for pair, kind in zip(pairs, kinds, strict=True)]
    review = (seam_object(f"{obj.name}_open_edges", obj, points.tolist(), drawn)
              if any(kind != "asset" for kind in kinds) else None)
    if known is None:
        return None, review
    return {
        "compared_with": known["compared_with"],
        "count": len(edges),
        "as_given": sum(1 for match in matched if match >= 0 and match not in cut),
        "opened_by_cut": sum(1 for match in matched if match in cut),
        "not_in_part": sum(1 for match in matched if match < 0),
        "missing": len(reference) - sum(1 for match in matched if match >= 0),
        # Open edges that end where more than two faces meet: a fold or a fin.
        "at_folds": int(folds.sum()),
        # How far the matched edges really lie apart, against the tolerance they
        # were matched within: what the tolerance can be calibrated on.
        "tolerance": known["tolerance"],
        "max_offset": round(max((edge_offset(edge, reference[match])
                                 for edge, match in zip(edges, matched, strict=True)
                                 if match >= 0), default=0.0), 9),
    }, review


def crossings(solids: list, review_file: Path | None) -> list[dict]:
    """Every pair of meshes: how many of their triangles cross, where and how far,
    and how much of their surface is in the same place (`same_surface`)."""
    found, marked = measure_crossings(solids)
    shared = measure_shared_surfaces(solids)
    for pair in found:
        if (pair["a"], pair["b"]) in shared:
            pair["same_surface"] = shared[pair["a"], pair["b"]]
    if review_file is not None and marked:
        write_review_file(review_file, [
            crossing_object(f"{solid.obj.name}_crossing", solid.obj, solid.points.tolist(),
                            sorted(marked[solid.obj.name]))
            for solid in solids if solid.obj.name in marked])
    return found


def stored_apart(armature, stored: dict[str, StoredWeights]) -> dict[str, float]:
    """For each mesh, how far Unreal's 8-bit weights carry a vertex in the current pose, in cm."""
    carried = carried_bones(armature)
    return {name: weights.largest_distance_cm(carried) for name, weights in stored.items()}


def pose_tests(armature, meshes, bend_degrees: float, limit: float, tear_limits: dict,
               stored: dict[str, StoredWeights], review_file: Path | None = None) -> dict:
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
        follow[obj.name] = storable(float(error.max())) if len(error) else 0.0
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
    worst_stored = {"name": None, "largest_distance_cm": dict.fromkeys(stored, 0.0)}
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
            labels=edge_bone_labels(obj), reference_size=size)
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


def compound_pose_tests(armature, meshes, others, limit: float, tear_limits: dict,
                        at_rest: list[dict], stored: dict[str, StoredWeights]) -> dict:
    """Pose several bones at once and measure what each pose does: how far edges
    change, whether a mesh tears, and where meshes cut into each other that do not
    at rest. `meshes` follow the armature; `others` have faces and do not.
    Measured and recorded; nothing here is judged."""
    bones = profile_bones(armature)
    planned = compound_poses(bones, classify_rest_pose(bones))
    if planned["status"] != "measured":
        return planned
    rest = {obj.name: world_positions(obj, evaluated=True) for obj in meshes}
    edges = {obj.name: edges_of(obj) for obj in meshes}
    rest_lengths = {name: edge_lengths(rest[name], edges[name]) for name in rest}
    midpoints = {name: (rest[name][edges[name][:, 0]] + rest[name][edges[name][:, 1]]) / 2
                 for name in rest}
    size = skeleton_size([armature.matrix_world @ bone.head_local
                          for bone in armature.data.bones if bone.use_deform])
    crossing_at_rest = {(pair["a"], pair["b"]): pair["face_pairs"] for pair in at_rest}
    to_armature = armature.matrix_world.to_quaternion().inverted()
    still = [Solid(obj) for obj in others]
    measured = []
    for pose in planned["poses"]:
        for turn in pose["turns"]:
            bone = armature.pose.bones[turn["bone"]]
            # The axis is given in the world at rest; the bone turns in its own frame.
            axis = bone.bone.matrix_local.to_3x3().inverted() @ (
                to_armature @ Vector(turn["axis"]))
            bone.matrix_basis = Matrix.Rotation(math.radians(turn["degrees"]), 4, axis)
        bpy.context.view_layer.update()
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


def attachment_tests(armature, meshes, anchored: dict, bend_degrees: float) -> dict:
    """For each mesh an anchor placed: the one bone it is wholly bound to, where it is,
    and how far a vertex gets from where the bone takes it when the bone and all bones
    above it are turned at once."""
    found = {}
    world = armature.matrix_world
    turn = Matrix.Rotation(math.radians(bend_degrees), 4, "X")
    for obj in meshes:
        bone = armature.pose.bones.get(anchored.get(obj.name, ""))
        if bone is None:
            continue
        rest = world_positions(obj, evaluated=True)
        for turned in (bone, *bone.parent_recursive):
            turned.matrix_basis = turn
        bpy.context.view_layer.update()
        carried = world @ bone.matrix @ bone.bone.matrix_local.inverted() @ world.inverted()
        homogeneous = numpy.concatenate([rest, numpy.ones((len(rest), 1))], axis=1)
        wanted = (homogeneous @ numpy.array(carried).T)[:, :3]
        error = numpy.linalg.norm(world_positions(obj, evaluated=True) - wanted, axis=1).max()
        for turned in (bone, *bone.parent_recursive):
            turned.matrix_basis.identity()
        bpy.context.view_layer.update()
        found[obj.name] = {
            "bone": only_bone(obj, armature),
            "bounds_world": bounds_of(world_positions(obj, evaluated=False).tolist()),
            "rigid_error": storable(float(error))}
    return found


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
        "compound_poses": None,
        "weight_symmetry": None,
        "attachments": {},
        "intersections": [],
    }
    if armature is not None:
        bones = armature_bones(armature)
        result["skeleton_fingerprint"] = structural_fingerprint(bones)
        result["bind_pose_fingerprint"] = bind_pose_fingerprint(bones, world_matrix(armature))
        result["rest_matrices"] = deform_rest_matrices(bones, world_matrix(armature))
        result["skeleton"] = {
            "bones": [bone["name"] for bone in bones], **root_bones(bones),
            "scale": [round(value, 6) for value in armature.scale],
            "scale_findings": scale_findings(armature.scale)}
        bound = [obj for obj in meshes if obj.data.polygons and any(
            m.type == "ARMATURE" and m.object == armature for m in obj.modifiers)]
        if bound:
            stored = {obj.name: StoredWeights(obj, armature) for obj in bound}
            result["pose"] = pose_tests(armature, bound, args.bend_degrees,
                                        args.edge_stretch_limit, args.tear_limits,
                                        stored, args.review_file)
            result["attachments"] = attachment_tests(armature, bound, args.anchored,
                                                     args.bend_degrees)

    known = (json.loads(args.seam_baseline.read_text(encoding="utf-8"))["parts"]
             if args.seam_baseline else {})
    by_name = {obj.name: obj for obj in meshes}
    to_review = []
    for mesh in result["meshes"]:
        if by_name[mesh["name"]].data.polygons:
            compared, review = compare_open_edges(
                by_name[mesh["name"]], known.get(mesh["name"]), args.weld_tolerance)
            if compared is not None:
                mesh["open_edges"] = compared
            if review is not None:
                to_review.append(review)
    if to_review and args.seam_review_file:
        write_review_file(args.seam_review_file, to_review)

    result["intersections"] = crossings(
        [Solid(obj) for obj in meshes if obj.data.polygons], args.intersection_review_file)
    if armature is not None and bound:
        result["compound_poses"] = compound_pose_tests(
            armature, bound, [obj for obj in meshes if obj.data.polygons and obj not in bound],
            args.edge_stretch_limit, args.tear_limits, result["intersections"], stored)
        result["weight_symmetry"] = weight_symmetries(armature, bound)

    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Measured {len(meshes)} meshes.")


if __name__ == "__main__":
    main()
