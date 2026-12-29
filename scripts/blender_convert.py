"""Blender background-mode conversion of a garment to another skeleton.

Normally started by `python -m modularcharacter convert`; see docs/CONVERTIBLE.md.

Reads the garment's part file and the part file of a reference body on the target
skeleton, scales and places a copy of the garment as the job says, gives every vertex
the skin weights of the nearest place on the body's surface, binds it to the target
skeleton, and writes it. The written file is read again, compared with the garment as it
was, and moved on the skeleton. Neither input file is written to. Decides nothing: what
fails and what is reviewed is judged by modularcharacter.core.conversion.record.

With `output` null in the job nothing is written but the measurements (`--check`).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix

# Blender's bundled Python does not have this repository installed; the extractor
# describes a part, and a converted one is described the same way.
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "src"), str(Path(__file__).parent)]

from blender_extract import (  # noqa: E402
    armature_of,
    describe_geometry,
    describe_rig,
    describe_transform,
    export_part,
)
from modularcharacter.adapters.blender.crossing import (  # noqa: E402
    Solid,
    measure_crossings,
    rest_positions,
)
from modularcharacter.adapters.blender.keep import snapshot  # noqa: E402
from modularcharacter.adapters.blender.open_edges import open_edge_vertices  # noqa: E402
from modularcharacter.adapters.blender.posing import (  # noqa: E402
    compound_pose_tests,
    edges_of,
    pose_tests,
    rest_again,
    weight_symmetries,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    load_part_file,
    only_bone,
    reset_to_empty_scene,
    shape_key_details,
    world_matrix,
)
from modularcharacter.adapters.blender.weight_storage import StoredWeights  # noqa: E402
from modularcharacter.adapters.blender.weight_transfer import (  # noqa: E402
    blend,
    nearest_places,
    on_rim,
    rigid_pieces,
    spread,
)
from modularcharacter.core.conversion.record import limb_change  # noqa: E402
from modularcharacter.core.inspection.topology import weld_by_position  # noqa: E402
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    bind_pose_fingerprint,
    deform_rest_matrices,
    skeleton_problems,
    structural_fingerprint,
)

# How far a vertex or an offset of a shape key read back may be from where it was put, in
# shares of the target's height, and how far the direction of a normal may be off.
POSITION_SHARE = 1e-5
NORMAL_TOLERANCE = 1e-3
# Blender keeps a custom normal as two cosines in 16 bits, which near an angle of 0 cannot
# say it closer than this, in radians. Only for normals this script had to turn.
STORED_NORMAL = (1 / 32767) ** 0.5 * 1.01
# In the review file, the vertices of a piece that bends now, those whose limb changed,
# and those of bones the target does not have.
CHANGE_ATTRIBUTE = "changes"
CHANGE_COLOURS = {"rigid_pieces_bend": (0.0, 0.3, 1.0, 1.0),
                  "limb_against_trunk": (1.0, 0.8, 0.0, 1.0),
                  "arm_against_leg": (1.0, 0.0, 1.0, 1.0),
                  "opposite_side": (1.0, 0.0, 0.0, 1.0),
                  "dropped_bones": (0.0, 0.7, 0.2, 1.0)}


class Refused(Exception):
    """A precondition does not hold; nothing is converted."""


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def skeleton_of(armature) -> dict:
    bones, world = armature_bones(armature), world_matrix(armature)
    return {"skeleton_fingerprint": structural_fingerprint(bones),
            "bind_pose_fingerprint": bind_pose_fingerprint(bones, world),
            "rest_matrices": deform_rest_matrices(bones, world)}


def load_skinned(path: Path, whose: str, skeleton: dict) -> tuple:
    """The mesh and the armature of a part file, when its skeleton is the recorded one."""
    added = load_part_file(path)
    meshes = [obj for obj in added if obj.type == "MESH"]
    armatures = [obj for obj in added if obj.type == "ARMATURE"]
    if len(meshes) != 1 or len(armatures) != 1 or len(added) != 2:
        raise Refused(f"The part file of the {whose} holds {len(meshes)} meshes and "
                      f"{len(armatures)} armatures among {len(added)} objects, not one of each.")
    mesh, armature = meshes[0], armatures[0]
    if armature_of(mesh) != armature:
        raise Refused(f"The mesh in the part file of the {whose} is not deformed by the "
                      "armature in it.")
    if problems := skeleton_problems(skeleton_of(armature), **skeleton):
        raise Refused(f"The armature in the part file of the {whose} is not the skeleton its "
                      "record names: " + "; ".join(problems) + ".")
    return mesh, armature


def weight_table(obj, armature) -> tuple[numpy.ndarray, list[str]]:
    """The weights of a mesh on the deform bones that carry any: (vertices, bones), as
    they are, and the bones' names."""
    deform = {bone.name for bone in armature.data.bones if bone.use_deform}
    names = {group.index: group.name for group in obj.vertex_groups if group.name in deform}
    used = sorted({names[g.group] for vertex in obj.data.vertices for g in vertex.groups
                   if g.group in names and g.weight > 0})
    column = {name: index for index, name in enumerate(used)}
    table = numpy.zeros((len(obj.data.vertices), len(used)))
    for vertex in obj.data.vertices:
        for g in vertex.groups:
            if g.group in names and g.weight > 0:
                table[vertex.index, column[names[g.group]]] = g.weight
    return table, used


