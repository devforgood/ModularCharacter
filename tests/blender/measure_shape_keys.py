"""Print the shape keys of every mesh in a file as JSON, for round-trip tests.

    blender --background --factory-startup --python measure_shape_keys.py -- <out.json> <file>...

For each file, each mesh object and each shape key other than the first (the basis), lists
the vertices the key moves as [basis position, offset], in world space, with
vertices at the same position and offset listed once. Exporters split and
reorder vertices, so positions are compared, not indices.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from modularcharacter.adapters.blender.scene import load_source  # noqa: E402

MOVED = 1e-6


def measure(obj) -> dict:
    keys = obj.data.shape_keys
    if not keys:
        return {}
    world = obj.matrix_world
    rotation = world.to_3x3()
    basis = keys.key_blocks[0]
    result = {}
    for block in keys.key_blocks[1:]:
        moved = set()
        for index, point in enumerate(block.data):
            offset = point.co - basis.data[index].co
            if offset.length > MOVED:
                position = world @ basis.data[index].co
                moved.add((tuple(round(v, 5) for v in position),
                           tuple(round(v, 5) for v in rotation @ offset)))
        result[block.name] = {"value": block.value, "moved": sorted(moved)}
    return result


def main() -> None:
    arguments = sys.argv[sys.argv.index("--") + 1:]
    output = Path(arguments[0]).resolve()
    files = {}
    for argument in arguments[1:]:
        source = Path(argument).resolve()
        if source.suffix.lower() == ".blend":
            bpy.ops.wm.open_mainfile(filepath=str(source))
        else:
            load_source(source)
        files[argument] = {obj.name: measure(obj)
                           for obj in bpy.data.objects if obj.type == "MESH"}
    output.write_text(json.dumps(files, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
