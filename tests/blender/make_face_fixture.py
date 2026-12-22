"""A figure whose head is a flat, gridded face, with hair behind it, for the face tests.

    blender --background --factory-startup --python make_face_fixture.py -- <out.blend>

Not a likeness: no landmark model finds a face in it. The tests paint the masks a
model would have drawn. `Hair` has more vertices at the head than `Head`, and an
armature raises both by 0.5 in the pose they are saved in.
"""
import sys

import bpy


def grid(name, columns, rows, center, width, height):
    x0, y, z0 = center[0] - width / 2, center[1], center[2] - height / 2
    vertices = [(x0 + width * i / columns, y, z0 + height * j / rows)
                for j in range(rows + 1) for i in range(columns + 1)]
    faces = [(j * (columns + 1) + i, j * (columns + 1) + i + 1,
              (j + 1) * (columns + 1) + i + 1, (j + 1) * (columns + 1) + i)
             for j in range(rows) for i in range(columns)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


bpy.ops.wm.read_factory_settings(use_empty=True)
objects = [grid("Head", 20, 20, (0.0, 0.0, 1.6), 0.24, 0.24),
           grid("Hair", 40, 40, (0.0, 0.05, 1.62), 0.34, 0.34),
           grid("Body", 4, 8, (0.0, 0.0, 0.7), 0.4, 1.4)]
data = bpy.data.armatures.new("Rig")
rig = bpy.data.objects.new("Rig", data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
bone = data.edit_bones.new("Root")
bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
bpy.ops.object.mode_set(mode="POSE")
rig.pose.bones["Root"].location = (0.0, 0.5, 0.0)   # along the bone: up
bpy.ops.object.mode_set(mode="OBJECT")
for obj in objects:
    obj.vertex_groups.new(name="Root").add(range(len(obj.data.vertices)), 1.0, "REPLACE")
    obj.modifiers.new("Rig", "ARMATURE").object = rig
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
