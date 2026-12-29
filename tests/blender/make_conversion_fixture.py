"""A humanoid with the bones of `humanoid_a` in other places and at half the size, and
clothes for it, to convert onto `humanoid_a_every_bone`. Run by test_blender_convert.py.

Everything that can be is where the conversion's own scale and offset bring it to a known
place on the target: see `SCALE` and `back`.
"""
from __future__ import annotations

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))

from make_fixture import add_shape_key, build_humanoid  # noqa: E402


def moved(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Longer legs, wider, and half the size of humanoid_a."""
    return 0.55 * x, 0.5 * y, 0.5 * (1.15 * z if z <= 1.0 else z + 0.15)


# The bones' heads reach from 0.1 to 1.6 in the target and between these here.
LOW, HIGH = moved(0, 0, 0.1)[2], moved(0, 0, 1.6)[2]
SCALE = 1.5 / (HIGH - LOW)


def back(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Where a point has to be here for the conversion to bring it to (x, y, z)."""
    return x / SCALE, y / SCALE, (z - 0.1) / SCALE + LOW


def dress(rig, name: str, corners: list, weights: list[dict[str, float]], material: str,
          sides_only: bool = False):
    """A box with the eight given corners, below first, skinned to the rig; closed, or with
    `sides_only` open below and above."""
    data = bpy.data.meshes.new(name)
    data.from_pydata(corners, [], [*([] if sides_only else [(3, 2, 1, 0), (4, 5, 6, 7)]),
                                   (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    data.materials.append(bpy.data.materials.new(material))
    uv = data.uv_layers.new(name="UVMap")
    for index, item in enumerate(uv.data):
        item.uv = (index % 5 / 5, index % 7 / 7)
    colour = data.color_attributes.new("Tint", "FLOAT_COLOR", "POINT")
    for index, item in enumerate(colour.data):
        item.color = (index / 8, 0.5, 1 - index / 8, 1.0)
    for vertex, given in enumerate(weights):
        for bone, value in given.items():
            group = obj.vertex_groups.get(bone) or obj.vertex_groups.new(name=bone)
            group.add([vertex], value, "REPLACE")
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    obj.parent = rig
    return obj


def box(half: float, low: float, high: float) -> list:
    """Corners in front, behind and on both sides, as those of the box that
    `make_fixture.box_over_every_bone` lays around an upright bone."""
    reach = half * 2 ** 0.5
    return [back(a * reach, b * reach, z) for z in (low, high)
            for a, b in ((0, -1), (1, 0), (0, 1), (-1, 0))]


def shrink() -> object:
    """`humanoid_a` with its bones in other places; its rig."""
    build_humanoid(left_arm=45.0)
    rig = next(obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    body = next(obj for obj in bpy.data.objects if obj.type == "MESH")
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    places = {bone.name: (moved(*bone.head), moved(*bone.tail))
              for bone in rig.data.edit_bones}
    for bone in rig.data.edit_bones:
        bone.head, bone.tail = places[bone.name]
    bpy.ops.object.mode_set(mode="OBJECT")
    body.scale = (0.5, 0.5, 0.5)
    body.location = moved(*body.location)
    return rig


def sleeve(rig) -> None:
    """A tube around the left arm of the rig as it is, with a ring of four vertices at three
    tenths of the upper arm, at the elbow and at seven tenths of the forearm, weighted to
    the upper arm, to both alike and to the forearm."""
    forearm = next(bone for bone in rig.data.bones
                   if bone.head_local.x > 0 and bone.parent and bone.parent.parent
                   and bone.children and bone.children[0].head_local.x > bone.head_local.x
                   and not bone.children[0].children)
    upper = forearm.parent
    joints = [bone.head_local.copy() for bone in (upper, forearm, forearm.children[0])]
    corners, weights, outwards = [], [], []
    for start, end, share, given in (
            (joints[0], joints[1], 0.3, {upper.name: 1.0}),
            (joints[0], joints[1], 1.0, {upper.name: 0.5, forearm.name: 0.5}),
            (joints[1], joints[2], 0.7, {forearm.name: 1.0})):
        middle = start.lerp(end, share)
        along = (end - start).normalized()
        across = along.cross((0.0, 1.0, 0.0)).normalized()
        corners += [tuple(middle + a * across + b * along.cross(across))
                    for a, b in ((0.03, 0), (0, 0.03), (-0.03, 0), (0, -0.03))]
        outwards += [tuple(a * across + b * along.cross(across))
                     for a, b in ((1, 0), (0, 1), (-1, 0), (0, -1))]
        weights += [given] * 4
    data = bpy.data.meshes.new("ShirtSleeve")
    data.from_pydata(corners, [], [
        (ring + at, ring + (at + 1) % 4, ring + 4 + (at + 1) % 4, ring + 4 + at)
        for ring in (0, 4) for at in range(4)])
    obj = bpy.data.objects.new("ShirtSleeve", data)
    bpy.context.scene.collection.objects.link(obj)
    data.materials.append(bpy.data.materials.new("Cloth"))
    for vertex, given in enumerate(weights):
        for bone, value in given.items():
            group = obj.vertex_groups.get(bone) or obj.vertex_groups.new(name=bone)
            group.add([vertex], value, "REPLACE")
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    obj.parent = rig
    data.normals_split_custom_set([outwards[loop.vertex_index] for loop in data.loops])
    obj.shape_key_add(name="Basis")
    wide = obj.shape_key_add(name="Wide")
    for ring in range(0, 12, 4):
        middle = sum((data.vertices[ring + at].co for at in range(4)), start=0 * along) / 4
        for at in range(ring, ring + 4):
            wide.data[at].co = middle + 1.5 * (data.vertices[at].co - middle)


def build(out: Path) -> None:
    rig = shrink()
    # The corners come to lie on the edges of the box around the target's spine bone, between its ends.
    # Its author gave it to the chest and the spine.
    shirt = dress(rig, "Shirt", box(0.03, 1.26, 1.34),
                  [{"Bone02": 1.0}] * 4 + [{"Bone03": 0.75, "Bone02": 0.25}] * 4, "Cloth")
    shirt.shape_key_add(name="Basis")
    loose = add_shape_key(shirt, "Loose")
    for point in loose.data:
        point.co.x *= 1.5
    shirt.data.normals_split_custom_set([(0.6, 0.0, 0.8)] * len(shirt.data.loops))
    # An object scaled and turned: what it holds is not where it is in the scene.
    shirt.location, shirt.scale = (0.1, 0.0, 0.0), (0.5, 0.5, 0.5)
    for block in shirt.data.shape_keys.key_blocks:
        for point in block.data:
            point.co = ((point.co.x - 0.1) * 2, point.co.y * 2, point.co.z * 2)
    for vertex, point in zip(shirt.data.vertices,
                             shirt.data.shape_keys.key_blocks[0].data, strict=True):
        vertex.co = point.co

    # As the shirt, a little wider, and open where a garment is: eight open edges.
    dress(rig, "Vest", box(0.04, 1.26, 1.34),
          [{"Bone02": 1.0}] * 4 + [{"Bone03": 0.75, "Bone02": 0.25}] * 4, "Cloth",
          sides_only=True)
    dress(rig, "Buckle", box(0.02, 1.1, 1.15), [{"Bone01": 1.0}] * 8, "Metal")
    sleeve(rig)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "smaller.blend"))


def build_with_sleeve(out: Path) -> None:
    """The same character under other bone names, with two more bones that hang from the
    left forearm, and a sleeve whose lower end its author gave to them in part."""
    rig = shrink()
    forearm = next(bone.name for bone in rig.data.bones
                   if bone.head_local.x > 0 and bone.parent and bone.parent.parent
                   and bone.children and bone.children[0].head_local.x > bone.head_local.x
                   and not bone.children[0].children)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    above = rig.data.edit_bones[forearm]
    for name in ("Hang", "HangEnd"):
        below = rig.data.edit_bones.new(name)
        below.head = (above.head + above.tail) / 2 if name == "Hang" else above.tail
        below.tail = below.head
        below.tail.z -= 0.03
        below.parent = above
        above = below
    bpy.ops.object.mode_set(mode="OBJECT")
    for bone in rig.data.bones:
        if bone.name.startswith("Bone"):    # counted from the other end
            bone.name = f"J{99 - int(bone.name[4:])}"
    names = {"Bone": f"J{99 - int(forearm[4:])}"}
    # Round the target's left forearm, 45 degrees down from (0.378, 0, 1.252).
    root = 0.5 ** 0.5
    corners = [back(0.378 + root * (along + across), depth, 1.252 - root * (along - across))
               for along in (0.2, 0.06)
               for across, depth in ((-0.04, -0.04), (0.04, -0.04), (0.04, 0.04), (-0.04, 0.04))]
    dress(rig, "Shirt", corners,
          [{names["Bone"]: 0.25, "Hang": 0.5, "HangEnd": 0.25}] * 4 + [{names["Bone"]: 1.0}] * 4,
          "Cloth")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "sleeve.blend"))


if __name__ == "__main__":
    folder = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    build(folder)
    build_with_sleeve(folder)
