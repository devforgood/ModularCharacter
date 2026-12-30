"""Build a small rigged test asset and export it in every supported format.

Run inside Blender:
    blender --background --factory-startup --python tests/blender/make_fixture.py -- <out_dir>

The asset is generated, so no third-party model has to be stored in the repository.

Contents:
    Rig   armature with bones Root > Tip and an object-level action named "Walk"
    Body  closed unit cube, material "Skin", skinned to Rig, shape key "Smile"
    Prop  open unit plane rotated 90 degrees about Z, material "Cloth" with a 4x4 texture
    Suit  closed unit cube with two materials: "Jacket" on four faces, "Trim" on two

Rig variants, FBX only: same_rig (a smaller Body on the same rig), helper_bone (an
extra non-deform bone, also saved as .blend), moved_bone (Tip shifted 0.1 in X), renamed_bone (Tip called Head).

described.blend and described_z_up.fbx (Z up, in metres): the same character whose Tip bone
turns and whose shape key moves, with a curve, an empty, an image in a node group of
"Trim", one on a material no object uses, and one nothing uses.

Humanoid rigs, FBX (humanoid_a also GLB): a spine, two arms and two legs with a box
skinned to them, with arms 45 degrees down (humanoid_a, humanoid_a_outfit with a larger
box, humanoid_a_shifted with the box moved sideways so that it cuts into the others, humanoid_a_plain without clavicles), horizontal (humanoid_t), 85 degrees down
(humanoid_down) and one of each (humanoid_uneven). humanoid_a_folded has one more
face: a triangle on three corners of one of the box's quads. humanoid_t_sleeve adds a box skinned
to the left upper arm, with a shape key, and an action on the rig. humanoid_t_pouch adds
a coat of one mesh: a sleeve on the left upper arm, a pouch at the hip that the sleeve cuts
into once the arm is 45 degrees down, and a flap that cuts into the pouch as it is.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector


def principled(material):
    return next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def add_shape_key(obj, name: str):
    """Add a shape key that starts as the basis, at value 0, in every Blender version.

    Blender 5 creates keys at value 1. A key added after it with the default
    from_mix=True would then start with the first key's offsets in it.
    """
    key = obj.shape_key_add(name=name, from_mix=False)
    key.value = 0.0
    return key


def build_scene(out_dir: Path, *, tip_name: str = "Tip", tip_offset_x: float = 0.0,
                body_size: float = 1.0, helper_bone: bool = False) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.mesh.primitive_cube_add(size=body_size, location=(0.0, 0.0, 0.5))
    body = bpy.context.active_object
    body.name = "Body"
    body.data.name = "BodyMesh"
    skin = bpy.data.materials.new("Skin")
    skin.use_nodes = True
    body.data.materials.append(skin)
    body.shape_key_add(name="Basis")
    smile = add_shape_key(body, "Smile")
    smile.data[0].co.z += 0.1

    bpy.ops.mesh.primitive_plane_add(
        size=1.0, location=(2.0, 0.0, 0.0), rotation=(0.0, 0.0, math.pi / 2)
    )
    prop = bpy.context.active_object
    prop.name = "Prop"
    prop.data.name = "PropMesh"
    image = bpy.data.images.new("ClothColor", width=4, height=4)
    image.filepath_raw = str(out_dir / "cloth_color.png")
    image.file_format = "PNG"
    image.save()
    cloth = bpy.data.materials.new("Cloth")
    cloth.use_nodes = True
    texture = cloth.node_tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    cloth.node_tree.links.new(texture.outputs["Color"], principled(cloth).inputs["Base Color"])
    prop.data.materials.append(cloth)

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(-2.0, 0.0, 0.5))
    suit = bpy.context.active_object
    suit.name = "Suit"
    suit.data.name = "SuitMesh"
    for name in ("Jacket", "Trim"):
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        suit.data.materials.append(material)
    # Trim covers the top face and one side face, which share an edge.
    top = max(suit.data.polygons, key=lambda polygon: polygon.normal.z)
    side = max(suit.data.polygons, key=lambda polygon: polygon.normal.x)
    top.material_index = 1
    side.material_index = 1

    armature = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    root = armature.edit_bones.new("Root")
    root.head = (0.0, 0.0, 0.0)
    root.tail = (0.0, 0.0, 0.5)
    tip = armature.edit_bones.new(tip_name)
    tip.head = (tip_offset_x, 0.0, 0.5)
    tip.tail = (tip_offset_x, 0.0, 1.0)
    tip.parent = root
    if helper_bone:
        helper = armature.edit_bones.new("IK_Target")
        helper.head = (0.5, 0.0, 0.0)
        helper.tail = (0.5, 0.0, 0.3)
    bpy.ops.object.mode_set(mode="OBJECT")
    if helper_bone:
        armature.bones["IK_Target"].use_deform = False

    vertex_indices = [vertex.index for vertex in body.data.vertices]
    body.vertex_groups.new(name="Root").add(vertex_indices, 0.5, "REPLACE")
    body.vertex_groups.new(name=tip_name).add(vertex_indices, 0.5, "REPLACE")
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    body.parent = rig

    rig.keyframe_insert("location", frame=1)
    rig.location.x = 1.0
    rig.keyframe_insert("location", frame=10)
    rig.animation_data.action.name = "Walk"
    bpy.context.scene.frame_set(1)


def build_described(out_dir: Path) -> None:
    build_scene(out_dir)
    rig, body = bpy.data.objects["Rig"], bpy.data.objects["Body"]
    tip = rig.pose.bones["Tip"]
    tip.rotation_mode = "XYZ"
    tip.keyframe_insert("rotation_euler", frame=1)
    tip.rotation_euler.x = 0.5
    tip.keyframe_insert("rotation_euler", frame=10)
    rig.pose.bones["Root"].keyframe_insert("scale", frame=1)
    smile = body.data.shape_keys.key_blocks["Smile"]
    smile.value = 0.0
    smile.keyframe_insert("value", frame=1)
    smile.value = 1.0
    smile.keyframe_insert("value", frame=10)
    images = {}
    for name in ("InGroup", "OnUnused", "Loose"):
        images[name] = bpy.data.images.new(name, width=4, height=4)
        images[name].use_fake_user = True
    group = bpy.data.node_groups.new("Pattern", "ShaderNodeTree")
    group.nodes.new("ShaderNodeTexImage").image = images["InGroup"]
    nodes = bpy.data.materials["Trim"].node_tree.nodes
    nodes.new("ShaderNodeGroup").node_tree = group
    unused = bpy.data.materials.new("Unused")
    unused.use_nodes = unused.use_fake_user = True
    unused.node_tree.nodes.new("ShaderNodeTexImage").image = images["OnUnused"]
    line = bpy.data.curves.new("Line", "CURVE")
    line.dimensions = "3D"
    points = line.splines.new("POLY").points
    points.add(1)
    points[0].co, points[1].co = (0.0, 0.0, 0.0, 1.0), (1.0, 2.0, 3.0, 1.0)
    for name, data in (("Line", line), ("Mark", None)):
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, data))
    bpy.context.view_layer.update()


def box_over_every_bone(body, armature) -> None:
    """Replace the mesh by one closed box per deform bone: four corners at the bone's
    head, then four at its tail, in the order of the bones."""
    points, faces = [], []
    for item in (bone for bone in armature.bones if bone.use_deform):
        head, tail = Vector(item.head_local), Vector(item.tail_local)
        side = (tail - head).orthogonal().normalized() * 0.03
        up = (tail - head).normalized().cross(side)
        first = len(points)
        for middle in (head.lerp(tail, 0.1), head.lerp(tail, 0.9)):
            points += [middle + side + up, middle - side + up,
                       middle - side - up, middle + side - up]
        faces += [tuple(first + corner for corner in face) for face in (
            (3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))]
    body.data.clear_geometry()
    body.data.from_pydata([point - body.location for point in points], [], faces)
    body.data.update()
    body.data.uv_layers.new(name="UVMap")


def build_humanoid(*, left_arm: float = 45.0, right_arm: float | None = None,
                   clavicles: bool = True, body_size: float = 0.3, sleeve: bool = False,
                   body_x: float = 0.0, morph: bool = False, band: bool | str = False, cape: bool | str = False,
                   skirt: bool | str = False,
                   centimetres: bool = False, textured: bool = False,
                   texture_dir: Path | None = None, folded: bool = False,
                   all_influences: bool = False,
                   max_influences: int | None = None, every_bone: bool = False,
                   extra_roots: int = 0, helper_root: bool = False, extra_props: int = 0,
                   pouch: bool = False,
                   prop_scale: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> None:
    """A humanoid rig with a box skinned to it. Arm angles are degrees below horizontal.

    Bones are named Bone01, Bone02, ... on purpose: nothing may depend on names.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)
    right_arm = left_arm if right_arm is None else right_arm
    armature = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    counter = [0]
    # centimetres: bones are stored a little over 100 times larger under an armature
    # scaled down to match, as rigs exported in centimetres arrive. World positions
    # then come out of a multiplication and do not sit on round values.
    unit = 100.0437 if centimetres else 1.0
    rig.scale = (1.0 / unit,) * 3

    def bone(head, tail, parent=None):
        counter[0] += 1
        new = armature.edit_bones.new(f"Bone{counter[0]:02d}")
        new.head = tuple(value * unit for value in head)
        new.tail = tuple(value * unit for value in tail)
        new.parent = parent
        return new

    hips = bone((0, 0, 1.0), (0, 0, 1.2))
    spine = bone((0, 0, 1.2), (0, 0, 1.4), hips)
    chest = bone((0, 0, 1.4), (0, 0, 1.5), spine)
    neck = bone((0, 0, 1.5), (0, 0, 1.6), chest)
    bone((0, 0, 1.6), (0, 0, 1.8), neck)
    leg_names = {}
    for side, angle in ((1, left_arm), (-1, right_arm)):
        dx = math.cos(math.radians(angle)) * side
        dz = -math.sin(math.radians(angle))
        shoulder = (0.18 * side, 0, 1.45)
        elbow = (shoulder[0] + 0.28 * dx, 0, shoulder[2] + 0.28 * dz)
        wrist = (elbow[0] + 0.26 * dx, 0, elbow[2] + 0.26 * dz)
        tip = (wrist[0] + 0.08 * dx, 0, wrist[2] + 0.08 * dz)
        parent = bone((0.03 * side, 0, 1.45), shoulder, chest) if clavicles else chest
        upper = bone(shoulder, elbow, parent)
        if side == 1:
            left_upper_arm = upper.name
            chest_name = chest.name
            sleeve_center = (shoulder[0] + 0.14 * dx, 0.0, shoulder[2] + 0.14 * dz)
        fore = bone(elbow, wrist, upper)
        if side == 1:
            left_forearm = fore.name
        bone(wrist, tip, fore)
        thigh = bone((0.1 * side, 0, 1.0), (0.1 * side, 0, 0.55), hips)
        shin = bone((0.1 * side, 0, 0.55), (0.1 * side, 0, 0.1), thigh)
        leg_names[side] = thigh.name, shin.name
        bone((0.1 * side, 0, 0.1), (0.1 * side, -0.15, 0.0), shin)
    props = []  # chains of two bones beside the character, the first ones under no bone of it
    for number in range(extra_roots + extra_props):
        x = 0.8 + 0.3 * number
        low = bone((x, 0, 1.0), (x, 0, 1.2), None if number < extra_roots else hips)
        props.append((x, low.name, bone((x, 0, 1.2), (x, 0, 1.4), low).name))
    if helper_root:  # a root that deforms nothing and has nothing below it
        bone((0, 0.5, 0), (0, 0.5, 0.2)).use_deform = False
    names = [b.name for b in armature.edit_bones]
    # Taken here: an edit bone is freed when edit mode ends and must not be read after.
    torso_names = [hips.name, spine.name, chest.name]
    bpy.ops.object.mode_set(mode="OBJECT")

    bpy.ops.mesh.primitive_cube_add(size=body_size, location=(body_x, 0.0, 1.2))
    body = bpy.context.active_object
    body.name = "Body"
    if every_bone:  # a box along each bone instead of the one across the torso
        box_over_every_bone(body, armature)
    material = bpy.data.materials.new("Skin")
    material.use_nodes = True
    body.data.materials.append(material)
    if textured:  # a packed image FBX can connect, and a generated one behind a node it cannot
        tree = material.node_tree
        for image_name, color, socket in (("Skin Color", (0.8, 0.5, 0.4, 1.0), "Base Color"),
                                          ("SkinGloss", (0.3, 0.3, 0.3, 1.0), "Roughness")):
            image = bpy.data.images.new(image_name, width=4, height=4)
            image.generated_color = color
            if socket == "Base Color":  # stored in the .blend, as an imported FBX texture is
                image.filepath_raw = str(texture_dir / "skin_color.png")
                image.file_format = "PNG"
                image.save()
                image.pack()
                image.filepath_raw = "//missing/skin_color.png"
            texture = tree.nodes.new("ShaderNodeTexImage")
            texture.image = image
            source = texture.outputs["Color"]
            if socket == "Roughness":
                invert = tree.nodes.new("ShaderNodeInvert")
                tree.links.new(source, invert.inputs["Color"])
                source = invert.outputs["Color"]
            tree.links.new(source, principled(material).inputs[socket])
    if folded:  # a triangle lying on three corners of a quad, as real characters have
        mesh = bmesh.new()
        mesh.from_mesh(body.data)
        mesh.faces.ensure_lookup_table()
        quad = mesh.faces[0]
        fold = mesh.faces.new(quad.verts[:3])
        fold.normal_update()
        uv = mesh.loops.layers.uv.active
        for loop, corner in zip(fold.loops, quad.loops, strict=False):  # the same corners
            assert loop.vert == corner.vert
            loop[uv].uv = corner[uv].uv
        mesh.to_mesh(body.data)
        mesh.free()
    if band == "hip":
        body.vertex_groups.new(name=chest_name).add(
            [vertex.index for vertex in body.data.vertices], 1.0, "REPLACE")
    else:
        groups = {name: body.vertex_groups.new(name=name) for name in names}
        deform_bones = [item for item in armature.bones if item.use_deform]

        def distance_to_bone(point, item):
            head, tail = Vector(item.head_local), Vector(item.tail_local)
            segment = tail - head
            factor = max(0.0, min(1.0, (point - head).dot(segment) / segment.length_squared))
            return (point - (head + factor * segment)).length

        for vertex in body.data.vertices:
            if every_bone:  # as a limb is: its near end moves halfway with the bone above
                item = deform_bones[vertex.index // 8]
                near = vertex.index % 8 < 4 and item.parent is not None
                selected = [item.name, item.parent.name] if near else [item.name]
            elif all_influences:
                selected = names
            elif max_influences is not None:
                if not 1 <= max_influences <= len(deform_bones):
                    raise ValueError("max_influences must be between 1 and the deform-bone count")
                world_point = body.matrix_world @ vertex.co
                rig_point = rig.matrix_world.inverted() @ world_point
                selected = [item.name for item in sorted(
                    deform_bones, key=lambda item: distance_to_bone(rig_point, item))[:max_influences]]
            else:
                # Keep the original torso-only fixture stable for pose, deformation,
                # intersection and customization regression tests. The full set of
                # vertex groups still exists, but only these three bones affect it.
                selected = torso_names
            weight = 1.0 / len(selected)
            for name in selected:
                groups[name].add([vertex.index], weight, "REPLACE")
    if morph:  # two shape keys, one of them not at rest, and a second material on one face
        trim = bpy.data.materials.new("Trim")
        trim.use_nodes = True
        body.data.materials.append(trim)
        body.data.polygons[0].material_index = 1
        body.shape_key_add(name="Basis")
        wide = add_shape_key(body, "Wide")
        for point in wide.data:
            if point.co.x > 0:
                point.co.x += 0.05
        tall = add_shape_key(body, "Tall")
        for index, point in enumerate(tall.data):
            if point.co.z > 0:
                point.co.z += 0.02 * (index + 1)
        tall.value = 0.5
    body.modifiers.new("Armature", "ARMATURE").object = rig
    body.parent = rig
    bpy.context.view_layer.update()
    body.matrix_parent_inverse = rig.matrix_world.inverted()  # stay put under a scaled rig

    for number, (x, low, high) in enumerate(props):  # a box along each of these chains
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(x, 0.0, 1.2))
        prop = bpy.context.active_object
        prop.name = f"Prop{number}"
        for vertex in prop.data.vertices:  # the scale is made up for in the vertices
            vertex.co = [value * size / scale for value, size, scale in zip(
                vertex.co, (0.1 + 0.05 * (vertex.co.x > 0), 0.1, 0.36), prop_scale, strict=True)]
        prop.scale = prop_scale
        if prop_scale[0] * prop_scale[1] * prop_scale[2] < 0:
            prop.data.flip_normals()  # so that Blender shows the outside, mirrored as it is
        wood = bpy.data.materials.new(f"Wood{number}")
        wood.use_nodes = True
        prop.data.materials.append(wood)
        for name, top in ((low, False), (high, True)):
            prop.vertex_groups.new(name=name).add(
                [v.index for v in prop.data.vertices if (v.co.z > 0) == top], 1.0, "REPLACE")
        prop.modifiers.new("Armature", "ARMATURE").object = rig
        prop.parent = rig

    if band:  # a box across the left shoulder: its inner half follows the chest.
        # "hip": a box across the body's lower corner instead, all of it following
        # the chest as the body then does, so that lowering the arms changes nothing
        bpy.ops.mesh.primitive_cube_add(
            size=0.2, location=(0.18, 0.0, 1.05 if band == "hip" else 1.45))
        strap = bpy.context.active_object
        strap.name = "Band"
        cloth = bpy.data.materials.new("Strap")
        cloth.use_nodes = True
        strap.data.materials.append(cloth)
        inner = strap.vertex_groups.new(name=chest_name)
        outer = strap.vertex_groups.new(name=left_upper_arm)
        for vertex in strap.data.vertices:
            (outer if vertex.co.x > 0 and band != "hip" else inner).add(
                [vertex.index], 1.0, "REPLACE")
        strap.modifiers.new("Armature", "ARMATURE").object = rig
        strap.parent = rig

    if skirt:  # a tube around both legs, skinned to them, and one surface with the boots
        # "open" leaves out a third of it in front, as a coat does
        around, rows, points, faces = 32, 9, [], []
        for row in range(rows):
            for step in range(around):
                turn = 2 * math.pi * step / around
                points.append((0.3 * math.sin(turn), -0.3 * math.cos(turn), 1.04 - 0.06 * row))
        for row in range(rows - 1):
            for step in range(5, 27) if skirt == "open" else range(around):
                after = (step + 1) % around
                faces.append((row * around + step, row * around + after,
                              (row + 1) * around + after, (row + 1) * around + step))
        weights = [{leg_names[1][0]: min(1.0, max(0.0, 0.5 + 6 * x)),
                    leg_names[-1][0]: min(1.0, max(0.0, 0.5 - 6 * x))} for x, _, _ in points]
        for side in (1, -1):
            start = len(points)
            for z in (0.5, 0.2):
                for step in range(8):
                    turn = 2 * math.pi * step / 8
                    points.append((0.1 * side + 0.06 * math.sin(turn), -0.06 * math.cos(turn), z))
                    weights.append({leg_names[side][1]: 1.0})
            faces += [(start + step, start + (step + 1) % 8, start + 8 + (step + 1) % 8,
                       start + 8 + step) for step in range(8)]
            hem = (rows - 1) * around + (8 if side == 1 else 24)  # fused at the side
            top = start + (2 if side == 1 else 6)
            faces.append((hem, hem + 1, top, top - 1))
        data = bpy.data.meshes.new("SkirtMesh")
        data.from_pydata(points, [], faces)
        dress = bpy.data.objects.new("Skirt", data)
        bpy.context.scene.collection.objects.link(dress)
        cloth = bpy.data.materials.new("SkirtCloth")
        cloth.use_nodes = True
        data.materials.append(cloth)
        data.uv_layers.new()
        for index, vertex in enumerate(weights):
            for name, value in vertex.items():
                if value > 0:
                    group = dress.vertex_groups.get(name) or dress.vertex_groups.new(name=name)
                    group.add([index], value, "REPLACE")
        if skirt == "open":  # the points in front that no face uses
            work = bmesh.new()
            work.from_mesh(data)
            bmesh.ops.delete(work, geom=[v for v in work.verts if not v.link_faces],
                             context="VERTS")
            work.to_mesh(data)
            work.free()
        dress.modifiers.new("Armature", "ARMATURE").object = rig
        dress.parent = rig

    if cape:  # a sheet behind the body whose lower left corner follows the forearm
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=12, size=1.0,
                                        location=(0.0, 0.2, 0.9), rotation=(math.pi / 2, 0, 0))
        sheet = bpy.context.active_object
        sheet.name = "Cape"
        bpy.ops.object.transform_apply(location=True, rotation=True)
        cloth = bpy.data.materials.new("CapeCloth")
        cloth.use_nodes = True
        sheet.data.materials.append(cloth)
        if cape == "wide":  # hangs clear of the body: above the hips it follows the chest,
            back = sheet.vertex_groups.new(name=chest_name)  # below them the hips
            low = sheet.vertex_groups.new(name="Bone01")
            for vertex in sheet.data.vertices:
                vertex.co.y += 0.15
                (back if vertex.co.z > 1.0 else low).add([vertex.index], 1.0, "REPLACE")
        else:
            back = sheet.vertex_groups.new(name=chest_name)
        wrong = sheet.vertex_groups.new(name=left_forearm)
        for vertex in sheet.data.vertices if cape != "wide" else ():
            caught = vertex.co.x > 0.2 and vertex.co.z < 0.7
            back.add([vertex.index], 0.4 if caught else 1.0, "REPLACE")
            if caught:
                wrong.add([vertex.index], 0.6, "REPLACE")
        sheet.modifiers.new("Armature", "ARMATURE").object = rig
        sheet.parent = rig
        bpy.context.view_layer.update()
        sheet.matrix_parent_inverse = rig.matrix_world.inverted()

    if pouch:
        coat_mesh = bmesh.new()
        belongs = {left_upper_arm: [], "Bone02": []}
        for owner, middle, size in ((left_upper_arm, (0.38, 0.0, 1.45), (0.3, 0.08, 0.08)),
                                    ("Bone02", (0.4, 0.0, 1.22), (0.1, 0.1, 0.1)),
                                    ("Bone02", (0.4, 0.075, 1.22), (0.06, 0.06, 0.06))):
            place = Matrix.Translation(middle) @ Matrix.Diagonal((*size, 1.0))
            start = len(coat_mesh.verts)
            made = bmesh.ops.create_cube(coat_mesh, size=1.0, matrix=place)["verts"]
            belongs[owner] += range(start, start + len(made))
        data = bpy.data.meshes.new("CoatMesh")
        coat_mesh.to_mesh(data)
        coat_mesh.free()
        coat = bpy.data.objects.new("Coat", data)
        bpy.context.scene.collection.objects.link(coat)
        cloth = bpy.data.materials.new("CoatCloth")
        cloth.use_nodes = True
        data.materials.append(cloth)
        data.uv_layers.new()
        for owner, indices in belongs.items():
            coat.vertex_groups.new(name=owner).add(indices, 1.0, "REPLACE")
        coat.modifiers.new("Armature", "ARMATURE").object = rig
        coat.parent = rig

    if sleeve:  # a box that follows the left upper arm only, with shape keys and animation
        bpy.ops.mesh.primitive_cube_add(size=0.1, location=sleeve_center)
        cuff = bpy.context.active_object
        cuff.name = "Sleeve"
        cloth = bpy.data.materials.new("Cloth")
        cloth.use_nodes = True
        cuff.data.materials.append(cloth)
        cuff.vertex_groups.new(name=left_upper_arm).add(
            [vertex.index for vertex in cuff.data.vertices], 1.0, "REPLACE")
        cuff.shape_key_add(name="Basis")
        bulge = add_shape_key(cuff, "Bulge")
        for point in bulge.data:
            point.co.y *= 2.0
        longer = add_shape_key(cuff, "Long")  # along the arm when the arm is level
        for point in longer.data:
            if point.co.x > 0:
                point.co.x += 0.03
        cuff.modifiers.new("Armature", "ARMATURE").object = rig
        cuff.parent = rig
        rig.keyframe_insert("location", frame=1)
        rig.location.x = 1.0
        rig.keyframe_insert("location", frame=10)
        bpy.context.scene.frame_set(1)


