"""Measure how the meshes of a file hang on a bone. Uses nothing of the tool.

    blender --background --factory-startup --python measure_attachment.py -- <file> <bone> <out.json>

For every mesh: its world-space vertices at rest, the smallest and largest weight per
vertex group, its shape keys, and its vertices after the bone and its parent were
turned, beside where a rigid body fixed to the bone would be.
"""
import json
import math
import sys

import bpy
from mathutils import Matrix

source, bone_name, out = sys.argv[sys.argv.index("--") + 1:]
if source.endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=source)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if source.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=source)
    else:
        bpy.ops.import_scene.gltf(filepath=source, disable_bone_shape=True)
rigs = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
rig = rigs[0]


def points(obj):
    graph = bpy.context.evaluated_depsgraph_get()
    graph.update()
    shape = obj.evaluated_get(graph)
    return [shape.matrix_world @ vertex.co for vertex in shape.data.vertices]


found, rest = {}, {}
for obj in meshes:
    weights = {}
    for vertex in obj.data.vertices:
        for group in vertex.groups:
            weights.setdefault(obj.vertex_groups[group.group].name, []).append(group.weight)
    rest[obj.name] = points(obj)
    found[obj.name] = {
        "points": [list(point) for point in rest[obj.name]],
        "weights": {name: [min(values), max(values)] for name, values in weights.items()},
        "shape_keys": [key.name for key in obj.data.shape_keys.key_blocks]
        if obj.data.shape_keys else []}
bone = rig.pose.bones[bone_name]
for turned in (bone, bone.parent):
    turned.rotation_mode = "XYZ"
    turned.rotation_euler = (math.radians(35), math.radians(10), math.radians(-20))
bpy.context.view_layer.update()
carried = (rig.matrix_world @ bone.matrix @ bone.bone.matrix_local.inverted()
           @ rig.matrix_world.inverted())
for obj in meshes:
    found[obj.name]["turned"] = [list(point) for point in points(obj)]
    found[obj.name]["expected"] = [list(Matrix(carried) @ point) for point in rest[obj.name]]
with open(out, "w", encoding="utf-8") as file:
    json.dump({"armatures": len(rigs), "bones": len(rig.data.bones), "meshes": found}, file)
