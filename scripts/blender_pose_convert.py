"""Blender background-mode pose conversion of a rigged asset.

Normally started by `python -m modularcharacter pose` or `extract`; see
docs/POSE_CONVERSION.md.

Turns the upper-arm bones about the front-back axis through each shoulder, bakes
the deformed shape into the meshes and their shape keys, makes the new pose the
rest pose, and saves the result as a new .blend file. The source file is not
written to.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy
from mathutils import Matrix, Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.crossing import (  # noqa: E402
    Solid,
    self_crossing_pairs,
)
from modularcharacter.adapters.blender.review import (  # noqa: E402
    review_object,
    vertex_factors,
    write_review_file,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    character_size,
    edge_bone_labels,
    load_source,
    triangles_of,
)
from modularcharacter.core.body_fit import places_of  # noqa: E402
from modularcharacter.core.inspection.topology import weld_by_position  # noqa: E402
from modularcharacter.core.rigging.cape import (  # noqa: E402
    MAX_INFLUENCES,
    build_cape,
    chain_row,
    find_cape,
    strongest,
)
from modularcharacter.core.rigging.cut import FREE_SHARE, cloth_faces  # noqa: E402
from modularcharacter.core.rigging.fingerprint import SAME_POSITION_SHARE  # noqa: E402
from modularcharacter.core.rigging.skirt import build_skirt, find_skirt, free_legs  # noqa: E402
from modularcharacter.core.rigging.stray import (  # noqa: E402
    distance_to_segments,
    find_stray_patches,
    limb_bones,
    limb_segments,
    limb_share,
    notable,
    without_limbs,
)
from modularcharacter.core.validation.deformation import (  # noqa: E402
    area_and_volume,
    change_factor,
    find_tears,
    ratio,
    skeleton_size,
    summarize_edge_changes,
)
from modularcharacter.core.validation.self_crossings import (  # noqa: E402
    compare_self_crossings,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--review-file", type=Path,
                        help="where to write the meshes that are over the limit")
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def describe(obj) -> dict:
    mesh = obj.data
    return {
        "vertex_count": len(mesh.vertices),
        "polygon_count": len(mesh.polygons),
        "loop_count": len(mesh.loops),
        "uv_layers": [layer.name for layer in mesh.uv_layers],
        "materials": [slot.material.name if slot.material else None
                      for slot in obj.material_slots],
        "material_indices": [polygon.material_index for polygon in mesh.polygons],
        "vertex_groups": [group.name for group in obj.vertex_groups],
        "weights": [sorted((g.group, round(g.weight, 6)) for g in vertex.groups)
                    for vertex in mesh.vertices],
        "shape_keys": [key.name for key in mesh.shape_keys.key_blocks] if mesh.shape_keys else [],
    }


def world_points(obj) -> list:
    world = obj.matrix_world
    return [world @ vertex.co for vertex in obj.data.vertices]


def edge_lengths(obj, points=None) -> list[float]:
    points = world_points(obj) if points is None else points
    return [(points[edge.vertices[0]] - points[edge.vertices[1]]).length
            for edge in obj.data.edges]


def evaluated_coordinates(obj) -> list:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph).data
    if len(evaluated.vertices) != len(obj.data.vertices):
        raise RuntimeError(f"{obj.name}: evaluating the mesh changed its vertex count.")
    return [vertex.co.copy() for vertex in evaluated.vertices]


def posed_shapes(obj) -> dict:
    """Vertex positions of the mesh as the posed armature deforms it: the base
    shape under None, and each shape key fully on under its name."""
    keys = obj.data.shape_keys
    if keys is None:
        return {None: evaluated_coordinates(obj)}
    blocks = list(keys.key_blocks)
    saved = [(block.value, block.mute) for block in blocks]
    obj.show_only_shape_key = False
    shapes = {}
    for index, block in enumerate(blocks):
        for other in blocks:
            other.mute = False
            other.value = 0.0
        if index > 0:
            block.value = 1.0
        shapes[block.name] = evaluated_coordinates(obj)
    for block, (value, mute) in zip(blocks, saved, strict=True):
        block.value, block.mute = value, mute
    shapes[None] = shapes[blocks[0].name]
    return shapes


def joined_vertices(obj, positions) -> list[set[int]]:
    """For each vertex, those it shares an edge or its position with."""
    neighbours = [set() for _ in positions]
    for edge in obj.data.edges:
        first, second = edge.vertices
        neighbours[first].add(second)
        neighbours[second].add(first)
    at_place: dict[int, int] = {}  # vertices split at seams are one place
    for index, place in enumerate(weld_by_position(positions, 1e-5)):
        other = at_place.setdefault(place, index)
        if other != index:
            neighbours[index].add(other)
            neighbours[other].add(index)
    return neighbours


def bone_weights(obj, bones) -> list[dict[str, float]]:
    groups = {group.index: group.name for group in obj.vertex_groups if group.name in bones}
    return [{groups[g.group]: g.weight for g in vertex.groups
             if g.group in groups and g.weight > 0} for vertex in obj.data.vertices]


def set_bone_weights(obj, old: list[dict], new: dict[int, dict]) -> None:
    for index, weights in new.items():
        for name in old[index].keys() - weights.keys():
            obj.vertex_groups[name].remove([index])
        for name, value in weights.items():
            group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
            group.add([index], value, "REPLACE")


class Rig:
    """What finding a cape or a skirt needs to know about the armature."""

    def __init__(self, armature, limbs: list[dict]) -> None:
        self.armature = armature
        self.parents = {bone.name: bone.parent.name if bone.parent else None
                        for bone in armature.data.bones}
        self.heads = {bone.name: tuple(armature.matrix_world @ bone.head_local)
                      for bone in armature.data.bones}
        # Chains made here before are cloth, not body.
        self.body = {bone.name for bone in armature.data.bones
                     if bone.use_deform and not chain_row(bone.name)}
        self.size = skeleton_size([self.heads[name] for name in self.body])
        self.hips = [limb["bone"] for limb in limbs if limb["limb"].endswith("leg")]
        self.legs, self.arms = (
            set().union(*(limb_bones(limb["bone"], self.parents) for limb in limbs
                          if limb["limb"].endswith(kind))) for kind in ("leg", "arm"))
        self.segments = self.lines(self.body)

    def lines(self, bones) -> list:
        return limb_segments(bones, self.parents, self.heads)

    def hip(self, axis: int) -> float:
        return sum(self.heads[name][axis] for name in self.hips) / len(self.hips)


def cut_free(obj, cloth: dict[int, dict[str, float]], chains: set[str]) -> int:
    """Cut the mesh where cloth that has its own bones runs on into something else.

    `cloth` has the weights its vertices were just given. Returns the number of
    edges cut. Positions, faces, UVs, materials and corner normals stay as they are.
    """
    mesh = obj.data
    share = {index: limb_share(weights, chains) for index, weights in cloth.items()}
    ours, contested = cloth_faces([tuple(polygon.vertices) for polygon in mesh.polygons],
                                  cloth.keys(), share)
    if not contested:
        return 0
    normals = [tuple(corner.vector) for corner in mesh.corner_normals]
    work = bmesh.new()
    work.from_mesh(mesh)
    work.verts.ensure_lookup_table()
    work.faces.ensure_lookup_table()
    origin = work.verts.layers.int.new("cut_origin")
    for vertex in work.verts:
        vertex[origin] = vertex.index
    seam = [edge for edge in work.edges
            if len({face.index in ours for face in edge.link_faces}) == 2
            and max(share.get(vertex.index, 0.0) for vertex in edge.verts) > FREE_SHARE]
    bmesh.ops.split_edges(work, edges=seam)
    work.faces.ensure_lookup_table()
    # What still hangs together by a single point.
    for vertex in {vertex for number in contested for vertex in work.faces[number].verts}:
        around = list(vertex.link_faces)
        theirs = [face for face in around if face.index not in ours]
        if 0 < len(theirs) < len(around):
            for face in theirs:
                bmesh.utils.face_vert_separate(face, vertex)
    work.verts.index_update()
    work.faces.ensure_lookup_table()
    # A vertex only one side uses now takes the weights of that side, from the
    # corners of its faces that belonged there before.
    wrong: dict[int, tuple[int, list[int]]] = {}
    for number in contested:
        face = work.faces[number]
        mine = number in ours
        good = [vertex[origin] for vertex in face.verts if (vertex[origin] in cloth) == mine]
        for vertex in face.verts:
            if (vertex[origin] in cloth) != mine \
                    and all((other.index in ours) == mine for other in vertex.link_faces):
                wrong.setdefault(vertex.index, (vertex[origin], []))[1].extend(good)
    work.verts.layers.int.remove(origin)
    before = bone_weights(obj, {group.name for group in obj.vertex_groups})
    work.to_mesh(mesh)
    work.free()
    mesh.normals_split_custom_set(normals)
    old = bone_weights(obj, {group.name for group in obj.vertex_groups})
    new = {}
    for index, (source, corners) in wrong.items():
        total = sum(before[source].values())
        mixed: dict[str, float] = {}
        for corner in corners:
            for name, value in before[corner].items():
                mixed[name] = mixed.get(name, 0.0) + value / sum(before[corner].values())
        new[index] = strongest(mixed, total, MAX_INFLUENCES)
    set_bone_weights(obj, old, new)
    return len(seam)


def lay_chains(armature, obj, weights: list[dict], built: dict) -> dict:
    """Add the bones of a cape or skirt to the armature and set the mesh's weights."""
    to_armature = armature.matrix_world.inverted()
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    # Every bone points straight up from its joint, with X to the character's side to
    # swing about. A bone laid along the cloth would point down, which in a Y-up
    # armature is where Blender computes bone matrices least exactly; the error, 1e-5,
    # made Unreal discard the bind pose of the whole mesh. Only the joints matter there.
    turned = to_armature.to_3x3()
    up = turned @ Vector((0.0, 0.0, 1.0))
    # align_roll does nothing, silently, for a vector that is not of unit length.
    back = (turned @ Vector((0.0, 1.0, 0.0))).normalized()
    for bone in built["bones"]:
        made = armature.data.edit_bones.new(bone["name"])
        made.head = to_armature @ Vector(bone["head"])
        made.tail = made.head + up * math.dist(bone["head"], bone["tail"])
        made.parent = armature.data.edit_bones[bone["parent"]]
        made.align_roll(back)
    bpy.ops.object.mode_set(mode="OBJECT")
    set_bone_weights(obj, weights, built["weights"])
    cut = cut_free(obj, built["weights"], {bone["name"] for bone in built["bones"]})
    bpy.context.view_layer.update()
    return {"parent": built["parent"], "mesh": obj.name,
            "changed_vertices": len(built["weights"]), "cut_edges": cut,
            "bones": [{**bone, "head": [round(v, 6) for v in bone["head"]],
                       "tail": [round(v, 6) for v in bone["tail"]]} for bone in built["bones"]]}


