"""Create a tiny UV-mapped Blender file with a leather material for integration tests."""
from __future__ import annotations

import sys
from pathlib import Path

import bpy

raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = Path(raw[0]).resolve()
out.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
obj = bpy.context.object
obj.name = "LeatherTestMesh"
obj.data.name = "LeatherTestMesh"
uv = obj.data.uv_layers.new(name="UVMap")
for index, _loop in enumerate(obj.data.loops):
    uv.data[index].uv = ((index % 4) / 3, (index // 4) / 5)
mat = bpy.data.materials.new("Worn_Leather_Test")
mat.use_nodes = True
shader = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
shader.inputs["Roughness"].default_value = 0.2
shader.inputs["Metallic"].default_value = 0.4
obj.data.materials.append(mat)
bpy.ops.wm.save_as_mainfile(filepath=str(out))

# With a second argument, a second file: a skinned mesh with several materials, for
# everything refinement must tell apart or leave alone.
#   Leather_Coat    numbers, a base colour texture, a Normal Map and a Bump node
#   Leather_Strap   roughness driven by a texture, no base colour texture
#   Linen_Shirt     another type, showing other texels of the coat's base colour texture
#   Material.001    unknown name, and an image node without an image
#   (plain mode: only Linen_Shirt, so a leather profile finds nothing)
if len(raw) > 1:
    rich = Path(raw[1]).resolve()
    plain = len(raw) > 2 and raw[2] == "plain"
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.armature_add(location=(0.0, 0.0, 0.0))
    rig = bpy.context.object
    rig.name = "Rig"
    bpy.ops.mesh.primitive_cube_add(location=(0.0, 0.0, 1.0))
    body = bpy.context.object
    body.name = "Outfit"
    body.data.uv_layers[0].name = "UVMap"
    body.vertex_groups.new(name="Bone").add(
        [vertex.index for vertex in body.data.vertices], 1.0, "REPLACE")
    body.modifiers.new("Armature", "ARMATURE").object = rig
    body.parent = rig

    def material(name: str, roughness: float = 0.2):
        made = bpy.data.materials.new(name)
        made.use_nodes = True
        node = next(n for n in made.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        node.inputs["Roughness"].default_value = roughness
        node.inputs["Metallic"].default_value = 0.4
        body.data.materials.append(made)
        return made, node

    def image(name: str, size: int = 4, colour=(0.0, 0.0, 0.0)):
        made = bpy.data.images.new(name, width=size, height=size)
        made.pixels = [*colour, 1.0] * (size * size)
        made.filepath_raw = str(rich.parent / (name + ".png"))
        made.file_format = "PNG"
        made.save()
        return made

    if plain:
        material("Linen_Shirt")
    else:
        coat, coat_shader = material("Leather_Coat")
        coat_shader.inputs["Coat Weight"].default_value = 0.5
        tree = coat.node_tree
        picture = tree.nodes.new("ShaderNodeTexImage")
        picture.image = image("coat_normal")
        picture.image.colorspace_settings.name = "Non-Color"
        normal = tree.nodes.new("ShaderNodeNormalMap")
        normal.inputs["Strength"].default_value = 1.0
        bump = tree.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 1.0
        tree.links.new(picture.outputs["Color"], normal.inputs["Color"])
        tree.links.new(normal.outputs["Normal"], bump.inputs["Normal"])
        tree.links.new(bump.outputs["Normal"], coat_shader.inputs["Normal"])

        # One base colour image for the coat and, as in a texture atlas, for the shirt.
        atlas = image("outfit_color", 32, (0.5, 0.25, 0.125))
        colour = tree.nodes.new("ShaderNodeTexImage")
        colour.image = atlas
        tree.links.new(colour.outputs["Color"], coat_shader.inputs["Base Color"])

        strap, strap_shader = material("Leather_Strap")
        rough = strap.node_tree.nodes.new("ShaderNodeTexImage")
        rough.image = image("strap_roughness")
        strap.node_tree.links.new(rough.outputs["Color"], strap_shader.inputs["Roughness"])

        shirt, shirt_shader = material("Linen_Shirt", roughness=0.3)
        shared = shirt.node_tree.nodes.new("ShaderNodeTexImage")
        shared.image = atlas
        shirt.node_tree.links.new(shared.outputs["Color"], shirt_shader.inputs["Base Color"])
        unknown, _ = material("Material.001", roughness=0.1)
        unknown.node_tree.nodes.new("ShaderNodeTexImage")  # no image in it
        for index, polygon in enumerate(body.data.polygons):
            polygon.material_index = index % 4
    bpy.ops.wm.save_as_mainfile(filepath=str(rich))
