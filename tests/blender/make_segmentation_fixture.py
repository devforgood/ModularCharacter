"""Build the segmentation test asset: one mesh object holding a body, clothes on
the same surface and in the same material, and a separate accessory.

Usage: blender --background --python make_segmentation_fixture.py -- <out.blend> [--shield]

With --shield a second mesh object stands in front of the character and hides
part of it from the front. With --no-shape-keys the mesh has none; with --wider its shape key is on. With
--custom-normals every face corner has a normal of its own, tilted off the
surface's. With --paint the clothes are red and the skin is not, in two more
materials, so that a model that looks at pictures has something to see.

Beside the file it writes labels-truth.json, labels-ragged.json and
labels-seeds.json (three bands and the accessory labelled, the rest unknown), labellings of
the object's faces. The mesh itself comes from tests/segmentation_meshes.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from segmentation_meshes import COLUMNS, ragged, seeds, tube  # noqa: E402

OBJECT_NAME = "Character"


def main() -> None:
    output = Path(sys.argv[sys.argv.index("--") + 1])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    made = tube()
    mesh = bpy.data.meshes.new(OBJECT_NAME)
    mesh.from_pydata(made["positions"], [], made["polygons"])
    mesh.update()
    obj = bpy.data.objects.new(OBJECT_NAME, mesh)
    bpy.context.scene.collection.objects.link(obj)

    # Body and clothing share one material; only the accessory has its own.
    for name in ("Skin_And_Cloth", "Metal"):
        mesh.materials.append(bpy.data.materials.new(name))
    for polygon, label in zip(mesh.polygons, made["truth"], strict=True):
        polygon.material_index = 1 if label == "accessory" else 0
    if "--paint" in sys.argv:
        for name, color, label in (("Paint_Cloth", (0.7, 0.05, 0.05, 1.0), "clothing"),
                                   ("Paint_Skin", (0.9, 0.7, 0.55, 1.0), "body")):
            material = bpy.data.materials.new(name)
            material.use_nodes = True
            shader = next(node for node in material.node_tree.nodes
                          if node.type == "BSDF_PRINCIPLED")
            shader.inputs["Base Color"].default_value = color
            mesh.materials.append(material)
            for polygon, found in zip(mesh.polygons, made["truth"], strict=True):
                if found == label:
                    polygon.material_index = len(mesh.materials) - 1

    # Two UV layers; the first is cut along the tube's seam.
    for name, scale in (("UVMap", 1.0), ("Lightmap", 0.5)):
        layer = mesh.uv_layers.new(name=name)
        for polygon in mesh.polygons:
            for loop_index in polygon.loop_indices:
                vertex = mesh.loops[loop_index].vertex_index
                x, y, z = mesh.vertices[vertex].co
                column = vertex % (COLUMNS + 1) if vertex < len(mesh.vertices) - 6 else 0
                layer.data[loop_index].uv = (scale * column / COLUMNS, scale * (z - 0.5))

    armature_data = bpy.data.armatures.new("Rig")
    armature = bpy.data.objects.new("Rig", armature_data)
    bpy.context.scene.collection.objects.link(armature)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    lower = armature_data.edit_bones.new("Lower")
    lower.head, lower.tail = (0, 0, 0.5), (0, 0, 1.0)
    upper = armature_data.edit_bones.new("Upper")
    upper.head, upper.tail = (0, 0, 1.0), (0, 0, 1.5)
    upper.parent = lower
    bpy.ops.object.mode_set(mode="OBJECT")
    groups = {name: obj.vertex_groups.new(name=name) for name in ("Lower", "Upper")}
    for vertex in mesh.vertices:
        share = min(1.0, max(0.0, (vertex.co.z - 0.7) / 0.6))   # uneven blend up the tube
        groups["Lower"].add([vertex.index], 1.0 - share, "REPLACE")
        groups["Upper"].add([vertex.index], share, "REPLACE")
    modifier = obj.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature
    obj.parent = armature

    # Labels as an artist would paint them: a vertex group per label.
    for name, label in (("seg_clothing", "clothing"), ("seg_accessory", "accessory")):
        group = obj.vertex_groups.new(name=name)
        members = {vertex for polygon, found in zip(made["polygons"], made["truth"], strict=True)
                   if found == label for vertex in polygon}
        group.add(sorted(members), 1.0, "REPLACE")

    if "--no-shape-keys" not in sys.argv:
        obj.shape_key_add(name="Basis")
        key = obj.shape_key_add(name="Wider")
        # Blender 5 starts a new key at 1. --wider leaves it on: the tube draws wider.
        key.value = 1.0 if "--wider" in sys.argv else 0.0
        for point in key.data:
            point.co.x *= 1.1
    if "--custom-normals" in sys.argv:
        tilted = []
        for loop in mesh.loops:
            x, y, _ = mesh.vertices[loop.vertex_index].co
            length = (x * x + y * y) ** 0.5 or 1.0
            tilted.append((0.8 * x / length, 0.8 * y / length, 0.6))
        mesh.normals_split_custom_set(tilted)
    attribute = mesh.attributes.new("wear", "FLOAT", "FACE")
    for index, item in enumerate(attribute.data):
        item.value = index / len(mesh.polygons)
    mesh.color_attributes.new("Tint", "BYTE_COLOR", "CORNER")

    if "--shield" in sys.argv:
        shield = bpy.data.meshes.new("Shield")
        shield.from_pydata([(-0.3, -0.5, 0.9), (0.3, -0.5, 0.9), (0.3, -0.5, 1.5),
                            (-0.3, -0.5, 1.5)], [], [(0, 1, 2, 3)])
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("Shield", shield))

    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    for name, labels in (("truth", made["truth"]), ("ragged", ragged(made)),
                         ("seeds", seeds(made))):
        (output.parent / f"labels-{name}.json").write_text(json.dumps(
            {"schema_version": "1.0", "object": OBJECT_NAME,
             "face_count": len(labels), "labels": labels}), encoding="utf-8")
    print(f"Segmentation fixture: {output}")


if __name__ == "__main__":
    main()