NOTHING_FOUND = {"parent": None, "mesh": None, "changed_vertices": 0, "cut_edges": 0,
                 "bones": []}


def add_cape(armature, meshes, limbs: list[dict]) -> dict:
    """Give the largest cape found chains of bones, in the pose the armature rests in."""
    rig = Rig(armature, limbs)
    if not rig.hips:
        return dict(NOTHING_FOUND)
    without_arms = rig.lines(rig.body - rig.arms)
    best = None
    for obj in meshes:
        positions = [tuple(point) for point in world_points(obj)]
        neighbours = joined_vertices(obj, positions)
        weights = bone_weights(obj, rig.parents)
        distances = [distance_to_segments(point, rig.segments) for point in positions]
        # Cloth that does not follow an arm is not part of it for hanging beside it.
        beside_arms = [distance if limb_share(vertex, rig.arms) > 0.5
                       else distance_to_segments(point, without_arms)
                       for point, distance, vertex in zip(
                           positions, distances, weights, strict=True)]
        sheet = find_cape(positions, neighbours, distances, size=rig.size, axis_y=rig.hip(1),
                          beside_arms=beside_arms)
        if sheet and (best is None or len(sheet) > len(best[1])):
            best = (obj, sheet, positions, neighbours, weights)
    if best is None:
        return dict(NOTHING_FOUND)
    obj, sheet, positions, neighbours, weights = best
    return lay_chains(armature, obj, weights, build_cape(
        sheet, positions, neighbours, weights, size=rig.size, axis_y=rig.hip(1),
        limb_bones=rig.arms | rig.legs, taken=rig.parents))