def summing_to_one(table: numpy.ndarray) -> numpy.ndarray:
    total = table.sum(axis=1, keepdims=True)
    return table / numpy.where(total > 0, total, 1.0)


def corner_normals(obj) -> numpy.ndarray:
    """Unit corner normals in the scene (corners, 3)."""
    mesh = obj.data
    flat = numpy.empty(len(mesh.loops) * 3)
    mesh.corner_normals.foreach_get("vector", flat)
    return directions(flat.reshape(-1, 3), numpy.array(obj.matrix_world)[:3, :3])


def directions(normals: numpy.ndarray, linear: numpy.ndarray) -> numpy.ndarray:
    turned = normals @ numpy.linalg.inv(linear)
    length = numpy.linalg.norm(turned, axis=1, keepdims=True)
    return turned / numpy.where(length > 0, length, 1.0)


def key_positions(obj) -> dict[str, numpy.ndarray]:
    """Every shape key's vertex positions in the scene."""
    found = {}
    world = numpy.array(obj.matrix_world)
    for key in obj.data.shape_keys.key_blocks if obj.data.shape_keys else []:
        flat = numpy.empty(len(key.data) * 3)
        key.data.foreach_get("co", flat)
        found[key.name] = flat.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    return found


def kept_apart(taken: dict[str, str], name: str) -> dict[str, str]:
    """The hashes that must stay the same: every attribute but the positions and the way
    custom normals are stored, which are compared by themselves, and the materials."""
    return {kind: value for kind, value in taken.items() if kind.endswith(f" {name}")
            and (kind.startswith("materials ") or (
                kind.startswith("attribute ") and not kind.startswith(
                    ("attribute position of", "attribute custom_normal of"))))}


def fitted_matrices(garment, own, fit: dict, tolerance: float) -> numpy.ndarray:
    """For every vertex the matrix (3 rows of 4) that brings it, once scaled and in place, to
    the target's joints: those of the segments of its bones, by the author's weights.
    Vertices at one place get one matrix, or a seam would open between them."""
    author, names = weight_table(garment, own)
    segments = list(fit["segments"])
    column = {name: index for index, name in enumerate(segments)}
    shares = numpy.zeros((len(author), len(segments)))
    for index, bone in enumerate(names):
        shares[:, column[fit["bones"][bone]]] += author[:, index]
    if (loose := int((shares.sum(axis=1) <= 0).sum())):
        raise Refused(f"{loose} vertices of the garment follow no deform bone, so nothing says "
                      "with which limb they go when limbs are fitted.")
    places = numpy.array(weld_by_position(rest_positions(garment).tolist(), tolerance))
    together = numpy.zeros((places.max() + 1, len(segments)))
    numpy.add.at(together, places, summing_to_one(shares))
    each = numpy.array([fit["segments"][name]["matrix"] for name in segments])
    matrices = numpy.einsum("vs,srk->vrk", summing_to_one(together)[places], each)
    if not (numpy.linalg.det(matrices[:, :, :3]) > 0).all():
        raise Refused("Fitting the limbs would turn a part of the garment inside out.")
    return matrices


