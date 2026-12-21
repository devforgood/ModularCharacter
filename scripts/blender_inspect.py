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

from modularcharacter.core.inspection.files import sha256_file  # noqa: E402
from modularcharacter.core.inspection.topology import (  # noqa: E402
    topology_stats,
    welded_topology_stats,
)

REPORT_SCHEMA_VERSION = "1.1"
SUPPORTED = {".fbx", ".obj", ".glb", ".gltf"}
DEFAULT_WELD_TOLERANCE = 1e-5

# Importers convert every source file into Blender's own convention, so this is
# the frame all reported coordinates are in, not a property of the source file.
COORDINATE_FRAME = {"up_axis": "Z", "forward_axis": "-Y", "handedness": "right"}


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


def rounded(values, digits: int = 6) -> list[float]:
    return [round(float(value), digits) for value in values]


def reset_to_empty_scene():
    """Discard the startup scene so its objects cannot leak into the report.

    Background mode loads the user's startup file, which by default contains a
    cube, a camera, a light and a material. Factory settings are used instead
    of the user's home file so the result does not depend on local preferences.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_asset(path: Path):
    ext = path.suffix.lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path), use_anim=True)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    elif ext in {".glb", ".gltf"}:
        options = {}
        # Newer importers add an "Icosphere" helper mesh to draw bones with. It is
        # not part of the asset, so turn it off where the option exists.
        if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties:
            options["disable_bone_shape"] = True
        bpy.ops.import_scene.gltf(filepath=str(path), **options)
    else:
        raise ValueError("Unsupported input: " + ext)


def bounds(obj):
    if obj.type != "MESH":
        return None
    points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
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


def mesh_info(obj, weld_tolerance: float) -> dict[str, Any]:
    mesh = obj.data
    polygons = [tuple(polygon.vertices) for polygon in mesh.polygons]
    world = obj.matrix_world
    positions = [tuple(world @ vertex.co) for vertex in mesh.vertices]
    return {
        "data_name": mesh.name,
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
        "location_local": rounded(obj.location),
        "rotation_mode": obj.rotation_mode,
        "rotation_euler": rounded(rotation.to_euler("XYZ")),
        "rotation_quaternion": rounded(rotation),
        "scale": rounded(obj.scale),
        "matrix_world": [rounded(row) for row in obj.matrix_world],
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
            "bones": [
                {"name": b.name, "parent": b.parent.name if b.parent else None,
                 "use_deform": b.use_deform}
                for b in obj.data.bones
            ],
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
    return sorted(set(warnings))


def source_info(source: Path | None, include_paths: bool) -> dict[str, Any]:
    if source is None:
        blend = Path(bpy.data.filepath) if bpy.data.filepath else None
        return {
            "file_name": blend.name if blend else None,
            "path": str(blend) if blend and include_paths else None,
            "format": "blend",
            "sha256": sha256_file(blend) if blend and blend.is_file() else None,
        }
    return {
        "file_name": source.name,
        "path": str(source) if include_paths else None,
        "format": source.suffix.lower().lstrip("."),
        "sha256": sha256_file(source),
    }


def main():
    args = arguments()
    source = args.input.expanduser().resolve() if args.input else None
    if source:
        if not source.is_file():
            raise SystemExit("Input file not found: " + str(source))
        if source.suffix.lower() not in SUPPORTED:
            raise SystemExit("Unsupported input format: " + source.suffix)
        reset_to_empty_scene()
        import_asset(source)
    scene = bpy.context.scene
    scene_objects = list(scene.objects)
    meshes = [o for o in scene_objects if o.type == "MESH"]
    armatures = [o for o in scene_objects if o.type == "ARMATURE"]
    materials = used_materials(scene_objects)
    images = [image_info(i, args.include_absolute_paths) for i in used_images(materials)]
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
        "actions": [
            {"name": action.name, "frame_range": rounded(action.frame_range, 3)}
            for action in bpy.data.actions
        ],
        "warnings": collect_warnings(meshes, armatures, images),
    }
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Inspection report written: " + str(output))
    print(f"Objects: {len(scene_objects)}, meshes: {len(meshes)}, armatures: {len(armatures)}")


if __name__ == "__main__":
    main()
