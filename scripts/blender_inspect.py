"""Blender background-mode character asset inspector.

Run inside Blender; see docs/ASSET_INSPECTOR.md. The report layout is defined by
schemas/inspection-report.schema.json. Logic that does not need Blender lives in
src/modularcharacter/core/inspection so it can be tested without it.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    load_source,
    rounded,
    world_matrix,
)
from modularcharacter.core.formats import COORDINATE_FRAME  # noqa: E402
from modularcharacter.core.inspection.animation import animated  # noqa: E402
from modularcharacter.core.inspection.conventions import source_conventions  # noqa: E402
from modularcharacter.core.inspection.files import sha256_file  # noqa: E402
from modularcharacter.core.inspection.structure import root_bones, scale_findings  # noqa: E402
from modularcharacter.core.inspection.topology import (  # noqa: E402
    topology_stats,
    welded_topology_stats,
)

REPORT_SCHEMA_VERSION = "1.4"
DEFAULT_WELD_TOLERANCE = 1e-5
# Object types with a surface or curve of their own, which Blender keeps a box around.
SHAPED = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "VOLUME"}


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--weld-tolerance", type=float, default=DEFAULT_WELD_TOLERANCE,
        help="distance in scene units below which vertices count as one for welded topology",
    )
    parser.add_argument(
        "--include-absolute-paths", action="store_true",
        help="record absolute paths of the source and its textures (off by default)",
    )
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def bounds(obj):
    """World-space box around an object that has a shape. An armature's holds its joints
    at rest: where a bone ends is stored in few formats and otherwise the importer's guess."""
    if obj.type == "ARMATURE":
        points = [obj.matrix_world @ bone.head_local for bone in obj.data.bones]
    elif obj.type in SHAPED:
        points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    else:
        points = []
    if not points:
        return None
    return {
        "min": [round(min(p[i] for p in points), 6) for i in range(3)],
        "max": [round(max(p[i] for p in points), 6) for i in range(3)],
    }


def used_materials(objects) -> list:
    """Distinct materials assigned to the given objects, in first-use order."""
    seen = {}
    for obj in objects:
        for slot in obj.material_slots:
            if slot.material is not None:
                seen.setdefault(slot.material.as_pointer(), slot.material)
    return list(seen.values())


def image_texture_nodes(material):
    if not material.node_tree:
        return []
    return [
        node for node in material.node_tree.nodes
        if node.type == "TEX_IMAGE" and node.image is not None
    ]


def texture_usage(node) -> list[str]:
    """Name what an image texture node feeds, e.g. the Principled 'Base Color' input."""
    usage = set()
    for output in node.outputs:
        for link in output.links:
            if link.to_node.type == "BSDF_PRINCIPLED":
                usage.add(link.to_socket.name)
            elif link.to_node.type == "NORMAL_MAP":
                usage.add("Normal")
            else:
                usage.add(link.to_node.type)
    return sorted(usage)