def moved_by(points: numpy.ndarray, matrices: numpy.ndarray | None) -> numpy.ndarray:
    """Every vertex' place moved by its own matrix."""
    if matrices is None:
        return points
    return numpy.einsum("vrk,vk->vr", matrices[:, :, :3], points) + matrices[:, :, 3]


def edges_moved(edges: list, before: numpy.ndarray, after: numpy.ndarray,
                tolerance: float) -> list | None:
    """Edges recorded by the places of their ends, where the vertices there went. None when
    one is not of this mesh."""
    if not edges:
        return []
    ends = numpy.array(edges).reshape(-1, 3)
    near = [int(numpy.linalg.norm(before - end, axis=1).argmin()) for end in ends]
    if numpy.linalg.norm(before[near] - ends, axis=1).max() > tolerance:
        return None
    return numpy.round(after[near], 6).reshape(-1, 6).tolist()


def move_to(garment, armature, scale: float, offset,
            matrices: numpy.ndarray | None = None) -> tuple[bool, numpy.ndarray]:
    """Put the scale and the place into the mesh data, bound to `armature`, with nothing
    left in the object's own transform, and move every vertex by its matrix when `matrices`
    are given. Returns whether normals had to be written, and what the file has to hold."""
    wanted = corner_normals(garment)
    if matrices is not None:
        corners = numpy.empty(len(garment.data.loops), dtype=numpy.int64)
        garment.data.loops.foreach_get("vertex_index", corners)
        inverse = numpy.linalg.inv(matrices[:, :, :3])[corners]
        wanted = numpy.einsum("cr,crk->ck", wanted, inverse)
        wanted /= numpy.maximum(numpy.linalg.norm(wanted, axis=1, keepdims=True), 1e-12)
    world = numpy.array(garment.matrix_world)
    moved = numpy.diag([scale, scale, scale, 1.0])
    moved[:3, 3] = offset
    matrix = numpy.linalg.inv(numpy.array(armature.matrix_world)) @ moved @ world

    garment.animation_data_clear()
    for constraint in list(garment.constraints):
        garment.constraints.remove(constraint)
    garment.delta_location, garment.delta_scale = (0, 0, 0), (1, 1, 1)
    garment.delta_rotation_euler, garment.delta_rotation_quaternion = (0, 0, 0), (1, 0, 0, 0)
    garment.parent_type, garment.parent_bone = "OBJECT", ""
    garment.parent = armature
    garment.matrix_parent_inverse = Matrix.Identity(4)
    garment.matrix_basis = Matrix.Identity(4)
    garment.data.transform(Matrix(matrix.tolist()), shape_keys=True)
    if matrices is not None:
        world = numpy.array(armature.matrix_world)
        back = numpy.linalg.inv(world)
        keys = garment.data.shape_keys.key_blocks if garment.data.shape_keys else []
        for points in (garment.data.vertices, *(key.data for key in keys)):
            flat = numpy.empty(len(points) * 3)
            points.foreach_get("co", flat)
            here = moved_by(flat.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3], matrices)
            points.foreach_set("co", (here @ back[:3, :3].T + back[:3, 3]).ravel())
    garment.data.update()
    bpy.context.view_layer.update()
    # Where the author wrote no normals they are those of the shape, also of the new one.
    if matrices is not None and not garment.data.has_custom_normals:
        return False, corner_normals(garment)
    # A turn and one scale leave normals as they were. An object that was squashed does
    # not: what its shading was is then written as custom normals.
    if numpy.abs(corner_normals(garment) - wanted).max(initial=0.0) <= NORMAL_TOLERANCE:
        return False, wanted
    local = wanted @ numpy.array(armature.matrix_world)[:3, :3]
    local /= numpy.maximum(numpy.linalg.norm(local, axis=1, keepdims=True), 1e-12)
    garment.data.normals_split_custom_set(local.tolist())
    if matrices is None:
        return True, wanted
    held = corner_normals(garment)
    if (off := float(numpy.linalg.norm(held - wanted, axis=1).max())) > STORED_NORMAL:
        raise RuntimeError(f"Blender kept a normal of the fitted garment {off:g} off.")
    return True, held


