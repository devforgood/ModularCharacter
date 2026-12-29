"""How the export describes a material: only links it can name exactly get a texture."""
from __future__ import annotations

from pathlib import Path

import pytest

from conftest import REPO_ROOT, run_blender

SCRIPT = """
import sys
sys.path.insert(0, {scripts!r})
import bpy
from blender_export import describe_materials

bpy.ops.mesh.primitive_plane_add()
mesh = bpy.context.active_object
textures = []


def build(name, wire):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    shader = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image = bpy.data.images.new(name + "Picture", 2, 2)
    textures.append({{"image": texture.image.name, "file": "textures/" + name + ".png"}})
    wire(tree, texture, shader)
    mesh.data.materials.append(material)


def through(kind, **settings):
    def wire(tree, texture, shader):
        node = tree.nodes.new(kind)
        for key, value in settings.items():
            if hasattr(node, key):
                setattr(node, key, value)
            else:
                node.inputs[key].default_value = value
        tree.links.new(texture.outputs[0], node.inputs["Color"])
        tree.links.new(node.outputs[0], shader.inputs[
            "Normal" if kind == "ShaderNodeNormalMap" else "Roughness"])
    return wire


def packed(tree, texture, shader):
    split = tree.nodes.new("ShaderNodeSeparateColor")
    turned = tree.nodes.new("ShaderNodeInvert")
    tree.links.new(texture.outputs["Color"], split.inputs[0])
    tree.links.new(split.outputs["Green"], turned.inputs["Color"])
    tree.links.new(turned.outputs[0], shader.inputs["Roughness"])
    tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
    tree.links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])


def scaled(tree, texture, shader):
    mapping = tree.nodes.new("ShaderNodeMapping")
    tree.links.new(mapping.outputs[0], texture.inputs["Vector"])
    tree.links.new(texture.outputs[0], shader.inputs["Base Color"])


def other_uv(name):
    def wire(tree, texture, shader):
        node = tree.nodes.new("ShaderNodeUVMap")
        node.uv_map = name
        tree.links.new(node.outputs[0], texture.inputs["Vector"])
        tree.links.new(texture.outputs[0], shader.inputs["Base Color"])
    return wire


def muted(tree, texture, shader):
    through("ShaderNodeInvert")(tree, texture, shader)
    next(node for node in tree.nodes if node.type == "INVERT").mute = True


def not_principled(tree, texture, shader):
    glow = tree.nodes.new("ShaderNodeEmission")
    tree.links.new(glow.outputs[0], tree.get_output_node("ALL").inputs["Surface"])


mesh.data.uv_layers.new(name="Second")
first = mesh.data.uv_layers[0].name
for name, wire in {{
        "Packed": packed, "Bump": through("ShaderNodeNormalMap"),
        "HalfBump": through("ShaderNodeNormalMap", Strength=0.5),
        "NoBump": through("ShaderNodeNormalMap", Strength=0.0),
        "Gamma": through("ShaderNodeGamma"), "Scaled": scaled, "First": other_uv(first),
        "Second": other_uv("Second"), "Muted": muted, "Glow": not_principled}}.items():
    build(name, wire)
mesh.data.materials.append(bpy.data.materials["Bump"])  # used twice, described once
found = {{entry["name"]: entry for entry in describe_materials([mesh], textures)}}
assert len(found) == 10 and list(found) == sorted(found)
links = {{name: {{link["input"]: (link["file"], link["channel"], link["inverted"])
                for link in entry["links"]}} for name, entry in found.items()}}
picture = "textures/Packed.png"
assert links["Packed"] == {{"Roughness": (picture, "g", True), "Metallic": (picture, "b", False),
                           "Alpha": (picture, "a", False)}}, links["Packed"]
assert links["Bump"] == {{"Normal": ("textures/Bump.png", "rgb", False)}}
assert links["First"] == {{"Base Color": ("textures/First.png", "rgb", False)}}
strengths = {{name: [link.get("strength") for link in entry["links"]]
             for name, entry in found.items()}}
assert links["HalfBump"] == {{"Normal": ("textures/HalfBump.png", "rgb", False)}}
assert strengths["HalfBump"] == [0.5] and strengths["Bump"] == [1] and links["NoBump"] == {{}}
assert strengths["First"] == [None]
unknown = (None, None, False)
assert links["Gamma"] == links["Muted"] == {{"Roughness": unknown}}
assert links["Scaled"] == links["Second"] == {{"Base Color": unknown}}
assert found["Glow"] == {{"name": "Glow", "shader": None, "links": [], "values": {{}}}}
assert len(found["Bump"]["values"]["Base Color"]) == 3
assert "Roughness" not in found["Packed"]["values"] and "Alpha" in found["Bump"]["values"]
"""


@pytest.mark.blender
def test_materials_are_described_without_guessing(blender: str, tmp_path: Path) -> None:
    script = tmp_path / "describe.py"
    script.write_text(SCRIPT.format(scripts=str(REPO_ROOT / "scripts")), encoding="utf-8")
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                       "--python", str(script))
    assert done.returncode == 0, done.stdout + done.stderr
