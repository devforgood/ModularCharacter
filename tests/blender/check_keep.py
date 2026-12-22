"""What the snapshot of adapters/blender/keep.py notices.

    blender --background <smooth face fixture> --python check_keep.py -- <out.json>

Changes one thing after another, writes which entries differ, and puts it back.
"""
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from modularcharacter.adapters.blender.keep import differences, snapshot  # noqa: E402

head, rig = bpy.data.objects["Head"], bpy.data.objects["Rig"]
mesh = head.data
before = snapshot()
found = {"nothing": differences(before, snapshot())}


def move(owner, name, value):
    """`owner` finds what to change anew each time: Blender may move mesh data."""
    old = getattr(owner(), name)
    old = tuple(old) if hasattr(old, "__len__") else old
    setattr(owner(), name, value)
    return lambda: setattr(owner(), name, old)


def weigh(value):
    head.vertex_groups[0].add([3], value, "REPLACE")
    return lambda: head.vertex_groups[0].add([3], 1.0, "REPLACE")


changes = {
    "uv": lambda: move(lambda: mesh.uv_layers[0].data[4].uv, "x", 0.77),
    "shape key": lambda: move(lambda: mesh.shape_keys.key_blocks["Smile"].data[9].co, "x", 0.5),
    "colour": lambda: move(lambda: mesh.color_attributes["Paint"].data[2], "color", (1, 0, 0, 1)),
    "weight": lambda: weigh(0.25),
    "transform": lambda: move(lambda: head.location, "x", 0.5),
    "slot": lambda: move(lambda: head.material_slots[0], "material", None),
    "pose": lambda: move(lambda: rig.pose.bones["Root"].location, "y", 0.1),
    "modifier": lambda: move(lambda: head.modifiers[0], "object", None),
}
for name, change in changes.items():
    undo = change()
    bpy.context.view_layer.update()
    found[name] = differences(before, snapshot())
    undo()
    bpy.context.view_layer.update()
found["put back"] = differences(before, snapshot())
Path(sys.argv[-1]).write_text(json.dumps(found), encoding="utf-8")
