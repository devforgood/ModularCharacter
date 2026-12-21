"""Build a small rigged test asset and export it in every supported format.

Run inside Blender:
    blender --background --factory-startup --python tests/blender/make_fixture.py -- <out_dir>

The asset is generated, so no third-party model has to be stored in the repository.
"""
from __future__ import annotations

import sys
from pathlib import Path

import bpy


def build_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.5))
    body = bpy.context.active_object
    body.name = "Body"
    body.data.name = "BodyMesh"

    material = bpy.data.materials.new("Skin")
    material.use_nodes = True
    body.data.materials.append(material)

    armature = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    root = armature.edit_bones.new("Root")
    root.head = (0.0, 0.0, 0.0)
    root.tail = (0.0, 0.0, 0.5)
    tip = armature.edit_bones.new("Tip")
    tip.head = (0.0, 0.0, 0.5)
    tip.tail = (0.0, 0.0, 1.0)
    tip.parent = root
    bpy.ops.object.mode_set(mode="OBJECT")

    vertex_indices = [vertex.index for vertex in body.data.vertices]
    body.vertex_groups.new(name="Root").add(vertex_indices, 0.5, "REPLACE")
    body.vertex_groups.new(name="Tip").add(vertex_indices, 0.5, "REPLACE")
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    body.parent = rig


def main() -> None:
    out_dir = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    build_scene()
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "fixture.blend"))
    bpy.ops.export_scene.fbx(filepath=str(out_dir / "fixture.fbx"), add_leaf_bones=False)
    bpy.ops.export_scene.gltf(filepath=str(out_dir / "fixture.glb"), export_format="GLB")
    bpy.ops.wm.obj_export(filepath=str(out_dir / "fixture.obj"))


if __name__ == "__main__":
    main()