def give_weights(garment, armature, bone_names: set[str], weights, names: list[str]) -> None:
    """Replace every bone's vertex group by the transferred weights."""
    for group in [group for group in garment.vertex_groups if group.name in bone_names]:
        garment.vertex_groups.remove(group)
    used = sorted({names[index] for index in weights.bones[weights.values > 0].tolist()})
    groups = {name: garment.vertex_groups.new(name=name) for name in used}
    for vertex in range(len(weights.values)):
        for bone, value in zip(weights.bones[vertex], weights.values[vertex], strict=True):
            if value > 0:
                groups[names[bone]].add([vertex], float(value), "REPLACE")
    bound = False
    for modifier in list(garment.modifiers):
        if modifier.type == "ARMATURE":
            if bound:
                garment.modifiers.remove(modifier)
                continue
            modifier.object, modifier.use_vertex_groups, bound = armature, True, True


def limb_agreement(before: numpy.ndarray, before_names: list[str], after: numpy.ndarray,
                   after_names: list[str], source: dict, target: dict
                   ) -> tuple[dict, dict[str, numpy.ndarray]]:
    """By vertex, the limb the author gave most weight to against the one it has now.
    Also which vertices changed, by the kind of change."""
    limbs = ["trunk", "left_arm", "right_arm", "left_leg", "right_leg"]

    def strongest(table, names, belongs):
        sums = numpy.stack([table[:, [i for i, name in enumerate(names)
                                      if belongs.get(name) == limb]].sum(axis=1)
                            for limb in limbs], axis=1)
        return sums.argmax(axis=1)

    pairs = numpy.stack([strongest(before, before_names, source),
                         strongest(after, after_names, target)], axis=1)
    found, counts = numpy.unique(pairs, axis=0, return_counts=True)
    changed = {"opposite_side": 0, "arm_against_leg": 0, "limb_against_trunk": 0}
    marked = {kind: numpy.zeros(len(pairs), dtype=bool) for kind in changed}
    moved = []
    for (old, new), count in zip(found.tolist(), counts.tolist(), strict=True):
        if kind := limb_change(limbs[old], limbs[new]):
            changed[kind] += count
            marked[kind] |= (pairs == (old, new)).all(axis=1)
            moved.append({"from": limbs[old], "to": limbs[new], "vertices": count})
    return {"vertex_count": len(pairs), "changed": changed,
            "moves": sorted(moved, key=lambda move: -move["vertices"])}, marked


def corresponding(before: numpy.ndarray, before_names: list[str], after: numpy.ndarray,
                  after_names: list[str], mapping: dict) -> dict:
    """By vertex, how much of the weight now lies where the author's lies through the
    mapping: 1 when every bone has what the bones that answer to it had, 0 when none has."""
    moved = numpy.zeros_like(after)
    column = {name: index for index, name in enumerate(after_names)}
    for index, name in enumerate(before_names):
        if (other := mapping[name]) in column:
            moved[:, column[other]] += before[:, index]
    same = numpy.minimum(moved, after).sum(axis=1)
    return {"mean_share": round(float(same.mean()), 6),
            "vertices_below_half": int((same < 0.5).sum())}


def dense(weights, columns: int) -> numpy.ndarray:
    table = numpy.zeros((len(weights.values), columns))
    numpy.add.at(table, (numpy.arange(len(table))[:, None], weights.bones), weights.values)
    return table


def body_area_under(solid: Solid, low: float, high: float) -> float:
    if not solid.triangles:
        return 0.0
    middles = solid.points[numpy.array(solid.triangles)].mean(axis=1)[:, 2]
    return float(numpy.array(solid.areas())[(middles >= low) & (middles <= high)].sum())


