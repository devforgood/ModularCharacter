"""Compare a part file with the mesh it was cut from, without the tool's own
bookkeeping: faces are matched by where their vertices stand.

Usage: blender --background --python check_part.py -- <base.blend> <part.blend>
           <object> <label> <labels.json> <result.json>

Writes how many faces the part has and every difference found in UVs, material
assignment, vertex weights, shape keys and the modifier that binds the armature.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy


def place(point) -> tuple:
    return tuple(round(value, 5) for value in point)


def read(obj) -> dict:
    mesh = obj.data
    groups = {group.index: group.name for group in obj.vertex_groups}
    keys = mesh.shape_keys.key_blocks if mesh.shape_keys else []
    faces = {}
    for polygon in mesh.polygons:
        corners = {}
        for loop, vertex in zip(polygon.loop_indices, polygon.vertices, strict=True):
            corners[place(mesh.vertices[vertex].co)] = {
                "uv": {layer.name: place(layer.data[loop].uv) for layer in mesh.uv_layers},
                "weights": {groups[element.group]: round(element.weight, 5)
                            for element in mesh.vertices[vertex].groups},
                "keys": {key.name: place(key.data[vertex].co) for key in keys}}
        faces[frozenset(corners)] = {"material": polygon.material_index, "corners": corners,
                                     "index": polygon.index}
    return {"faces": faces,
            "materials": [slot.material.name if slot.material else None
                          for slot in obj.material_slots],
            "armature": [modifier.object.name for modifier in obj.modifiers
                         if modifier.type == "ARMATURE" and modifier.object],
            "bones": sorted(bone.name for modifier in obj.modifiers
                            if modifier.type == "ARMATURE" and modifier.object
                            for bone in modifier.object.data.bones),
            "matrix": [place(row) for row in obj.matrix_world]}


def main() -> None:
    base_path, part_path, name, label, labels_path, result_path = sys.argv[
        sys.argv.index("--") + 1:]
    labels = json.loads(Path(labels_path).read_text(encoding="utf-8"))["labels"]
    bpy.ops.wm.open_mainfile(filepath=base_path)
    base = read(bpy.data.objects[name])
    bpy.ops.wm.open_mainfile(filepath=part_path)
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    part = read(meshes[0])
    wanted = {key: face for key, face in base["faces"].items()
              if labels[face["index"]] == label}
    differences = []
    if len(meshes) != 1:
        differences.append(f"{len(meshes)} mesh objects")
    if set(part["faces"]) != set(wanted):
        differences.append(f"{len(set(part['faces']) ^ set(wanted))} faces are not the label's")
    for key in set(part["faces"]) & set(wanted):
        for field in ("material", "corners"):
            if part["faces"][key][field] != wanted[key][field]:
                differences.append(f"{field} of base face {wanted[key]['index']}")
    for field in ("materials", "armature", "bones", "matrix"):
        if part[field] != base[field]:
            differences.append(field)
    Path(result_path).write_text(json.dumps({
        "face_count": len(part["faces"]), "object": meshes[0].name,
        "differences": differences[:20]}), encoding="utf-8")


if __name__ == "__main__":
    main()
