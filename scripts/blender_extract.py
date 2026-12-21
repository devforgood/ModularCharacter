"""Blender background-mode baseline part extraction.

Writes one file per part and a JSON description of what was extracted. Normally
started by `python -m modularcharacter extract`, which turns the description into
part records; see docs/EXTRACTION.md.

Modes:
    objects    every mesh object becomes one part
    materials  a mesh object that uses several materials becomes one part per material

The source file is never written to. Splitting works on temporary copies.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import bmesh
import bpy

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    export_glb,
    load_part_file,
    load_source,
    reset_to_empty_scene,
    rounded,
    shape_key_details,
)
from modularcharacter.core.extraction.parts import make_part_id  # noqa: E402
from modularcharacter.core.extraction.split import (  # noqa: E402
    polygons_by_material,
    seam_edge_counts,
)
from modularcharacter.core.formats import PART_EXPORT_FORMATS  # noqa: E402
from modularcharacter.core.inspection.topology import (  # noqa: E402
    island_polygon_counts,
    topology_stats,
    weld_by_position,
)

LARGEST_ISLANDS_LISTED = 10


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True, help="directory for part files")
    parser.add_argument("--result", type=Path, required=True, help="JSON description to write")
    parser.add_argument("--asset-id", required=True)
    parser.add_argument("--mode", choices=["objects", "materials"], default="objects")
    parser.add_argument("--export-format", choices=PART_EXPORT_FORMATS, default="glb")
    parser.add_argument("--weld-tolerance", type=float, default=1e-5)
    parser.add_argument("--tiny-island-polygons", type=int, default=4)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def slot_material(obj, slot_index: int):
    slots = obj.material_slots
    return slots[slot_index].material if slot_index < len(slots) else None


def canonical_slots(obj) -> dict[int, int]:
    """Map each used slot to the first slot holding the same material.

    Two slots with one material are one part, not two.
    """
    first_slot: dict[Any, int] = {}
    mapping = {}
    for slot_index in sorted({polygon.material_index for polygon in obj.data.polygons}):
        material = slot_material(obj, slot_index)
        key = material.as_pointer() if material else None
        mapping[slot_index] = first_slot.setdefault(key, slot_index)
    return mapping


def world_positions(obj) -> list[tuple[float, float, float]]:
    world = obj.matrix_world
    return [tuple(world @ vertex.co) for vertex in obj.data.vertices]


def copy_with_one_material(obj, canonical: dict[int, int], keep_slot: int):
    """Return a temporary copy of `obj` holding only the polygons of one material."""
    copy = obj.copy()
    copy.data = obj.data.copy()
    for collection in obj.users_collection:
        collection.objects.link(copy)
    mesh = bmesh.new()
    mesh.from_mesh(copy.data)
    doomed = [face for face in mesh.faces if canonical[face.material_index] != keep_slot]
    bmesh.ops.delete(mesh, geom=doomed, context="FACES")
    for face in mesh.faces:
        face.material_index = 0
    mesh.to_mesh(copy.data)
    mesh.free()
    material = slot_material(obj, keep_slot)
    copy.data.materials.clear()
    if material is not None:
        copy.data.materials.append(material)
    copy.name = obj.name + "." + (material.name if material else "no_material")
    return copy


def discard(obj) -> None:
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)


def armature_of(obj):
    return next((m.object for m in obj.modifiers if m.type == "ARMATURE" and m.object), None)


def export_part(obj, path: Path, export_format: str) -> None:
    """Write `obj`, with the armature that deforms it, to its own file."""
    view_layer = bpy.context.view_layer
    targets = [obj]
    armature = armature_of(obj)
    if armature is not None and armature.name in view_layer.objects:
        targets.append(armature)
    for other in view_layer.objects:
        other.select_set(False)
    for target in targets:
        target.hide_set(False)
        target.select_set(True)
    view_layer.objects.active = obj
    # Animation belongs to the source asset, not to an individual part.
    if export_format == "glb":
        export_glb(path, use_selection=True)
    elif export_format == "fbx":
        bpy.ops.export_scene.fbx(
            filepath=str(path), use_selection=True, bake_anim=False, add_leaf_bones=False
        )
    else:
        # A .blend takes along whatever the objects refer to, so their animation is
        # let go first. Values stay as they are; this session never saves the source.
        for target in targets:
            for owner in (target, target.data, getattr(target.data, "shape_keys", None)):
                if owner is not None:
                    owner.animation_data_clear()
        # Inside a scene of their own, so that opening the file shows the part.
        scene = bpy.data.scenes.new("Part")
        for target in targets:
            scene.collection.objects.link(target)
        bpy.data.libraries.write(str(path), {scene})
        bpy.data.scenes.remove(scene)


def triangulated(obj, weld_tolerance: float) -> dict[str, int]:
    """What a file format cannot change about a mesh without changing the mesh.

    Formats split vertices at seams and turn polygons into triangles. The number
    of triangles, and the open and non-manifold edges of those triangles after
    welding vertices by position, stay the same through both.
    """
    mesh = obj.data
    mesh.calc_loop_triangles()
    mapping = weld_by_position(world_positions(obj), weld_tolerance)
    welded = topology_stats([tuple(mapping[index] for index in triangle.vertices)
                             for triangle in mesh.loop_triangles])
    return {"triangles": len(mesh.loop_triangles),
            "open boundary edges": welded["boundary_edge_count"],
            "non-manifold edges": welded["non_manifold_edge_count"]}


def read_back_problems(path: Path, expected: dict[str, int], weld_tolerance: float) -> list[str]:
    """How the mesh in a written part file differs from the mesh that was extracted."""
    reset_to_empty_scene()
    meshes = [obj for obj in load_part_file(path) if obj.type == "MESH" and obj.data.polygons]
    if len(meshes) != 1:
        return [f"it holds {len(meshes)} meshes with polygons instead of one"]
    found = triangulated(meshes[0], weld_tolerance)
    return [f"{found[key]} {key} instead of {expected[key]}"
            for key in expected if found[key] != expected[key]]


def describe_geometry(obj, weld_tolerance: float, tiny_threshold: int, cut_edges: int) -> dict:
    mesh = obj.data
    polygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    positions = world_positions(obj)
    mapping = weld_by_position(positions, weld_tolerance)
    welded = [tuple(mapping[index] for index in polygon) for polygon in polygons]
    island_sizes = island_polygon_counts(welded)
    geometry = {
        "vertex_count": len(mesh.vertices),
        "edge_count": len(mesh.edges),
        "polygon_count": len(polygons),
        "triangulated": triangulated(obj, weld_tolerance),
        **topology_stats(polygons),
        "welded": {
            "tolerance": weld_tolerance,
            "vertex_count": len(set(mapping)),
            **topology_stats(welded),
        },
        "islands": {
            "count": len(island_sizes),
            "tiny_count": sum(1 for size in island_sizes if size < tiny_threshold),
            "tiny_threshold": tiny_threshold,
            "largest": island_sizes[:LARGEST_ISLANDS_LISTED],
        },
        "cut_boundary_edge_count": cut_edges,
        "bounds_local": bounds_of([tuple(vertex.co) for vertex in mesh.vertices]),
        "bounds_world": bounds_of(positions),
    }
    return geometry


def bounds_of(points) -> dict[str, list[float]]:
    return {
        "min": [round(min(p[axis] for p in points), 6) for axis in range(3)],
        "max": [round(max(p[axis] for p in points), 6) for axis in range(3)],
    }


def describe_transform(obj) -> dict[str, Any]:
    origin, rotation, scale = obj.matrix_world.decompose()
    return {
        "origin": rounded(origin),
        "rotation_quaternion": rounded(rotation),
        "scale": rounded(scale),
        "matrix_world": [rounded(row) for row in obj.matrix_world],
    }


def describe_rig(obj) -> dict[str, Any]:
    """Which armature deforms the mesh, and how many vertices it actually holds."""
    armature = armature_of(obj)
    weighted = 0
    if armature is not None:
        bone_names = {bone.name for bone in armature.data.bones}
        bone_groups = {group.index for group in obj.vertex_groups if group.name in bone_names}
        weighted = sum(
            1 for vertex in obj.data.vertices
            if any(g.group in bone_groups and g.weight > 0 for g in vertex.groups)
        )
    return {
        "armature": armature.name if armature else None,
        "parent_bone": obj.parent_bone if obj.parent_type == "BONE" and obj.parent_bone else None,
        "vertex_count": len(obj.data.vertices),
        "weighted_vertex_count": weighted,
    }


def plan_parts(obj, mode: str, weld_tolerance: float) -> list[dict[str, Any]]:
    """Decide which parts a mesh object yields: itself, or one copy per material."""
    canonical = canonical_slots(obj)
    used = sorted(set(canonical.values()))
    if mode == "objects" or len(used) <= 1:
        return [{"object": obj, "method": "object", "material": None, "cut": 0, "temporary": False}]
    mesh = obj.data
    polygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    material_indices = [canonical[polygon.material_index] for polygon in mesh.polygons]
    cuts = seam_edge_counts(
        polygons, material_indices, weld_by_position(world_positions(obj), weld_tolerance)
    )
    plans = []
    for slot_index in polygons_by_material(material_indices):
        material = slot_material(obj, slot_index)
        plans.append({
            "object": copy_with_one_material(obj, canonical, slot_index),
            "method": "material",
            "material": material.name if material else None,
            "cut": cuts[slot_index],
            "temporary": True,
        })
    return plans


def main():
    args = arguments()
    source = args.input.expanduser().resolve() if args.input else None
    load_source(source)
    output_dir = args.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if args.export_format == "blend":
        try:  # a .blend part must not depend on where the source's textures lie
            bpy.ops.file.pack_all()
        except RuntimeError as error:
            print(f"Some textures could not be packed into the part files: {error}")

    view_layer = bpy.context.view_layer
    parts, objects, skipped = [], [], []
    for obj in [o for o in bpy.context.scene.objects if o.type == "MESH"]:
        if obj.name not in view_layer.objects:
            skipped.append({"object_name": obj.name, "reason": "not in the active view layer"})
            continue
        if not obj.data.polygons:
            skipped.append({"object_name": obj.name, "reason": "mesh has no polygons"})
            continue
        part_ids = []
        for plan in plan_parts(obj, args.mode, args.weld_tolerance):
            part_object = plan["object"]
            part_id = make_part_id(args.asset_id, plan["method"], obj.name, plan["material"])
            if any(part["part_id"] == part_id for part in parts):
                raise RuntimeError(f"Part ID {part_id} was derived twice; refusing to overwrite.")
            file_name = part_id + "." + args.export_format
            export_part(part_object, output_dir / file_name, args.export_format)
            if not (output_dir / file_name).is_file():
                raise RuntimeError(f"Exporter did not write {file_name} for {obj.name!r}.")
            parts.append({
                "part_id": part_id,
                "extraction": {
                    "method": plan["method"],
                    "object_name": obj.name,
                    "material_name": plan["material"],
                },
                "file": {"name": file_name, "format": args.export_format},
                "geometry": describe_geometry(
                    part_object, args.weld_tolerance, args.tiny_island_polygons, plan["cut"]
                ),
                "transform": describe_transform(obj),
                "uv_layers": [layer.name for layer in part_object.data.uv_layers],
                "vertex_groups": [group.name for group in part_object.vertex_groups],
                "shape_keys": (
                    [key.name for key in part_object.data.shape_keys.key_blocks]
                    if part_object.data.shape_keys else []
                ),
                "shape_key_details": shape_key_details(part_object),
                "materials": [
                    slot.material.name for slot in part_object.material_slots if slot.material
                ],
                "rig": describe_rig(part_object),
            })
            part_ids.append(part_id)
            if plan["temporary"]:
                discard(part_object)
        objects.append({
            "name": obj.name,
            "polygon_count": len(obj.data.polygons),
            "part_ids": part_ids,
        })

    # Every part file is read again: a format that cannot hold the mesh must not pass
    # silently. This discards the scene, so it comes after everything was described.
    changed = []
    for part in parts:
        problems = read_back_problems(output_dir / part["file"]["name"], part["geometry"]["triangulated"],
                                      args.weld_tolerance)
        if problems:
            changed.append(f"{part['file']['name']} ({part['extraction']['object_name']}): "
                           + ", ".join(problems))
    if changed:
        raise RuntimeError(
            "A part file does not hold the mesh that was extracted: " + "; ".join(changed)
            + ". " + ("GLB stores triangles only, and Blender drops triangles that coincide "
                      "when it reads them back. " if args.export_format == "glb" else "")
            + "Set extraction.export_format to blend, which stores the mesh as it is.")

    result = {
        "asset_id": args.asset_id,
        "mode": args.mode,
        "export_format": args.export_format,
        "blender": {"version": bpy.app.version_string},
        "objects": objects,
        "parts": parts,
        "skipped": skipped,
    }
    result_path = args.result.expanduser().resolve()
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Extracted {len(parts)} parts from {len(objects)} mesh objects.")


if __name__ == "__main__":
    main()
