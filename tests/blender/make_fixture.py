"""Build a small rigged test asset and export it in every supported format.

Run inside Blender:
    blender --background --factory-startup --python tests/blender/make_fixture.py -- <out_dir>

The asset is generated, so no third-party model has to be stored in the repository.

Contents:
    Rig   armature with bones Root > Tip and an object-level action named "Walk"
    Body  closed unit cube, material "Skin", skinned to Rig, shape key "Smile"
    Prop  open unit plane rotated 90 degrees about Z, material "Cloth" with a 4x4 texture
    Suit  closed unit cube with two materials: "Jacket" on four faces, "Trim" on two

Rig variants, FBX only: same_rig (a smaller Body on the same rig), helper_bone (an
extra non-deform bone, also saved as .blend), moved_bone (Tip shifted 0.1 in X), renamed_bone (Tip called Head).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bpy


def principled(material):
    return next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def build_scene(out_dir: Path, *, tip_name: str = "Tip", tip_offset_x: float = 0.0,
                body_size: float = 1.0, helper_bone: bool = False) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.mesh.primitive_cube_add(size=body_size, location=(0.0, 0.0, 0.5))
    body = bpy.context.active_object
    body.name = "Body"
    body.data.name = "BodyMesh"
    skin = bpy.data.materials.new("Skin")
    skin.use_nodes = True
    body.data.materials.append(skin)
    body.shape_key_add(name="Basis")
    smile = body.shape_key_add(name="Smile")
    smile.data[0].co.z += 0.1

    bpy.ops.mesh.primitive_plane_add(
        size=1.0, location=(2.0, 0.0, 0.0), rotation=(0.0, 0.0, math.pi / 2)
    )
    prop = bpy.context.active_object
    prop.name = "Prop"
    prop.data.name = "PropMesh"
    image = bpy.data.images.new("ClothColor", width=4, height=4)
    image.filepath_raw = str(out_dir / "cloth_color.png")
    image.file_format = "PNG"
    image.save()
    cloth = bpy.data.materials.new("Cloth")
    cloth.use_nodes = True
    texture = cloth.node_tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    cloth.node_tree.links.new(texture.outputs["Color"], principled(cloth).inputs["Base Color"])
    prop.data.materials.append(cloth)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-2.0, 0.0, 0.5))
    suit = bpy.context.active_object
    suit.name = "Suit"
    suit.data.name = "SuitMesh"
    for name in ("Jacket", "Trim"):
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        suit.data.materials.append(material)
    # Trim covers the top face and one side face, which share an edge.
    top = max(suit.data.polygons, key=lambda polygon: polygon.normal.z)
    side = max(suit.data.polygons, key=lambda polygon: polygon.normal.x)
    top.material_index = 1
    side.material_index = 1

    armature = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    root = armature.edit_bones.new("Root")
    root.head = (0.0, 0.0, 0.0)
    root.tail = (0.0, 0.0, 0.5)
    tip = armature.edit_bones.new(tip_name)
    tip.head = (tip_offset_x, 0.0, 0.5)
    tip.tail = (tip_offset_x, 0.0, 1.0)
    tip.parent = root
    if helper_bone:
        helper = armature.edit_bones.new("IK_Target")
        helper.head = (0.5, 0.0, 0.0)
        helper.tail = (0.5, 0.0, 0.3)
    bpy.ops.object.mode_set(mode="OBJECT")
    if helper_bone:
        armature.bones["IK_Target"].use_deform = False

    vertex_indices = [vertex.index for vertex in body.data.vertices]
    body.vertex_groups.new(name="Root").add(vertex_indices, 0.5, "REPLACE")
    body.vertex_groups.new(name=tip_name).add(vertex_indices, 0.5, "REPLACE")
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    body.parent = rig

    rig.keyframe_insert("location", frame=1)
    rig.location.x = 1.0
    rig.keyframe_insert("location", frame=10)
    rig.animation_data.action.name = "Walk"
    bpy.context.scene.frame_set(1)


def main() -> None:
    out_dir = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    build_scene(out_dir)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "fixture.blend"))
    bpy.ops.export_scene.fbx(filepath=str(out_dir / "fixture.fbx"), add_leaf_bones=False)
    bpy.ops.export_scene.gltf(filepath=str(out_dir / "fixture.glb"), export_format="GLB")
    bpy.ops.wm.obj_export(filepath=str(out_dir / "fixture.obj"))

    # The same character with one thing changed about its rig, for skeleton fingerprints.
    variants = {
        "same_rig": {"body_size": 0.8},
        "helper_bone": {"helper_bone": True},
        "moved_bone": {"tip_offset_x": 0.1},
        "renamed_bone": {"tip_name": "Head"},
    }
    for name, options in variants.items():
        build_scene(out_dir, **options)
        bpy.ops.export_scene.fbx(filepath=str(out_dir / f"{name}.fbx"), add_leaf_bones=False)
        if name == "helper_bone":  # FBX cannot carry the deform flag; a .blend can
            bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{name}.blend"))


if __name__ == "__main__":
    main()
