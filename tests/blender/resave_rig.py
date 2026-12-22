"""Save one rigged asset again in other ways, for tests of skeleton identity.

    blender -b --factory-startup --python tests/blender/resave_rig.py -- <source.fbx> <out dir>

Writes into <out dir>: copy.blend and copy.glb (the rig as it is), applied.fbx (the
armature's scale applied to its bones, so an armature at 0.01 over bones in centimetres
becomes one at 1 over bones in metres, the same size in the scene) and other.fbx (one
bone moved by 3% of the height: another character on the same bone names).
"""
from __future__ import annotations

import sys
from pathlib import Path

import bpy

source, out = (Path(value) for value in sys.argv[sys.argv.index("--") + 1:])
out.mkdir(parents=True, exist_ok=True)


def load() -> bpy.types.Object:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(source))
    return next(obj for obj in bpy.data.objects if obj.type == "ARMATURE")


load()
bpy.ops.wm.save_as_mainfile(filepath=str(out / "copy.blend"), copy=True)
bpy.ops.export_scene.gltf(filepath=str(out / "copy.glb"), export_format="GLB")

armature = load()
bpy.ops.object.select_all(action="SELECT")
bpy.context.view_layer.objects.active = armature
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
bpy.ops.export_scene.fbx(filepath=str(out / "applied.fbx"), add_leaf_bones=False)

armature = load()
height = armature.dimensions.z
bpy.context.view_layer.objects.active = armature
bpy.ops.object.mode_set(mode="EDIT")
bone = max(armature.data.edit_bones, key=lambda bone: bone.head.z)  # the top one
shift = 0.03 * height / armature.matrix_world.to_scale().z
bone.head.z += shift
bone.tail.z += shift
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.export_scene.fbx(filepath=str(out / "other.fbx"), add_leaf_bones=False)