def material_info(material):
    if material is None:
        return None
    result = {
        "name": material.name,
        "use_nodes": material.use_nodes,
        "diffuse_color": [round(float(v), 5) for v in material.diffuse_color],
        "textures": [
            {"image": node.image.name, "used_for": texture_usage(node)}
            for node in image_texture_nodes(material)
        ],
    }
    if material.use_nodes and material.node_tree:
        node = next((n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if node:
            result["principled"] = {
                "base_color": list(node.inputs["Base Color"].default_value),
                "roughness": float(node.inputs["Roughness"].default_value),
                "metallic": float(node.inputs["Metallic"].default_value),
            }
    return result


def image_info(image, include_paths: bool) -> dict[str, Any]:
    size = [int(image.size[0]), int(image.size[1])]  # reading the size loads the image
    has_file = bool(image.filepath)
    return {
        "name": image.name,
        "file_name": bpy.path.basename(image.filepath) if has_file else None,
        "path": bpy.path.abspath(image.filepath) if has_file and include_paths else None,
        "size": size,
        "packed": image.packed_file is not None,
        "source": image.source,
        "colorspace": image.colorspace_settings.name,
    }


def used_images(materials) -> list:
    seen = {}
    for material in materials:
        for node in image_texture_nodes(material):
            seen.setdefault(node.image.as_pointer(), node.image)
    return list(seen.values())


def group_images(tree, seen: set) -> set:
    """Images in the node groups of a tree, however deep. A group can hold itself in no
    Blender file, but can be used many times."""
    found = set()
    for node in tree.nodes if tree else ():
        group = getattr(node, "node_tree", None) if node.type == "GROUP" else None
        if group is None or group in seen:
            continue
        seen.add(group)
        found |= {inner.image for inner in group.nodes
                  if inner.type == "TEX_IMAGE" and inner.image is not None}
        found |= group_images(group, seen)
    return found


def other_images(reported, materials, include_paths: bool) -> list[dict[str, Any]]:
    """The images Blender has that no material of an object holds in its own node tree,
    with the materials that have them all the same: in a node group, or unassigned."""
    holders: dict[Any, set[str]] = {}
    for material in bpy.data.materials:
        images = group_images(material.node_tree, set())
        if material not in materials:
            images |= {node.image for node in image_texture_nodes(material)}
        for image in images:
            holders.setdefault(image, set()).add(material.name)
    return [{**image_info(image, include_paths), "materials": sorted(holders.get(image, ()))}
            for image in bpy.data.images
            if image not in reported and image.type not in {"RENDER_RESULT", "COMPOSITING"}]


def action_curves(action) -> list:
    """The curves of an action. Since Blender 4.4 they lie in layers, and since 5.0 only there."""
    if hasattr(action, "layers"):
        return [curve for layer in action.layers for strip in layer.strips
                for bag in strip.channelbags for curve in bag.fcurves]
    return list(action.fcurves)


def action_info(action) -> dict[str, Any]:
    curves = []
    for curve in action_curves(action):
        values = [key.co[1] for key in curve.keyframe_points]
        curves.append((curve.data_path, min(values, default=0.0), max(values, default=0.0)))
    return {"name": action.name, "frame_range": rounded(action.frame_range, 3),
            "animates": animated(curves)}


def mesh_info(obj, weld_tolerance: float) -> dict[str, Any]:
    mesh = obj.data
    polygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    world = obj.matrix_world
    positions = [tuple(world @ vertex.co) for vertex in mesh.vertices]
    armature = next((m.object for m in obj.modifiers if m.type == "ARMATURE" and m.object), None)
    weighted = None
    if armature is not None:
        bone_names = {bone.name for bone in armature.data.bones}
        bone_groups = {group.index for group in obj.vertex_groups if group.name in bone_names}
        weighted = sum(
            1 for vertex in mesh.vertices
            if any(g.group in bone_groups and g.weight > 0 for g in vertex.groups)
        )
    return {
        "data_name": mesh.name,
        # Vertices with weight on a bone of the armature that deforms the mesh;
        # null when no armature does.
        "weighted_vertex_count": weighted,
        "vertex_count": len(mesh.vertices),
        "edge_count": len(mesh.edges),
        "polygon_count": len(mesh.polygons),
        **topology_stats(polygons),
        "welded": welded_topology_stats(polygons, positions, weld_tolerance),
        "uv_layers": [layer.name for layer in mesh.uv_layers],
        "color_attributes": [attr.name for attr in mesh.color_attributes],
        "vertex_groups": [group.name for group in obj.vertex_groups],
        "shape_keys": [key.name for key in mesh.shape_keys.key_blocks] if mesh.shape_keys else [],
        "material_slot_count": len(obj.material_slots),
        "armature_modifiers": [
            m.object.name if m.object else None for m in obj.modifiers if m.type == "ARMATURE"
        ],
    }


def inspect_object(obj, weld_tolerance: float) -> dict[str, Any]:
    # Decompose the transform instead of reading rotation_euler, which is stale
    # for objects in quaternion or axis-angle mode (glTF imports use quaternions).
    _, rotation, _ = obj.matrix_basis.decompose()
    animation = obj.animation_data
    item = {
        "name": obj.name,
        "type": obj.type,
        "parent": obj.parent.name if obj.parent else None,
        "parent_bone": obj.parent_bone if obj.parent_type == "BONE" and obj.parent_bone else None,
        "location_local": rounded(obj.location),
        "rotation_mode": obj.rotation_mode,
        "rotation_euler": rounded(rotation.to_euler("XYZ")),
        "rotation_quaternion": rounded(rotation),
        "scale": rounded(obj.scale),
        "matrix_world": world_matrix(obj),
        "dimensions_world": rounded(obj.dimensions),
        "bounds_world": bounds(obj),
        "materials": [material_info(s.material) for s in obj.material_slots],
        "modifiers": [{"name": m.name, "type": m.type} for m in obj.modifiers],
        "constraints": [{"name": c.name, "type": c.type} for c in obj.constraints],
        "action": animation.action.name if animation and animation.action else None,
    }
    if obj.type == "MESH":
        item["mesh"] = mesh_info(obj, weld_tolerance)
    elif obj.type == "ARMATURE":
        item["armature"] = {
            "bone_count": len(obj.data.bones),
            "bones": armature_bones(obj),
        }
    return item


def collect_warnings(meshes, armatures, images) -> list[str]:
    warnings = []
    if not meshes:
        warnings.append("No mesh objects were found.")
    if not armatures:
        warnings.append("No armature objects were found; asset may be static or unrigged.")
    for obj in meshes:
        if not obj.data.uv_layers:
            warnings.append("Mesh '" + obj.name + "' has no UV layers.")
        if not obj.material_slots:
            warnings.append("Mesh '" + obj.name + "' has no material slots.")
        # Only worth saying per mesh when the asset is rigged at all.
        if armatures and not any(m.type == "ARMATURE" and m.object for m in obj.modifiers):
            warnings.append("Mesh '" + obj.name + "' has no armature modifier.")
    for image in images:
        if image["size"] == [0, 0]:
            warnings.append("Image '" + image["name"] + "' could not be loaded.")
    said = {"mirrored": "is mirrored: an odd number of its scale's axes is negative",
            "non_uniform": "has a different scale on each axis"}
    for kind, objects in (("Mesh", meshes), ("Armature", armatures)):
        for obj in objects:
            scale = ", ".join(f"{value:g}" for value in obj.scale)
            warnings += [f"{kind} '{obj.name}' {said[finding]} ({scale})."
                         for finding in scale_findings(obj.scale)]
    for obj in armatures:
        roots = root_bones(armature_bones(obj))["root_bones"]
        if len(roots) > 1:
            warnings.append(f"Armature '{obj.name}' has {len(roots)} root bones: "
                            + ", ".join(roots) + ".")
    return sorted(set(warnings))


def blend_unit() -> float | None:
    units = bpy.context.scene.unit_settings
    return None if units.system == "NONE" else units.scale_length


def source_info(source: Path | None, include_paths: bool) -> dict[str, Any]:
    if source is None:
        blend = Path(bpy.data.filepath) if bpy.data.filepath else None
        return {
            "file_name": blend.name if blend else None,
            "path": str(blend) if blend and include_paths else None,
            "format": "blend",
            "conventions": source_conventions(None, blend_unit=blend_unit()),
            "sha256": sha256_file(blend) if blend and blend.is_file() else None,
        }
    return {
        "file_name": source.name,
        "path": str(source) if include_paths else None,
        "format": source.suffix.lower().lstrip("."),
        "conventions": source_conventions(source),
        "sha256": sha256_file(source),
    }


def main():
    args = arguments()
    source = args.input.expanduser().resolve() if args.input else None
    import_note = load_source(source)
    scene = bpy.context.scene
    scene_objects = list(scene.objects)
    meshes = [o for o in scene_objects if o.type == "MESH"]
    armatures = [o for o in scene_objects if o.type == "ARMATURE"]
    materials = used_materials(scene_objects)
    used = used_images(materials)
    images = [image_info(i, args.include_absolute_paths) for i in used]
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": source_info(source, args.include_absolute_paths),
        "blender": {"version": bpy.app.version_string},
        "scene": {
            "name": scene.name,
            "unit_system": scene.unit_settings.system,
            "scale_length": scene.unit_settings.scale_length,
            "coordinate_frame": dict(COORDINATE_FRAME),
            "object_count": len(scene_objects),
            "mesh_count": len(meshes),
            "armature_count": len(armatures),
            "material_count": len(materials),
        },
        "objects": [inspect_object(o, args.weld_tolerance) for o in scene_objects],
        "images": images,
        "other_images": other_images(used, materials, args.include_absolute_paths),
        "actions": [action_info(action) for action in bpy.data.actions],
        # How the file was read comes first: it bears on everything measured from it.
        "warnings": ([import_note] if import_note else [])
        + collect_warnings(meshes, armatures, images),
    }
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Inspection report written: " + str(output))
    print(f"Objects: {len(scene_objects)}, meshes: {len(meshes)}, armatures: {len(armatures)}")


if __name__ == "__main__":
    main()
