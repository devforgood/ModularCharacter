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
from mathutils import Matrix

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.review import (  # noqa: E402
    crossing_object,
    seam_object,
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
    character_size,
    load_source,
    only_bone,
    world_matrix,
)
from modularcharacter.adapters.blender.posing import (  # noqa: E402
    compound_pose_tests,
    pose_tests,
    storable,
    weight_symmetries,
    world_positions,
)
from modularcharacter.adapters.blender.weight_transfer import (  # noqa: E402
    nearest_places,
    spread,
)
from modularcharacter.adapters.blender.weight_storage import StoredWeights  # noqa: E402
from modularcharacter.core.inspection.structure import root_bones, scale_findings  # noqa: E402
from modularcharacter.core.inspection.topology import welded_topology_stats  # noqa: E402
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    bind_pose_fingerprint,
    deform_rest_matrices,
    structural_fingerprint,
)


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
    parser.add_argument("--fit", type=json.loads, default={},
                        help="JSON object: the meshes that are `bodies` and `garments`, and "
                             "the distances to count vertices beyond (`marks`)")
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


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


def fit_of(solids: dict, asked: dict, height: float) -> dict:
    """How far the vertices of every garment lie from the body at rest, in shares of the
    height, and how many lie inside it. Nothing here is judged: a garment that stands off
    may be a coat, and a body that is missing under its clothes is far from all of them."""
    bodies = [name for name in asked.get("bodies", []) if name in solids]
    garments = [name for name in asked.get("garments", []) if name in solids]
    reason = ("No garment is in the assembly." if not garments else
              "No body is in the assembly." if not bodies else
              "There are several bodies." if len(bodies) > 1 else
              "The skeleton has no size." if not height > 0 else None)
    if reason:
        return {"status": "not_measured", "reason": reason, "body": None, "height": None,
                "garments": []}
    found = []
    for name in garments:
        match = nearest_places(solids[name].points, solids[bodies[0]])
        distances = match.distances / height
        found.append({"part_id": name, "smallest": round(float(distances.min()), 6),
                      **spread(distances, match.inside, asked["marks"])})
    return {"status": "measured", "reason": None, "body": bodies[0],
            "height": round(height, 6), "garments": found}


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
        "fit": None,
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

    solids = [Solid(obj) for obj in meshes if obj.data.polygons]
    result["intersections"] = crossings(solids, args.intersection_review_file)
    if armature is not None:
        result["fit"] = fit_of({solid.obj.name: solid for solid in solids}, args.fit,
                               character_size(armature, meshes))
    if armature is not None and bound:
        result["compound_poses"] = compound_pose_tests(
            armature, bound, [obj for obj in meshes if obj.data.polygons and obj not in bound],
            args.edge_stretch_limit, args.tear_limits, result["intersections"], stored)
        result["weight_symmetry"] = weight_symmetries(armature, bound)

    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Measured {len(meshes)} meshes.")


if __name__ == "__main__":
    main()
