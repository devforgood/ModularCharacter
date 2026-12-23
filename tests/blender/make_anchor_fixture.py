"""Build rigid props that have no skin weights, for tests of attachment anchors.

Run inside Blender:
    blender --background --factory-startup --python tests/blender/make_anchor_fixture.py -- <out_dir>

Contents:
    helmet.blend, .fbx, .glb   Helmet: a closed lopsided box that no turn or mirroring
                          maps onto itself, with a shape key and an object transform
                          that moves, turns and scales it, standing far from any
                          character. Its vertex group Bone01 is left over from another
                          rig: named like a bone of the humanoid fixtures, bound to none.
    buckle.blend          Buckle: the same shape, parented to a bone of a rig that is
                          itself moved and animated.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

CORNERS = [(-0.05, -0.04, -0.03), (0.05, -0.04, -0.03), (0.05, 0.04, -0.03), (-0.05, 0.04, -0.03),
           (-0.05, -0.04, 0.03), (0.05, -0.04, 0.03), (0.07, 0.05, 0.06), (-0.05, 0.04, 0.03)]
FACES = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def prop(name: str):
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(CORNERS, [], FACES)
    mesh.uv_layers.new(name="UVMap")
    material = bpy.data.materials.new("Metal")
    material.use_nodes = True
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def main() -> None:
    out_dir = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    helmet = prop("Helmet")
    helmet.location, helmet.scale = (5.0, 2.0, 0.5), (2.0, 2.0, 2.0)
    helmet.rotation_euler = (math.radians(20), math.radians(30), math.radians(40))
    helmet.vertex_groups.new(name="Bone01").add([0, 1, 2], 1.0, "REPLACE")
    helmet.shape_key_add(name="Basis")
    plume = helmet.shape_key_add(name="Plume", from_mix=False)
    plume.value = 0.0
    plume.data[6].co.z += 0.02
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "helmet.blend"))
    bpy.ops.export_scene.fbx(filepath=str(out_dir / "helmet.fbx"), add_leaf_bones=False)
    bpy.ops.export_scene.gltf(filepath=str(out_dir / "helmet.glb"), export_format="GLB")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    armature = bpy.data.armatures.new("OtherRig")
    rig = bpy.data.objects.new("OtherRig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    bone = armature.edit_bones.new("Hip")
    bone.head, bone.tail = (0, 0, 1), (0, 0, 1.2)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.location.x = 3.0
    buckle = prop("Buckle")
    buckle.parent, buckle.parent_type, buckle.parent_bone = rig, "BONE", "Hip"
    bpy.context.view_layer.update()
    buckle.matrix_world = Matrix.Translation((3.0, -0.2, 1.1))
    rig.keyframe_insert("location", frame=1)
    rig.location.x = 4.0
    rig.keyframe_insert("location", frame=10)
    bpy.context.scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "buckle.blend"))


if __name__ == "__main__":
    main()
