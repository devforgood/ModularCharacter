"""Make a small animation clip on a rig, or read joint positions of one, for tests.

    make <rig.fbx> <clip.fbx> <upper arm>   the root travels 1 m forward, the arm rises 90 degrees
    read <clip.fbx> <out.json> <frame>...   head of every bone in world space at these frames
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


def armature():
    found, = (obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    return found


def main() -> None:
    mode, source, output, *rest = sys.argv[sys.argv.index("--") + 1:]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=source)
    rig = armature()
    world = rig.matrix_world
    if mode == "make":
        rig.animation_data_clear()
        root = next(bone for bone in rig.pose.bones if bone.parent is None)
        arm = rig.pose.bones[rest[0]]
        for bone in (root, arm):
            bone.rotation_mode = "QUATERNION"
        for frame, part in ((0, 0.0), (10, 1.0)):
            for bone in (root, arm):
                bone.matrix_basis = Matrix.Identity(4)
            bpy.context.view_layer.update()
            root.matrix = (world.inverted() @ Matrix.Translation(Vector((0, -part, 0)))
                           @ world @ root.matrix)
            bpy.context.view_layer.update()
            pivot = Matrix.Translation((world @ arm.matrix).translation)
            arm.matrix = (world.inverted() @ pivot @ Matrix.Rotation(
                math.radians(-90 * part), 4, "Y") @ pivot.inverted() @ world @ arm.matrix)
            root.keyframe_insert("location", frame=frame)
            arm.keyframe_insert("rotation_quaternion", frame=frame)
        bpy.context.scene.frame_start, bpy.context.scene.frame_end = 0, 10
        bpy.context.scene.render.fps = 30
        bpy.ops.export_scene.fbx(filepath=output, add_leaf_bones=False, bake_anim=True,
                                 bake_anim_use_all_actions=False, bake_anim_use_nla_strips=False,
                                 bake_anim_simplify_factor=0.0)
        return
    start = int(rig.animation_data.action.frame_range[0])
    found = {"length": int(rig.animation_data.action.frame_range[1]) - start}
    for frame in rest:
        bpy.context.scene.frame_set(start + int(frame))
        found[frame] = {bone.name: list((world @ bone.matrix).translation)
                        for bone in rig.pose.bones}
    Path(output).write_text(json.dumps(found), encoding="utf-8")


if __name__ == "__main__":
    main()
