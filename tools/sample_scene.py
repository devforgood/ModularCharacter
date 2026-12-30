"""Generate the two assets of the sample character. Run inside Blender by build_sample.py:

    blender --background --factory-startup --python tools/sample_scene.py -- <out_dir>

`mannequin.glb`  a body and hair on a rig of 19 bones
`outfit.glb`     a tunic, trousers and boots on the same rig

Everything is computed here, so no third-party model is involved. The clothes are pieces of
the body's surface moved outwards, with the skin weights of the place they were taken from.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ARM = math.radians(45.0)        # below horizontal: an A-pose
NEAREST = 4                     # bones a vertex may follow
WEAVE = 128                     # pixels of the tunic's picture, each way


def along(start: Vector, length: float, side: int) -> Vector:
    return start + Vector((math.cos(ARM) * side, 0.0, -math.sin(ARM))) * length


def skeleton() -> list[tuple[str, Vector, Vector, str | None]]:
    """Every bone as name, head, tail and parent."""
    bones = [("pelvis", Vector((0, 0, 0.95)), Vector((0, 0, 1.05)), None),
             ("spine_01", Vector((0, 0, 1.05)), Vector((0, 0, 1.2)), "pelvis"),
             ("spine_02", Vector((0, 0, 1.2)), Vector((0, 0, 1.4)), "spine_01"),
             ("neck", Vector((0, 0, 1.4)), Vector((0, 0, 1.52)), "spine_02"),
             ("head", Vector((0, 0, 1.52)), Vector((0, 0, 1.75)), "neck")]
    for tag, side in (("l", 1), ("r", -1)):
        shoulder = Vector((0.17 * side, 0, 1.38))
        elbow = along(shoulder, 0.27, side)
        wrist = along(elbow, 0.25, side)
        hip, knee, ankle = (Vector((0.1 * side, 0, z)) for z in (0.92, 0.5, 0.09))
        bones += [(f"clavicle_{tag}", Vector((0.03 * side, 0, 1.38)), shoulder, "spine_02"),
                  (f"upperarm_{tag}", shoulder, elbow, f"clavicle_{tag}"),
                  (f"lowerarm_{tag}", elbow, wrist, f"upperarm_{tag}"),
                  (f"hand_{tag}", wrist, along(wrist, 0.12, side), f"lowerarm_{tag}"),
                  (f"thigh_{tag}", hip, knee, "pelvis"),
                  (f"calf_{tag}", knee, ankle, f"thigh_{tag}"),
                  (f"foot_{tag}", ankle, Vector((0.1 * side, -0.14, 0.05)), f"calf_{tag}")]
    return bones


def make_rig(bones: list) -> bpy.types.Object:
    armature = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for name, head, tail, parent in bones:
        bone = armature.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        bone.parent = armature.edit_bones[parent] if parent else None
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def body_surface() -> tuple[list[Vector], list[Vector], list[tuple[int, ...]]]:
    """A closed surface around a stick figure: points, their normals, faces."""
    points: list[Vector] = []
    radii: list[tuple[float, float]] = []
    edges: list[tuple[int, int]] = []

    def line(start: int | None, *stops: tuple[Vector, float, float]) -> int:
        for place, wide, deep in stops:
            points.append(place)
            radii.append((wide, deep))
            if start is not None:
                edges.append((start, len(points) - 1))
            start = len(points) - 1
        return start

    hips = line(None, (Vector((0, 0, 0.97)), 0.13, 0.1))
    chest = line(hips, (Vector((0, 0, 1.1)), 0.12, 0.09), (Vector((0, 0, 1.22)), 0.13, 0.1),
                 (Vector((0, 0, 1.36)), 0.12, 0.09))
    line(chest, (Vector((0, 0, 1.46)), 0.05, 0.05), (Vector((0, 0, 1.54)), 0.06, 0.07),
         (Vector((0, 0, 1.64)), 0.085, 0.1), (Vector((0, 0, 1.74)), 0.06, 0.07))
    for side in (1, -1):
        shoulder = Vector((0.17 * side, 0, 1.38))
        line(chest, (shoulder, 0.055, 0.055), (along(shoulder, 0.13, side), 0.045, 0.045),
             (along(shoulder, 0.27, side), 0.038, 0.038), (along(shoulder, 0.4, side), 0.035, 0.035),
             (along(shoulder, 0.52, side), 0.026, 0.026), (along(shoulder, 0.6, side), 0.034, 0.024),
             (along(shoulder, 0.66, side), 0.022, 0.016))
        line(hips, (Vector((0.1 * side, 0, 0.88)), 0.085, 0.085),
             (Vector((0.1 * side, 0, 0.7)), 0.07, 0.07), (Vector((0.1 * side, 0, 0.5)), 0.052, 0.055),
             (Vector((0.1 * side, 0, 0.3)), 0.048, 0.05), (Vector((0.1 * side, 0, 0.09)), 0.04, 0.045),
             (Vector((0.1 * side, -0.13, 0.05)), 0.04, 0.035))
    data = bpy.data.meshes.new("Figure")
    data.from_pydata(points, edges, [])
    figure = bpy.data.objects.new("Figure", data)
    bpy.context.scene.collection.objects.link(figure)
    skin = figure.modifiers.new("Skin", "SKIN")
    skin.use_smooth_shade = True
    figure.modifiers.new("Smooth", "SUBSURF").levels = 2
    for item, radius in zip(data.skin_vertices[0].data, radii, strict=True):
        item.radius = radius
    data.skin_vertices[0].data[0].use_root = True
    made = figure.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    found = ([vertex.co.copy() for vertex in made.vertices],
             [vertex.normal.copy() for vertex in made.vertices],
             [tuple(face.vertices) for face in made.polygons])
    figure.to_mesh_clear()
    bpy.data.objects.remove(figure)
    return found


def weights_at(point: Vector, bones: list) -> dict[str, float]:
    """The skin weights of a place: most from the bone it is nearest to."""
    def distance(head: Vector, tail: Vector) -> float:
        part = (tail - head)
        share = max(0.0, min(1.0, (point - head).dot(part) / part.length_squared))
        return (point - head - part * share).length

    near = sorted((distance(head, tail), name) for name, head, tail, _ in bones)[:NEAREST]
    power = {name: 1.0 / (0.02 + length) ** 6 for length, name in near}
    total = sum(power.values())
    kept = {name: value / total for name, value in power.items() if value / total >= 0.01}
    return {name: value / sum(kept.values()) for name, value in kept.items()}


def weave(colour: tuple[float, float, float]) -> bpy.types.Image:
    """A picture of horizontal bands in two shades of a colour, for the tunic."""
    image = bpy.data.images.new("TunicWeave", width=WEAVE, height=WEAVE)
    pixels: list[float] = []
    for row in range(WEAVE):
        shade = 1.0 if row // 4 % 2 else 0.6
        pixels += [*(value * shade for value in colour), 1.0] * WEAVE
    image.pixels = pixels
    image.pack()
    return image


def add_mesh(name: str, rig: bpy.types.Object, surface: tuple, bones: list, *,
             colour: tuple[float, float, float], roughness: float = 0.7,
             takes=lambda point: True, out: float = 0.0, woven: bool = False) -> None:
    """A skinned mesh of the faces of `surface` whose corners all are where `takes` says,
    moved outwards by `out`."""
    points, normals, faces = surface
    inside = [takes(point) for point in points]
    kept = [face for face in faces if all(inside[corner] for corner in face)]
    used = sorted({corner for face in kept for corner in face})
    number = {corner: index for index, corner in enumerate(used)}
    data = bpy.data.meshes.new(name)
    data.from_pydata([points[corner] + normals[corner] * out for corner in used], [],
                     [tuple(number[corner] for corner in face) for face in kept])
    data.shade_smooth()
    layer = data.uv_layers.new(name="UVMap")
    for loop in data.loops:                 # seen from the front; enough to carry a picture
        place = points[used[loop.vertex_index]]
        layer.data[loop.index].uv = (place.x / 1.8 + 0.5, place.z / 1.8)
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*colour, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    if woven:
        texture = material.node_tree.nodes.new("ShaderNodeTexImage")
        texture.image = weave(colour)
        material.node_tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    data.materials.append(material)
    made = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(made)
    groups = {bone: made.vertex_groups.new(name=bone) for bone, *_ in bones}
    for index, corner in enumerate(used):
        for bone, value in weights_at(points[corner], bones).items():
            groups[bone].add([index], value, "REPLACE")
    made.modifiers.new("Armature", "ARMATURE").object = rig
    made.parent = rig


def arm(point: Vector) -> float:
    """How far down an arm a place is, from the shoulder; negative in the torso."""
    return (abs(point.x) - 0.17) * math.cos(ARM) + (1.38 - point.z) * math.sin(ARM)


def on_arm(point: Vector) -> bool:
    return abs(point.x) > 0.17 and point.z > 0.85 and arm(point) > 0.05


def export(path: Path) -> None:
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB")


def main() -> None:
    out = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    bones = skeleton()

    bpy.ops.wm.read_factory_settings(use_empty=True)
    surface = body_surface()
    rig = make_rig(bones)
    add_mesh("Body", rig, surface, bones, colour=(0.72, 0.5, 0.39))
    add_mesh("Hair", rig, surface, bones, colour=(0.09, 0.05, 0.03), roughness=0.5, out=0.012,
             takes=lambda p: p.z > 1.6 and (p.y > -0.02 or p.z > 1.7))
    export(out / "mannequin.glb")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    surface = body_surface()
    rig = make_rig(bones)
    add_mesh("Tunic", rig, surface, bones, colour=(0.25, 0.45, 0.65), out=0.02, woven=True,
             takes=lambda p: arm(p) < 0.3 if on_arm(p) else 0.86 < p.z < 1.45)
    add_mesh("Trousers", rig, surface, bones, colour=(0.16, 0.14, 0.12), out=0.01,
             takes=lambda p: not on_arm(p) and 0.22 < p.z < 1.04)
    add_mesh("Boots", rig, surface, bones, colour=(0.25, 0.12, 0.05), roughness=0.4, out=0.018,
             takes=lambda p: p.z < 0.36)
    export(out / "outfit.glb")


if __name__ == "__main__":
    main()