def add_skirt(armature, meshes, limbs: list[dict]) -> dict:
    """The same for the largest skirt around both legs that is skinned to them."""
    rig = Rig(armature, limbs)
    holders = {rig.parents[name] for name in rig.hips}
    if len(rig.hips) != 2 or len(holders) != 1 or None in holders:
        return dict(NOTHING_FOUND)
    chains = {name for name in rig.parents if chain_row(name)}
    best = None
    for obj in meshes:
        positions = [tuple(point) for point in world_points(obj)]
        neighbours = joined_vertices(obj, positions)
        weights = bone_weights(obj, rig.parents)
        distances = [distance_to_segments(point, rig.segments) for point in positions]
        others = [index for index, vertex in enumerate(weights)
                  if limb_share(vertex, rig.arms) > 0.5 or limb_share(vertex, chains) > 0.01]
        skirt = find_skirt(
            positions, neighbours, distances,
            [limb_share(vertex, rig.legs) for vertex in weights],
            size=rig.size, axis_y=rig.hip(1), hip_z=rig.hip(2), exclude=others)
        if skirt and (best is None or len(skirt) > len(best[1])):
            best = (obj, skirt, positions, neighbours, distances, weights, others)
    if best is None:
        return dict(NOTHING_FOUND)
    obj, skirt, positions, neighbours, distances, weights, others = best
    freed = free_legs(skirt, positions, neighbours, distances, weights, size=rig.size,
                      hip_z=rig.hip(2), legs=rig.legs, exclude=others)
    set_bone_weights(obj, weights, freed)
    weights = [freed.get(index, vertex) for index, vertex in enumerate(weights)]
    return {**lay_chains(armature, obj, weights, build_skirt(
        skirt, positions, weights, size=rig.size, axis_y=rig.hip(1), hip_z=rig.hip(2),
        parent=holders.pop(), limb_bones=rig.arms | rig.legs, taken=rig.parents)),
        "freed_leg_vertices": len(freed)}


