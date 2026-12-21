"""Inspect the currently opened Blender scene and write a JSON report.

Run:
  blender --background input.fbx --python scripts/blender_inspect.py -- --output report.json

This script is intentionally read-only: it does not modify or save the source scene.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector


def _parse_output_path() -> Path:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if "--output" not in args:
        raise SystemExit("Missing required argument: --output <path>")
    index = args.index("--output")
    if index + 1 >= len(args):
        raise SystemExit("Missing value after --output")
    return Path(args[index + 1]).expanduser().resolve()


def _object_bounds(obj: bpy.types.Object) -> dict[str, list[float]] | None:
    if obj.type != "MESH":
        return None
    corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    return {
        "min": [min(v[i] for v in corners) for i in range(3)],
        "max": [max(v[i] for v in corners) for i in range(3)],
    }


def inspect_object(obj: bpy.types.Object) -> dict[str, Any]:
    item: dict[str, Any] = {
        "name": obj.name,
        "type": obj.type,
        "parent": obj.parent.name if obj.parent else None,
        "location": list(obj.location),
        "rotation_euler": list(obj.rotation_euler),
        "scale": list(obj.scale),
        "dimensions": list(obj.dimensions),
        "materials": [
            slot.material.name if slot.material else None for slot in obj.material_slots
        ],
        "bounds_world": _object_bounds(obj),
    }

    if obj.type == "MESH":
        mesh = obj.data
        item["mesh"] = {
            "vertex_count": len(mesh.vertices),
            "edge_count": len(mesh.edges),
            "polygon_count": len(mesh.polygons),
            "uv_layers": [layer.name for layer in mesh.uv_layers],
            "vertex_groups": [group.name for group in obj.vertex_groups],
            "material_slot_count": len(obj.material_slots),
        }
    elif obj.type == "ARMATURE":
        item["armature"] = {
            "bone_count": len(obj.data.bones),
            "bones": [
                {
                    "name": bone.name,
                    "parent": bone.parent.name if bone.parent else None,
                    "use_deform": bone.use_deform,
                }
                for bone in obj.data.bones
            ],
        }

    return item


def main() -> None:
    output_path = _parse_output_path()
    scene = bpy.context.scene
    objects = [inspect_object(obj) for obj in scene.objects]

    mesh_objects = [obj for obj in scene.objects if obj.type == "MESH"]
    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]

    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_blend": bpy.data.filepath or None,
        "blender_version": bpy.app.version_string,
        "scene": {
            "name": scene.name,
            "unit_system": scene.unit_settings.system,
            "scale_length": scene.unit_settings.scale_length,
            "object_count": len(scene.objects),
            "mesh_count": len(mesh_objects),
            "armature_count": len(armatures),
        },
        "objects": objects,
        "warnings": [],
    }

    if not mesh_objects:
        report["warnings"].append("No mesh objects were found in the scene.")
    if not armatures:
        report["warnings"].append("No armature objects were found in the scene.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Inspection report written: {output_path}")


if __name__ == "__main__":
    main()
