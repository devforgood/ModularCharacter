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

import bpy
from mathutils import Matrix, Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.review import (  # noqa: E402
    review_object,
    vertex_factors,
    write_review_file,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    edge_bone_labels,
    load_source,
    triangles_of,
)
from modularcharacter.core.inspection.topology import weld_by_position  # noqa: E402
from modularcharacter.core.rigging.cape import build_cape, find_cape  # noqa: E402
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


def add_cape(armature, meshes, limbs: list[dict]) -> dict:
    """Give the largest cape found chains of bones, in the pose the armature rests in."""
    parents = {bone.name: bone.parent.name if bone.parent else None
               for bone in armature.data.bones}
    heads = {bone.name: tuple(armature.matrix_world @ bone.head_local)
             for bone in armature.data.bones}
    deform = {bone.name for bone in armature.data.bones if bone.use_deform}
    arms = set().union(*(limb_bones(limb["bone"], parents) for limb in limbs
                         if limb["limb"].endswith("arm")))
    segments = limb_segments(deform, parents, heads)
    without_arms = limb_segments(deform - arms, parents, heads)
    size = skeleton_size([heads[name] for name in deform])
    legs = [heads[limb["bone"]] for limb in limbs if limb["limb"].endswith("leg")]
    if not legs:
        return {"parent": None, "mesh": None, "changed_vertices": 0, "bones": []}
    axis_y = sum(head[1] for head in legs) / len(legs)
    best = None
    for obj in meshes:
        positions = [tuple(point) for point in world_points(obj)]
        neighbours = joined_vertices(obj, positions)
        distances = [distance_to_segments(point, segments) for point in positions]
        # Cloth that does not follow an arm is not part of it for hanging beside it.
        beside_arms = [distance if limb_share(weights, arms) > 0.5
                       else distance_to_segments(point, without_arms)
                       for point, distance, weights in zip(
                           positions, distances, bone_weights(obj, parents), strict=True)]
        sheet = find_cape(positions, neighbours, distances, size=size, axis_y=axis_y,
                          beside_arms=beside_arms)
        if sheet and (best is None or len(sheet) > len(best[1])):
            best = (obj, sheet, positions, neighbours)
    if best is None:
        return {"parent": None, "mesh": None, "changed_vertices": 0, "bones": []}
    obj, sheet, positions, neighbours = best
    weights = bone_weights(obj, parents)
    limb_names = set().union(*(limb_bones(limb["bone"], parents) for limb in limbs))
    cape = build_cape(sheet, positions, neighbours, weights, size=size, axis_y=axis_y,
                      limb_bones=limb_names, taken=parents)

    to_armature = armature.matrix_world.inverted()
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    # Every bone points straight up from its joint, with X to the character's side to
    # swing about. A bone laid along the cape would point down, which in a Y-up
    # armature is where Blender computes bone matrices least exactly; the error, 1e-5,
    # made Unreal discard the bind pose of the whole mesh. Only the joints matter there.
    turned = to_armature.to_3x3()
    up = turned @ Vector((0.0, 0.0, 1.0))
    # align_roll does nothing, silently, for a vector that is not of unit length.
    back = (turned @ Vector((0.0, 1.0, 0.0))).normalized()
    for bone in cape["bones"]:
        made = armature.data.edit_bones.new(bone["name"])
        made.head = to_armature @ Vector(bone["head"])
        made.tail = made.head + up * math.dist(bone["head"], bone["tail"])
        made.parent = armature.data.edit_bones[bone["parent"]]
        made.align_roll(back)
    bpy.ops.object.mode_set(mode="OBJECT")
    set_bone_weights(obj, weights, cape["weights"])
    bpy.context.view_layer.update()
    return {"parent": cape["parent"], "mesh": obj.name,
            "changed_vertices": len(cape["weights"]),
            "bones": [{**bone, "head": [round(v, 6) for v in bone["head"]],
                       "tail": [round(v, 6) for v in bone["tail"]]} for bone in cape["bones"]]}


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

    size = skeleton_size([armature.matrix_world @ bone.head_local
                          for bone in armature.data.bones if bone.use_deform])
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
        if args.review_file is not None and tears["torn"]:
            factors = [change_factor(old, new)
                       for old, new in zip(old_lengths, new_lengths, strict=True)]
            edges = [tuple(edge.vertices) for edge in obj.data.edges]
            review.append(review_object(
                f"{obj.name}_converted", obj, new_points,
                vertex_factors(edges, factors, len(new_points)), limit))
        report.append({
            "name": obj.name, "vertex_count": now["vertex_count"],
            "edge_count": len(old_lengths),
            "max_edge_stretch": round(stretch, 6) if stretch != math.inf else 1e9,
            "tears": tears,
            "edge_changes": summarize_edge_changes(
                old_lengths, new_lengths, limit=limit, midpoints=midpoints,
                labels=edge_bone_labels(obj)),
            "surface_area_ratio": ratio(area_after, area_before),
            "volume_ratio": ratio(volume_after, volume_before),
        })

    # Last: it moves nothing, and the comparison above is about what turning did.
    cape = add_cape(armature, meshes, job.get("limbs", [])) if job.get("cape_bones") else None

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
        "meshes": report,
        "max_edge_stretch": round(worst, 6) if worst != math.inf else 1e9,
        "preservation": {key: "preserved" if value else "changed" for key, value in kept.items()},
        "warnings": warnings,
    }
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Converted {len(meshes)} meshes on {armature.name}.")


if __name__ == "__main__":
    main()
