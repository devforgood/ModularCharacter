"""A figure whose head is a flat, gridded face, with hair behind it, for the face tests.

    blender --background --factory-startup --python make_face_fixture.py -- <out.blend> [faulty | smooth]

Not a likeness: no landmark model finds a face in it. The tests paint the masks a
model would have drawn. `Hair` has more vertices at the head than `Head`, and an
armature raises both by 0.5 in the pose they are saved in. The head has a finely grained
texture. `faulty` smooths it, makes it half transparent and metal, connects a normal map
without an image, and lets the two halves of the head share their texels.
`smooth` only smooths it, and gives the head a shape key, a colour attribute and custom
normals, and the asset a second head, drawn together to a point, with the same UVs.
"""
import sys

import bpy
import numpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
FAULTY, SMOOTH = "faulty" in ARGS, "smooth" in ARGS
SIZE = 512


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
head = objects[0]
layer = head.data.uv_layers.new(name="UVMap")
for loop in head.data.loops:
    x, _, z = head.data.vertices[loop.vertex_index].co
    u, v = x / 0.24 + 0.5, (z - 1.48) / 0.24
    layer.data[loop.index].uv = (abs(u - 0.5) if FAULTY else u, v)
image = bpy.data.images.new("Skin", SIZE, SIZE)
grain = numpy.random.default_rng(5).random((SIZE, SIZE, 1))
pixels = numpy.ones((SIZE, SIZE, 4), dtype=numpy.float32)
pixels[..., :3] = numpy.array([0.8, 0.6, 0.5]) * (1.0 if FAULTY or SMOOTH else 0.6 + 0.4 * grain)
image.pixels.foreach_set(pixels.ravel())
image.pack()
material = bpy.data.materials.new("HeadMaterial")
material.use_nodes = True
tree = material.node_tree
shader = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
texture = tree.nodes.new("ShaderNodeTexImage")
texture.image = image
tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
if FAULTY:
    shader.inputs["Metallic"].default_value = 0.6
    shader.inputs["Alpha"].default_value = 0.5
    normal = tree.nodes.new("ShaderNodeNormalMap")
    tree.links.new(normal.outputs["Normal"], shader.inputs["Normal"])
head.data.materials.append(material)
if SMOOTH:
    head.shape_key_add(name="Basis")
    head.shape_key_add(name="Smile").data[5].co.z += 0.01
    paint = head.data.color_attributes.new("Paint", "FLOAT_COLOR", "POINT")
    paint.data[7].color = (0.2, 0.4, 0.6, 1.0)
    head.data.normals_split_custom_set([(0.0, -0.8, 0.6)] * len(head.data.loops))
    spare = bpy.data.objects.new("Spare", head.data.copy())
    spare.data.shape_keys and spare.shape_key_clear()
    bpy.context.scene.collection.objects.link(spare)
    for vertex in spare.data.vertices:
        vertex.co = (3.0, 0.0, 0.1)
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
bpy.ops.wm.save_as_mainfile(filepath=ARGS[0])
