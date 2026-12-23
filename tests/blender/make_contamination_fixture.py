"""A figure like a post, skin below and blue cloth above, in one mesh, material and texture.

Usage: blender --background --python make_contamination_fixture.py -- <out.blend> [kind ...]
Kinds: `stain`, a disc of skin colour on the cloth, across the UV seam; `sleeve`, one of
cloth colour on the skin; `twin`, a second object that shows the stained texels;
`cover`, a block around the place of the stain; `moved`, a mapping node before the texture;
`lining`, a wall right behind the outer one, all of it skin colour; `woven`, a grain in every colour; `rough`, a roughness map in which the stain is smooth.
Beside the file: labels.json.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import numpy

AROUND, UP, RADIUS, HEIGHT = 48, 60, 0.2, 1.8
WIDTH, TALL = 512, 512
SKIN, CLOTH = (0.80, 0.58, 0.47), (0.12, 0.20, 0.45)


def main() -> None:
    output, *kinds = sys.argv[sys.argv.index("--") + 1:]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    points = [(RADIUS * math.cos(2 * math.pi * column / AROUND),
               RADIUS * math.sin(2 * math.pi * column / AROUND), HEIGHT * row / UP)
              for row in range(UP + 1) for column in range(AROUND)]
    faces = [(row * AROUND + column, row * AROUND + (column + 1) % AROUND,
              (row + 1) * AROUND + (column + 1) % AROUND, (row + 1) * AROUND + column)
             for row in range(UP) for column in range(AROUND)]
    inner = "lining" in kinds
    if inner:
        thin = (RADIUS - 0.006) / RADIUS
        points += [(x * thin, y * thin, z) for x, y, z in points]
        faces += [tuple(corner + (UP + 1) * AROUND for corner in face) for face in faces]
    mesh = bpy.data.meshes.new("Figure")
    mesh.from_pydata(points, [], faces)
    layer = mesh.uv_layers.new(name="UVMap")
    corners = [((column + right) / AROUND, (row + top) / UP) for row in range(UP)
               for column in range(AROUND) for right, top in ((0, 0), (1, 0), (1, 1), (0, 1))]
    if inner:        # the lower quarter of the texture is skin
        corners += [(u, v / 4) for u, v in corners]
    layer.uv.foreach_set("vector", numpy.array(corners).ravel())

    across = (numpy.arange(WIDTH) + 0.5) / WIDTH * 2 * math.pi * RADIUS
    height = ((numpy.arange(TALL) + 0.5) / TALL * HEIGHT)[:, None]
    round_ = 2 * math.pi * RADIUS
    pixels = numpy.ones((TALL, WIDTH, 4), dtype=numpy.float32)
    pixels[..., :3] = numpy.where((height < HEIGHT / 2)[..., None], SKIN, CLOTH)

    def disc(middle: float, colour, pixels=pixels) -> None:
        away = numpy.minimum(across, round_ - across)      # round the seam at angle 0
        pixels[(away ** 2 + (height - middle) ** 2) < 0.05 ** 2, :3] = colour
    if "stain" in kinds:
        disc(1.4, SKIN)
    if "sleeve" in kinds:
        disc(0.4, CLOTH)
    if "woven" in kinds:
        pixels[..., :3] += numpy.random.default_rng(0).normal(0.0, 0.02, (TALL, WIDTH, 1))

    def packed(name: str, pixels: numpy.ndarray):
        image = bpy.data.images.new(name, WIDTH, TALL)
        image.pixels.foreach_set(pixels.ravel())
        image.update()
        image.pack()
        return image
    image = packed("Colour", pixels)

    material = bpy.data.materials.new("Everything")
    material.use_nodes = True
    tree = material.node_tree
    node = tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    tree.links.new(node.outputs["Color"], next(
        one for one in tree.nodes if one.type == "BSDF_PRINCIPLED").inputs["Base Color"])
    if "rough" in kinds:
        rough = numpy.ones((TALL, WIDTH, 4), dtype=numpy.float32)
        rough[..., :3] = 0.8
        disc(1.4, 0.3, rough)
        other = tree.nodes.new("ShaderNodeTexImage")
        other.image = packed("Rough", rough)
        other.image.colorspace_settings.name = "Non-Color"
        tree.links.new(other.outputs["Color"], next(
            one for one in tree.nodes if one.type == "BSDF_PRINCIPLED").inputs["Roughness"])
    if "moved" in kinds:
        tree.links.new(tree.nodes.new("ShaderNodeMapping").outputs[0], node.inputs["Vector"])
    mesh.materials.append(material)
    figure = bpy.data.objects.new("Figure", mesh)
    bpy.context.scene.collection.objects.link(figure)
    if "twin" in kinds:
        twin = bpy.data.objects.new("Twin", mesh.copy())
        twin.location.x = 2.0
        bpy.context.scene.collection.objects.link(twin)
    if "cover" in kinds:
        bpy.ops.mesh.primitive_cube_add(size=0.6, location=(0.0, 0.0, 1.4))
    bpy.ops.wm.save_as_mainfile(filepath=output)
    Path(output).with_name("labels.json").write_text(json.dumps({
        "object": "Figure", "face_count": len(faces),
        "labels": ["body" if index % (UP * AROUND) < UP * AROUND // 2 else "clothing"
                   for index in range(len(faces))]}), encoding="utf-8")


main()