def measure(garment, own, body, armature, job: dict, points: numpy.ndarray) -> tuple:
    """Find the nearest place on the body for every vertex at `points`, blend its weights
    and say what can be said of the result. Returns the measurements, the weights with
    the names of their bones, and what is worth showing: every vertex' distance and which
    ones changed limb or belong to a piece that now bends."""
    settings, height = job["settings"], job["target_height"]
    tolerance = job["weld_tolerance"]
    solid = Solid(body)
    if not solid.triangles or not len(points):
        raise Refused("The garment or the body has no faces.")
    match = nearest_places(points, solid)
    body_table, names = weight_table(body, armature)
    weights = blend(summing_to_one(body_table), solid.triangles, match,
                    settings["max_influences"], settings["min_weight"])
    author, author_names = weight_table(garment, own)
    after = dense(weights, len(names))
    mapping = job["mapping"]
    if mapping is not None and (unsaid := [name for name in author_names
                                           if name not in mapping]):
        raise Refused("The mapping file does not say what becomes of these bones, which carry "
                      "weight in the garment: " + ", ".join(unsaid) + ".")
    dropped = [index for index, name in enumerate(author_names)
               if mapping is not None and mapping[name] is None]
    distances = match.distances / height
    distance = spread(distances, match.inside, settings["distance_marks"])
    far = distances > settings["distance_marks"][1]
    main = after[far].argmax(axis=1)
    by_bone = {names[index]: int(count) for index, count
               in zip(*numpy.unique(main, return_counts=True), strict=True)}
    distance["far_bones"] = dict(sorted(by_bone.items(), key=lambda item: (-item[1], item[0])))
    body_welded = numpy.array(weld_by_position(solid.points.tolist(), tolerance))
    rim = on_rim(match, solid.triangles, body_welded,
                 open_edge_vertices(body, solid.points, tolerance))
    own_welded = numpy.array(weld_by_position(rest_positions(garment).tolist(), tolerance))
    worn = Solid(garment, points)
    before = summing_to_one(author)
    histogram = numpy.unique(weights.counts, return_counts=True)
    lost = weights.over > 0
    limbs, marked = limb_agreement(author, author_names, after, names,
                                   job["source_limbs"], job["target_limbs"])
    pieces, marked["rigid_pieces_bend"] = rigid_pieces(before, weights, edges_of(garment),
                                                       own_welded)
    marked["dropped_bones"] = (author[:, dropped] > 0).any(axis=1)
    if mapping is not None:
        limbs["corresponding"] = corresponding(before, author_names, after, names, mapping)
    measured = {
        "transfer_distance": distance,
        "body_under_garment": {
            "on_rim_count": int(rim.sum()),
            "on_rim_share": round(float(rim.mean()), 6),
            "body_area": round(body_area_under(solid, points[:, 2].min(),
                                               points[:, 2].max()), 9),
            "garment_area": round(sum(worn.areas()), 9)},
        "influences": {
            "largest": int(weights.counts.max()),
            "counts": {str(number): int(count) for number, count
                       in zip(*histogram, strict=True)},
            "vertices_cut": int(lost.sum()),
            "largest_weight_cut": round(float(weights.over.max()), 6)},
        "small_weights": {"dropped": weights.small_count,
                          "largest_sum_dropped": round(float(weights.small.max()), 6)},
        "unweighted_vertices": int((weights.values.sum(axis=1) <= 0).sum()),
        "author_bones": [
            {"bone": name, "vertices": int((author[:, index] > 0).sum()),
             "weight": round(float(author[:, index].sum()), 6),
             "target": name if mapping is None else mapping[name]}
            for index, name in enumerate(author_names)],
        "dropped_bones": [
            {"bone": author_names[index], "vertices": int((author[:, index] > 0).sum()),
             "weight": round(float(author[:, index].sum()), 6)} for index in dropped],
        "one_bone_share": round(float((before.max(axis=1) >= 0.999).mean()), 6),
        "limb_agreement": limbs,
        "rigid_pieces": pieces,
        "other_modifiers": [f"{modifier.name} ({modifier.type.lower()})"
                            for modifier in garment.modifiers if modifier.type != "ARMATURE"],
        "weight_symmetry": {"author": weight_symmetries(own, [garment])},
    }
    return measured, weights, names, {"distances": distances, "marked": marked}


