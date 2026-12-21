"""Blender background-mode character asset inspector."""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import bpy
from mathutils import Vector

SUPPORTED = {".fbx", ".obj", ".glb", ".gltf"}

def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def reset_to_empty_scene():
    """Discard the startup scene so its objects cannot leak into the report.

    Background mode loads the user's startup file, which by default contains a
    cube, a camera, a light and a material. Factory settings are used instead
    of the user's home file so the result does not depend on local preferences.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

def used_material_count(objects) -> int:
    """Count distinct materials assigned to the given objects' material slots."""
    return len({
        slot.material.as_pointer()
        for obj in objects
        for slot in obj.material_slots
        if slot.material is not None
    })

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

def component_count(mesh):
    if not mesh.polygons:
        return 0
    edge_polygons = defaultdict(list)
    for polygon in mesh.polygons:
        for edge_key in polygon.edge_keys:
            edge_polygons[tuple(sorted(edge_key))].append(polygon.index)
    adjacency = defaultdict(set)
    for indices in edge_polygons.values():
        for index in indices:
            adjacency[index].update(other for other in indices if other != index)
    visited = set()
    count = 0
    for polygon in mesh.polygons:
        if polygon.index in visited:
            continue
        count += 1
        queue = deque([polygon.index])
        visited.add(polygon.index)
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
    return count

def _edge_polygon_counts(mesh):
    counts = defaultdict(int)
    for polygon in mesh.polygons:
        for edge_key in polygon.edge_keys:
            counts[tuple(sorted(edge_key))] += 1
    return counts

def material_info(material):
    if material is None:
        return None
    result = {
        "name": material.name,
        "use_nodes": material.use_nodes,
        "diffuse_color": [round(float(v), 5) for v in material.diffuse_color],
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

def inspect_object(obj) -> dict[str, Any]:
    item = {
        "name": obj.name,
        "type": obj.type,
        "parent": obj.parent.name if obj.parent else None,
        "location_local": [round(float(v), 6) for v in obj.location],
        "rotation_euler": [round(float(v), 6) for v in obj.rotation_euler],
        "scale": [round(float(v), 6) for v in obj.scale],
        "dimensions_world": [round(float(v), 6) for v in obj.dimensions],
        "bounds_world": bounds(obj),
        "materials": [material_info(s.material) for s in obj.material_slots],
        "modifiers": [{"name": m.name, "type": m.type} for m in obj.modifiers],
        "constraints": [{"name": c.name, "type": c.type} for c in obj.constraints],
    }
    if obj.type == "MESH":
        mesh = obj.data
        item["mesh"] = {
            "data_name": mesh.name,
            "vertex_count": len(mesh.vertices),
            "edge_count": len(mesh.edges),
            "polygon_count": len(mesh.polygons),
            "connected_component_count": component_count(mesh),
            "uv_layers": [layer.name for layer in mesh.uv_layers],
            "color_attributes": [attr.name for attr in mesh.color_attributes],
            "vertex_groups": [group.name for group in obj.vertex_groups],
            "material_slot_count": len(obj.material_slots),
            "armature_modifiers": [
                m.object.name if m.object else None for m in obj.modifiers if m.type == "ARMATURE"
            ],
            "boundary_edge_count": sum(1 for indices in _edge_polygon_counts(mesh).values() if indices == 1),
            "non_manifold_edge_count": sum(1 for indices in _edge_polygon_counts(mesh).values() if indices > 2),
        }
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
    scene_objects = list(bpy.context.scene.objects)
    meshes = [o for o in scene_objects if o.type == "MESH"]
    armatures = [o for o in scene_objects if o.type == "ARMATURE"]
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
        if not any(m.type == "ARMATURE" and m.object for m in obj.modifiers):
            warnings.append("Mesh '" + obj.name + "' has no armature modifier.")
    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "file_name": source.name if source else (Path(bpy.data.filepath).name or None),
            "path": str(source) if source else (bpy.data.filepath or None),
            "format": source.suffix.lower().lstrip(".") if source else "blend",
            "sha256": sha256_file(source) if source else None,
        },
        "blender": {"version": bpy.app.version_string},
        "scene": {
            "name": bpy.context.scene.name,
            "unit_system": bpy.context.scene.unit_settings.system,
            "scale_length": bpy.context.scene.unit_settings.scale_length,
            "object_count": len(scene_objects),
            "mesh_count": len(meshes),
            "armature_count": len(armatures),
            "material_count": used_material_count(scene_objects),
        },
        "objects": [inspect_object(o) for o in scene_objects],
        "warnings": sorted(set(warnings)),
    }
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Inspection report written: " + str(output))
    print(f"Objects: {len(scene_objects)}, meshes: {len(meshes)}, armatures: {len(armatures)}")

if __name__ == "__main__":
    main()