def stray_weights(armature, meshes, limbs: list[dict], repair: bool) -> dict:
    """Find limb weights on parts of the meshes far from the limb, and take them off."""
    parents = {bone.name: bone.parent.name if bone.parent else None
               for bone in armature.data.bones}
    heads = {bone.name: tuple(armature.matrix_world @ bone.head_local)
             for bone in armature.data.bones}
    chains = []
    for limb in limbs:
        bones = limb_bones(limb["bone"], parents)
        chains.append((limb, bones, limb_segments(bones, parents, heads)))
    found, changed = [], 0
    for obj in meshes:
        positions = [tuple(point) for point in world_points(obj)]
        weights = bone_weights(obj, parents)
        neighbours = joined_vertices(obj, positions)
        remove: dict[int, set[str]] = {}
        by_limb = [(limb, bones, find_stray_patches(positions, neighbours, weights, bones,
                                                    segments, limb["reach"]))
                   for limb, bones, segments in chains]
        if not notable([patch for _, _, patches in by_limb for patch in patches]):
            continue
        for limb, bones, patches in by_limb:
            for patch in patches:
                points = [positions[index] for index in patch["vertices"]]
                found.append({
                    "mesh": obj.name, "limb": limb["limb"], "vertex_count": len(points),
                    "distance": round(patch["distance"], 6),
                    "max_share": round(patch["max_share"], 6),
                    "min": [round(min(p[axis] for p in points), 6) for axis in range(3)],
                    "max": [round(max(p[axis] for p in points), 6) for axis in range(3)],
                })
                for index in patch["vertices"]:
                    remove.setdefault(index, set()).update(bones)
        if repair and remove:
            repaired = without_limbs(remove, neighbours, weights)
            set_bone_weights(obj, weights, repaired)
            changed += len(repaired)
    return {"repaired": repair, "changed_vertices": changed, "patches": found}