def distance_colour(distance: float, near: float, far: float) -> tuple:
    """White on the body, yellow at the inner mark, red beyond the outer one."""
    if distance > far:
        return 1.0, 0.0, 0.0, 1.0
    if distance <= near:
        return 1.0, 1.0, 1.0 - (distance / near if near > 0 else 1.0), 1.0
    return 1.0, 1.0 - 0.6 * (distance - near) / (far - near), 0.0, 1.0


def write_review(path: Path, garment, body, armature, shown: dict, job: dict) -> None:
    """The garment on the body, both on the skeleton so that it can be posed, and beside
    them the garment coloured by how far it lay from the body, with a second colour
    attribute for what changed limb or bends now."""
    near, far = job["settings"]["distance_marks"]
    marked = bpy.data.meshes.new("transfer_distance")
    aside = numpy.array([job["target_height"], 0.0, 0.0])
    marked.from_pydata([tuple(point) for point in rest_positions(garment) + aside], [],
                       [tuple(polygon.vertices) for polygon in garment.data.polygons])
    marked.update()
    attribute = marked.color_attributes.new("transfer_distance", "FLOAT_COLOR", "POINT")
    for item, distance in zip(attribute.data, shown["distances"], strict=True):
        item.color = distance_colour(float(distance), near, far)
    marked.color_attributes.active_color = attribute
    marked.color_attributes.render_color_index = 0
    marked["marks_share_of_height"] = [near, far]
    colours = numpy.ones((len(marked.vertices), 4), dtype=numpy.float32)
    for kind, colour in CHANGE_COLOURS.items():     # the ones named last cover the others
        colours[shown["marked"][kind]] = colour
        marked[f"{kind}_colour"] = list(colour)
    changes = marked.color_attributes.new(CHANGE_ATTRIBUTE, "FLOAT_COLOR", "POINT")
    changes.data.foreach_set("color", colours.ravel())
    marked.color_attributes.active_color = marked.color_attributes["transfer_distance"]
    scene = bpy.data.scenes.new("Review")
    for obj in (armature, body, garment, bpy.data.objects.new("transfer_distance", marked)):
        scene.collection.objects.link(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.data.libraries.write(str(path), {scene}, fake_user=True)
    bpy.data.scenes.remove(scene)


def compare(garment, armature, expected: dict, job: dict) -> dict:
    """How the garment read from the written file differs from what it should be."""
    height, problems = job["target_height"], []
    allowed = POSITION_SHARE * height
    points = rest_positions(garment)
    if points.shape != expected["points"].shape:
        problems.append(f"{len(points)} vertices instead of {len(expected['points'])}")
        return {"problems": problems, "checked": ["vertex count"], "largest_offset": None}
    off = float(numpy.linalg.norm(points - expected["points"], axis=1).max())
    if not off <= allowed:
        problems.append(f"a vertex is {off:g} units from where it was put")
    normals = corner_normals(garment)
    if normals.shape != expected["normals"].shape:
        problems.append("the faces have other corners")
    elif (turned := numpy.abs(normals - expected["normals"]).max(initial=0.0)) > NORMAL_TOLERANCE:
        problems.append(f"a normal is off by {turned:g}")
    keys = key_positions(garment)
    if list(keys) != list(expected["keys"]):
        problems.append("the shape keys are others")
    else:
        for name, wanted in expected["keys"].items():
            if not numpy.linalg.norm(keys[name] - wanted, axis=1).max() <= allowed:
                problems.append(f"the shape key {name} moves other vertices")
    found = kept_apart(snapshot(), garment.name)
    changed = sorted(kind for kind in expected["attributes"].keys() | found.keys()
                     if expected["attributes"].get(kind) != found.get(kind)
                     and not (expected["wrote_normals"] and "sharp_edge" in kind))
    problems += [f"{kind.removesuffix(f' of {garment.name}')} changed" for kind in changed]
    return {"problems": problems, "largest_offset": round(off, 9),
            "checked": ["vertices", "faces", "normals", "shape keys",
                        *sorted(kind.split(" ")[1] for kind in expected["attributes"]
                                if kind.startswith("attribute ")), "materials"]}


def weights_read(garment, armature, weights, names: list[str]) -> dict:
    """The weights in the file against the ones that were written."""
    deform = {bone.name for bone in armature.data.bones if bone.use_deform}
    every = {bone.name for bone in armature.data.bones}
    group_names = {group.index: group.name for group in garment.vertex_groups}
    unweighted, sum_error, difference, other = 0, 0.0, 0.0, set()
    for vertex in garment.data.vertices:
        found = {group_names[g.group]: g.weight for g in vertex.groups
                 if group_names[g.group] in every and g.weight > 0}
        other |= found.keys() - deform
        if not found:
            unweighted += 1
        else:
            sum_error = max(sum_error, abs(sum(found.values()) - 1.0))
        wanted = {names[bone]: value for bone, value in zip(
            weights.bones[vertex.index], weights.values[vertex.index], strict=True) if value > 0}
        difference = max([difference, *(abs(found.get(name, 0.0) - wanted.get(name, 0.0))
                                        for name in found.keys() | wanted.keys())])
    return {"unweighted_vertices": unweighted, "max_sum_error": float(sum_error),
            "max_difference": float(difference), "on_other_bones": sorted(other)}


def describe(garment, armature, job: dict) -> dict:
    """The converted part as the extractor describes one."""
    part_id = job["part_id"]
    return {
        "part_id": part_id,
        "extraction": job["extraction"],
        "file": {"name": Path(job["output"]).name, "format": "blend"},
        "geometry": describe_geometry(garment, job["weld_tolerance"],
                                      job["tiny_island_polygons"], job["cut_edges"]),
        "transform": describe_transform(garment),
        "uv_layers": [layer.name for layer in garment.data.uv_layers],
        "vertex_groups": [group.name for group in garment.vertex_groups],
        "shape_keys": ([key.name for key in garment.data.shape_keys.key_blocks]
                       if garment.data.shape_keys else []),
        "shape_key_details": shape_key_details(garment),
        "materials": [slot.material.name for slot in garment.material_slots if slot.material],
        "rig": describe_rig(garment),
    }


def author_trial(garment, own, limits: dict) -> dict:
    """The garment as its author made it, on its own skeleton, through the same bends and
    poses as the converted one: what its figures are to be compared with."""
    rest_again(own)
    stored = {garment.name: StoredWeights(garment, own)}
    settings = (limits["max_pose_edge_stretch"], limits["tear"])
    return {"mesh": garment.name,
            "bend": pose_tests(own, [garment], limits["bend_degrees"], *settings, stored),
            "compound_poses": compound_pose_tests(own, [garment], [], *settings, [], stored)}


def convert(job: dict) -> dict:
    reset_to_empty_scene()
    garment, own = load_skinned(Path(job["garment"]), "garment", job["source_skeleton"])
    name, scale, offset = garment.name, job["scale"], numpy.array(job["offset"])
    if garment.matrix_world.is_negative:
        raise Refused("The garment is mirrored by its object's transform; apply the transform "
                      "in the source and extract it again.")
    if (bone := only_bone(garment, own)) is not None:
        raise Refused(f"The whole garment follows one bone, {bone}. Such a part is attached to "
                      "a bone by an anchor (docs/ASSEMBLY.md), not bent to a body.")
    before = kept_apart(snapshot(), name) if job["output"] else {}
    body, armature = load_skinned(Path(job["body"]), "reference body", job["target_skeleton"])
    if armature.matrix_world.is_negative:
        raise Refused("The target's armature is mirrored by its transform.")
    given = rest_positions(garment)
    matrices = (fitted_matrices(garment, own, job["fit"], job["weld_tolerance"])
                if job["fit"] else None)
    points = moved_by(scale * given + offset, matrices)
    measured, weights, names, shown = measure(garment, own, body, armature, job, points)
    result = {"blender": {"version": bpy.app.version_string}, "refused": None,
              "measurements": measured}
    if matrices is not None:
        away = numpy.linalg.norm(points - (scale * given + offset), axis=1) / job["target_height"]
        measured["fit"] = {"median_move": round(float(numpy.median(away)), 6),
                           "largest_move": round(float(away.max()), 6)}
        result["fitted_edges"] = edges_moved(job["open_edges"], given, points,
                                             job["weld_tolerance"])
    if not job["output"]:
        return result
    author = author_trial(garment, own, job["limits"])

    try:  # a .blend part must not depend on where the source's textures lie
        bpy.ops.file.pack_all()
    except RuntimeError as error:
        print(f"Some textures could not be packed into the part file: {error}")
    expected = {"points": points, "attributes": before,
                "keys": {key: moved_by(scale * place + offset, matrices)
                         for key, place in key_positions(garment).items()}}
    expected["wrote_normals"], expected["normals"] = move_to(garment, armature, scale, offset,
                                                             matrices)
    bone_names = {bone.name for skeleton in (own, armature) for bone in skeleton.data.bones}
    give_weights(garment, armature, bone_names, weights, names)
    rig_name = own.name
    for obj in (own, body):
        bpy.data.objects.remove(obj, do_unlink=True)
    armature.name = armature.data.name = rig_name
    for pose_bone in armature.pose.bones:
        pose_bone.matrix_basis.identity()
    bpy.context.view_layer.update()     # it still lists what was removed
    output = Path(job["output"])
    export_part(garment, output, "blend")
    if not output.is_file():
        raise RuntimeError("Blender did not write the converted part.")

    reset_to_empty_scene()
    added = load_part_file(output)
    meshes = [obj for obj in added if obj.type == "MESH"]
    armatures = [obj for obj in added if obj.type == "ARMATURE"]
    if len(meshes) != 1 or len(armatures) != 1 or armature_of(meshes[0]) != armatures[0]:
        raise RuntimeError("The written part file does not hold one mesh on one armature.")
    garment, armature = meshes[0], armatures[0]
    result["output"] = {
        "part": describe(garment, armature, job),
        "preservation": compare(garment, armature, expected, job),
        "skeleton_problems": skeleton_problems(skeleton_of(armature), **job["target_skeleton"]),
        "weights": weights_read(garment, armature, weights, names)}
    if result["output"]["skeleton_problems"]:
        result["trial"] = None
        return result

    body, spare = load_skinned(Path(job["body"]), "reference body", job["target_skeleton"])
    world = body.matrix_world.copy()
    for modifier in body.modifiers:
        if modifier.type == "ARMATURE" and modifier.object == spare:
            modifier.object = armature
    body.parent = armature
    body.matrix_world = world
    bpy.data.objects.remove(spare, do_unlink=True)
    bpy.context.view_layer.update()
    garment.name, body.name = job["part_id"], job["body_part_id"]
    measured["weight_symmetry"]["transferred"] = weight_symmetries(armature, [garment])
    limits = job["limits"]
    stored = {obj.name: StoredWeights(obj, armature) for obj in (garment, body)}
    at_rest = measure_crossings([Solid(garment), Solid(body)])[0]
    result["trial"] = {
        "bend": pose_tests(armature, [garment], limits["bend_degrees"],
                           limits["max_pose_edge_stretch"], limits["tear"],
                           {garment.name: stored[garment.name]}),
        "intersections": at_rest,
        "compound_poses": compound_pose_tests(
            armature, [garment, body], [], limits["max_pose_edge_stretch"], limits["tear"],
            at_rest, stored),
        "author": author}
    write_review(Path(job["review"]), garment, body, armature, shown, job)
    return result


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    try:
        result = convert(job)
    except Refused as refusal:
        result = {"blender": {"version": bpy.app.version_string}, "refused": str(refusal)}
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Refused: " + result["refused"] if result["refused"] else "Measured the garment.")


if __name__ == "__main__":
    main()
