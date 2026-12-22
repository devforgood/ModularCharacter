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
