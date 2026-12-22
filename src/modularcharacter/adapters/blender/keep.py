"""One hash per thing a repair of textures must leave alone, inside Blender."""
from __future__ import annotations

import hashlib
import json

SKIPPED = {".select_vert", ".select_edge", ".select_poly"}   # what is selected is no data
SIZES = {"FLOAT": ("value", 1), "INT": ("value", 1), "BOOLEAN": ("value", 1),
         "INT8": ("value", 1), "FLOAT_VECTOR": ("vector", 3), "FLOAT2": ("vector", 2),
         "FLOAT_COLOR": ("color", 4), "BYTE_COLOR": ("color", 4), "QUATERNION": ("value", 4),
         "INT32_2D": ("value", 2), "INT16_2D": ("value", 2)}


class CannotCheck(RuntimeError):
    """Something on the mesh cannot be compared, so it cannot be promised."""


def read(items, name: str, size: int):
    import numpy
    values = numpy.empty(len(items) * size, dtype=numpy.float64)
    items.foreach_get(name, values)
    return numpy.round(values, 6) + 0.0


def snapshot() -> dict[str, str]:
    """Hashes by "kind object": geometry with transforms, every attribute (UVs, colours,
    seams, custom normals), corner normals, weights, shape keys, modifiers, material
    slots, and bones."""
    import bpy
    found: dict[str, str] = {}

    def add(kind: str, name: str, *values) -> None:
        digest = hashlib.sha256()
        for value in values:
            digest.update(value.tobytes() if hasattr(value, "tobytes")
                          else json.dumps(value, ensure_ascii=False).encode())
        found[f"{kind} {name}"] = digest.hexdigest()
    for obj in bpy.data.objects:
        place = [round(value, 6) for row in obj.matrix_world for value in row]
        parent = obj.parent.name if obj.parent else None
        if obj.type == "ARMATURE":
            add("bones", obj.name, place, parent, [
                (bone.name, bone.parent.name if bone.parent else None, bone.use_deform,
                 [round(value, 6) for row in bone.matrix_local for value in row])
                for bone in obj.data.bones], [
                (bone.name, [round(value, 6) for row in bone.matrix_basis for value in row])
                for bone in obj.pose.bones])
        if obj.type != "MESH":
            continue
        mesh, name = obj.data, obj.name
        add("geometry", name, place, parent, read(mesh.vertices, "co", 3),
            read(mesh.loops, "vertex_index", 1), read(mesh.polygons, "loop_total", 1))
        for attribute in mesh.attributes:
            if attribute.name in SKIPPED:
                continue
            if attribute.data_type not in SIZES:
                raise CannotCheck(f"{name}: attribute {attribute.name} is of type "
                                  f"{attribute.data_type}, which is not compared.")
            field, size = SIZES[attribute.data_type]
            add(f"attribute {attribute.name} of", name, attribute.domain, attribute.data_type,
                read(attribute.data, field, size))
        add("normals", name, read(mesh.corner_normals, "vector", 3))
        groups = [group.name for group in obj.vertex_groups]
        add("weights", name, groups, [[(entry.group, round(entry.weight, 6))
                                       for entry in vertex.groups] for vertex in mesh.vertices]
            if groups else [])
        keys = mesh.shape_keys.key_blocks if mesh.shape_keys else []
        add("shape keys", name, [(key.name, round(key.value, 6), key.relative_key.name)
                                 for key in keys], *(read(key.data, "co", 3) for key in keys))
        add("modifiers", name, [(modifier.type, modifier.name,
                                 getattr(getattr(modifier, "object", None), "name", None))
                                for modifier in obj.modifiers])
        add("materials", name, [slot.material.name if slot.material else None
                                for slot in obj.material_slots])
    return found


def differences(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(name for name in before.keys() | after.keys()
                  if before.get(name) != after.get(name))