def self_crossings(obj, points_before: list, points_after: list, size: float
                   ) -> tuple[dict, list[int]]:
    """Where the mesh crosses itself now and did before, and the vertices of the
    triangles that do only now."""
    solid = Solid(obj, numpy.array(points_after, dtype=numpy.float64).reshape(-1, 3))
    before = [tuple(point) for point in points_before]
    places = places_of(before)
    found, faces = compare_self_crossings(
        self_crossing_pairs(before, solid.triangles, places),
        self_crossing_pairs(points_after, solid.triangles, places),
        triangles=solid.triangles, points_before=before,
        points_after=[tuple(point) for point in points_after],
        areas=solid.areas(), bones=solid.bones(), tolerance=SAME_POSITION_SHARE * size)
    return found, sorted({index for face in faces for index in solid.triangles[face]})


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    load_source(args.input.expanduser().resolve() if args.input else None)

    scene = bpy.context.scene
    armature = scene.objects.get(job["armature"])
    if armature is None or armature.type != "ARMATURE":
        raise RuntimeError(f"Armature {job['armature']!r} not found.")
    meshes = [obj for obj in scene.objects if obj.type == "MESH"
              and any(m.type == "ARMATURE" and m.object == armature for m in obj.modifiers)]
    for obj in meshes:
        others = [m.type for m in obj.modifiers if m.type != "ARMATURE"]
        if others:
            raise RuntimeError(
                f"{obj.name}: cannot bake a pose through modifiers of type {sorted(set(others))}."
            )
        if obj.data.users > 1:
            raise RuntimeError(f"{obj.name}: mesh data is shared with another object.")

    warnings = []
    # Animation was authored for the old rest pose and would be wrong on the new one.
    # That includes actions on shape keys and actions nothing uses right now.
    removed = sorted(action.name for action in bpy.data.actions)
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    if removed:
        warnings.append("Animation was removed: " + ", ".join(removed) + ".")
    for bone in armature.pose.bones:
        bone.matrix_basis.identity()
    bpy.context.view_layer.update()

    stray = stray_weights(armature, meshes, job.get("limbs", []),
                          job.get("repair_stray_weights", False))
    before = {obj.name: (describe(obj), edge_lengths(obj)) for obj in meshes}
    points_before = {obj.name: world_points(obj) for obj in meshes}
    if any(obj.data.has_custom_normals for obj in meshes):
        warnings.append("Custom normals were kept as stored and may not suit the new shape.")

    size = character_size(armature, meshes)
    pivots = [armature.matrix_world @ armature.data.bones[rotation["bone"]].head_local
              for rotation in job["rotations"] if abs(rotation["degrees"]) > 1e-6]
    to_armature = armature.matrix_world.inverted()
    for rotation in job["rotations"]:
        bone = armature.pose.bones[rotation["bone"]]
        pivot = armature.matrix_world @ bone.head
        # Turn about the world's front-back axis (Y) through the shoulder.
        turn = (Matrix.Translation(pivot)
                @ Matrix.Rotation(math.radians(rotation["degrees"]), 4, "Y")
                @ Matrix.Translation(-pivot))
        bone.matrix = to_armature @ turn @ armature.matrix_world @ bone.matrix
        bpy.context.view_layer.update()

    shapes = {obj.name: posed_shapes(obj) for obj in meshes}
    for obj in meshes:
        posed = shapes[obj.name]
        if obj.data.shape_keys:
            for block in obj.data.shape_keys.key_blocks:
                for point, position in zip(block.data, posed[block.name], strict=True):
                    point.co = position
        for vertex, position in zip(obj.data.vertices, posed[None], strict=True):
            vertex.co = position
        obj.data.update()

    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()

    report = []
    review = []
    limit = job.get("edge_stretch_limit", 1.5)
    kept = {key: True for key in ("uvs", "materials", "shape_keys", "weights", "topology")}
    worst = 1.0
    for obj in meshes:
        was, old_lengths = before[obj.name]
        now = describe(obj)
        kept["topology"] &= all(was[key] == now[key] for key in
                                ("vertex_count", "polygon_count", "loop_count"))
        kept["uvs"] &= was["uv_layers"] == now["uv_layers"]
        kept["materials"] &= (was["materials"] == now["materials"]
                              and was["material_indices"] == now["material_indices"])
        kept["shape_keys"] &= was["shape_keys"] == now["shape_keys"]
        kept["weights"] &= (was["vertex_groups"] == now["vertex_groups"]
                            and was["weights"] == now["weights"])
        stretch = 1.0
        new_lengths = edge_lengths(obj)
        if not all(map(math.isfinite, (*old_lengths, *new_lengths))):
            raise RuntimeError(f"{obj.name}: a vertex position is not a finite number.")
        for old, new in zip(old_lengths, new_lengths, strict=True):
            if old > 1e-9 and new > 1e-9:
                stretch = max(stretch, new / old, old / new)
            elif old > 1e-9 or new > 1e-9:
                stretch = math.inf
        worst = max(worst, stretch)
        # The worst edge decides; the distribution says how much of the mesh it speaks for.
        old_points = points_before[obj.name]
        new_points = world_points(obj)
        triangles = triangles_of(obj)
        area_before, volume_before = area_and_volume(old_points, triangles)
        area_after, volume_after = area_and_volume(new_points, triangles)
        midpoints = [(old_points[edge.vertices[0]] + old_points[edge.vertices[1]]) / 2
                     for edge in obj.data.edges]
        tears = find_tears(
            old_lengths, new_lengths,
            [min(((point - pivot).length for pivot in pivots), default=0.0)
             for point in midpoints],
            size=size, edge_count=len(old_lengths), stretch_limit=limit,
            limits=job.get("tear_limits"))
        crossings, crossing_vertices = self_crossings(obj, old_points, new_points, size)
        if args.review_file is not None and (tears["torn"] or crossing_vertices):
            factors = [change_factor(old, new)
                       for old, new in zip(old_lengths, new_lengths, strict=True)]
            edges = [tuple(edge.vertices) for edge in obj.data.edges]
            review.append(review_object(
                f"{obj.name}_converted", obj, new_points,
                vertex_factors(edges, factors, len(new_points)), limit, crossing_vertices))
        report.append({
            "name": obj.name, "vertex_count": now["vertex_count"],
            "edge_count": len(old_lengths),
            "max_edge_stretch": round(stretch, 6) if stretch != math.inf else 1e9,
            "tears": tears,
            "self_crossings": crossings,
            "edge_changes": summarize_edge_changes(
                old_lengths, new_lengths, limit=limit, midpoints=midpoints,
                labels=edge_bone_labels(obj), reference_size=size if size > 0 else None),
            "surface_area_ratio": ratio(area_after, area_before),
            "volume_ratio": ratio(volume_after, volume_before),
        })

    # Last: it moves nothing, and the comparison above is about what turning did.
    limbs = job.get("limbs", [])
    cape = add_cape(armature, meshes, limbs) if job.get("cape_bones") else None
    skirt = add_skirt(armature, meshes, limbs) if job.get("skirt_bones") else None

    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:  # make the copy independent of where the source's textures lie
        bpy.ops.file.pack_all()
    except RuntimeError as error:
        warnings.append(f"Some textures could not be packed into the converted file: {error}")
    bpy.ops.wm.save_as_mainfile(filepath=str(output), check_existing=False, copy=True)
    if not output.is_file():
        raise RuntimeError(f"Blender did not write {output.name}.")

    review_name = None
    if review:
        write_review_file(args.review_file, review)
        review_name = args.review_file.name

    result = {
        "blender": {"version": bpy.app.version_string},
        "review_file": review_name,
        "armature": armature.name,
        "rotations": job["rotations"],
        "stray_weights": stray,
        "cape": cape,
        "skirt": skirt,
        "meshes": report,
        "max_edge_stretch": round(worst, 6) if worst != math.inf else 1e9,
        "preservation": {key: "preserved" if value else "changed" for key, value in kept.items()},
        "warnings": warnings,
    }
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Converted {len(meshes)} meshes on {armature.name}.")


if __name__ == "__main__":
    main()
