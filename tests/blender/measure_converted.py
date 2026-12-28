"""What a part file holds, vertex by vertex: read by plain Blender calls and written as
JSON, so that a test does not trust the code it tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

part, result = (Path(value) for value in sys.argv[sys.argv.index("--") + 1:])
if part.suffix == ".blend":
    bpy.ops.wm.open_mainfile(filepath=str(part))
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(part))
[mesh] = [obj for obj in bpy.data.objects if obj.type == "MESH"
          and any(modifier.type == "ARMATURE" for modifier in obj.modifiers)]
[rig] = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
names = {group.index: group.name for group in mesh.vertex_groups}
world = mesh.matrix_world
result.write_text(json.dumps({
    "name": mesh.name, "scale": list(mesh.scale),
    "armature": next(m.object.name for m in mesh.modifiers if m.type == "ARMATURE"),
    "heads": {bone.name: list(rig.matrix_world @ bone.head_local) for bone in rig.data.bones},
    "positions": [list(world @ vertex.co) for vertex in mesh.data.vertices],
    "weights": [{names[g.group]: g.weight for g in vertex.groups if g.weight > 0}
                for vertex in mesh.data.vertices],
    "polygons": [list(polygon.vertices) for polygon in mesh.data.polygons],
    "normals": [list((world.to_3x3().inverted().transposed() @ normal.vector).normalized())
                for normal in mesh.data.corner_normals],
    "uvs": {layer.name: [list(item.uv) for item in layer.data] for layer in mesh.data.uv_layers},
    "colours": {layer.name: [list(item.color) for item in layer.data]
                for layer in mesh.data.color_attributes},
    "keys": {key.name: [list(world @ point.co) for point in key.data]
             for key in (mesh.data.shape_keys.key_blocks if mesh.data.shape_keys else [])},
    "materials": [slot.material.name for slot in mesh.material_slots],
}), encoding="utf-8")