def main() -> None:
    out_dir = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    build_scene(out_dir)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "fixture.blend"))
    bpy.ops.export_scene.fbx(filepath=str(out_dir / "fixture.fbx"), add_leaf_bones=False)
    bpy.ops.export_scene.gltf(filepath=str(out_dir / "fixture.glb"), export_format="GLB")
    bpy.ops.wm.obj_export(filepath=str(out_dir / "fixture.obj"))

    # The same character with one thing changed about its rig, for skeleton fingerprints.
    variants = {
        "same_rig": {"body_size": 0.8},
        "helper_bone": {"helper_bone": True},
        "moved_bone": {"tip_offset_x": 0.1},
        "renamed_bone": {"tip_name": "Head"},
    }
    for name, options in variants.items():
        build_scene(out_dir, **options)
        bpy.ops.export_scene.fbx(filepath=str(out_dir / f"{name}.fbx"), add_leaf_bones=False)
        if name == "helper_bone":  # FBX cannot carry the deform flag; a .blend can
            bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{name}.blend"))

    build_described(out_dir)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "described.blend"))
    bpy.ops.export_scene.fbx(filepath=str(out_dir / "described_z_up.fbx"), add_leaf_bones=False,
                             axis_up="Z", axis_forward="Y", apply_scale_options="FBX_SCALE_UNITS")

    # Humanoid rigs in different rest poses, for pose classification.
    humanoids = {
        "humanoid_a": {"left_arm": 45.0},
        "humanoid_a_outfit": {"left_arm": 45.0, "body_size": 0.4},
        "humanoid_a_shifted": {"left_arm": 45.0, "body_x": 0.1},
        "humanoid_a_morph": {"left_arm": 45.0, "sleeve": True, "morph": True},
        "humanoid_a_morph_many_influences": {
            "left_arm": 45.0, "sleeve": True, "morph": True, "all_influences": True},
        "humanoid_a_all_influences": {"left_arm": 45.0, "all_influences": True},
        "humanoid_a_every_bone": {"left_arm": 45.0, "every_bone": True},
        "humanoid_a_two_roots": {"left_arm": 45.0, "extra_roots": 1},
        "humanoid_a_mirrored_prop": {
            "left_arm": 45.0, "extra_props": 1, "prop_scale": (-1.0, 1.0, 1.0)},
        "humanoid_a_unreal_eight_influences": {"left_arm": 45.0, "max_influences": 8},
        "humanoid_a_band": {"left_arm": 45.0, "band": True},
        "humanoid_a_cm": {"left_arm": 45.0, "centimetres": True},
        "humanoid_a_folded": {"left_arm": 45.0, "folded": True},
        "humanoid_t": {"left_arm": 0.0},
        "humanoid_t_pouch": {"left_arm": 0.0, "pouch": True},
        "humanoid_t_sleeve": {"left_arm": 0.0, "sleeve": True},
        "humanoid_t_sleeve_deforming": {
            "left_arm": 0.0, "sleeve": True, "body_size": 0.6, "max_influences": 3},
        "humanoid_t_band": {"left_arm": 0.0, "band": True, "body_size": 0.6, "max_influences": 3},
        "humanoid_t_hip_band": {"left_arm": 0.0, "band": "hip"},
        "humanoid_t_cape": {"left_arm": 0.0, "cape": True},
        "humanoid_t_cape_wide": {"left_arm": 0.0, "cape": "wide", "centimetres": True, "body_size": 0.6, "max_influences": 3},
        "humanoid_t_skirt": {"left_arm": 0.0, "skirt": True},
        "humanoid_a_coat": {"left_arm": 45.0, "skirt": "open"},
        "humanoid_down": {"left_arm": 85.0},
        "humanoid_uneven": {"left_arm": 45.0, "right_arm": 0.0},
        "humanoid_a_plain": {"left_arm": 45.0, "clavicles": False},
    }
    for name, options in humanoids.items():
        build_humanoid(**options)
        bpy.ops.export_scene.fbx(filepath=str(out_dir / f"{name}.fbx"), add_leaf_bones=False)
    build_humanoid(left_arm=45.0)
    bpy.ops.export_scene.gltf(filepath=str(out_dir / "humanoid_a.glb"), export_format="GLB")
    build_humanoid(left_arm=45.0, sleeve=True, morph=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "humanoid_a_morph.blend"))
    build_humanoid(left_arm=45.0, textured=True, texture_dir=out_dir)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "humanoid_a_tex.blend"))


if __name__ == "__main__":
    main()
