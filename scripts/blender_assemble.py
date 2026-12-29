"""Blender background-mode assembly of parts that share one skeleton.

Normally started by `python -m modularcharacter assemble`; see docs/ASSEMBLY.md.

Reads a job file listing part files in assembly order. The armature of the first
part becomes the shared skeleton; every later part is re-bound to it and its own
copy of the armature is removed. Meshes stay separate objects. A part whose
armature does not have the expected fingerprints stops the run.

A part the job gives an anchor for has no weights. It is put where the anchor says
and bound to the anchor's bone, every vertex with its whole weight, so that every
later stage finds a skinned mesh like the others. Its mesh data is not changed.

When the job names a body candidate, the one part that is the candidate's source mesh
gets the candidate's vertex positions; everything else about it stays.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    bounds_of,
    export_fbx_with_textures,
    export_glb,
    farthest_apart,
    indexed_mesh,
    load_part_file,
    only_bone,
    reset_to_empty_scene,
    triangulated,
    triangulated_differences,
    world_matrix,
    world_points,
)
from modularcharacter.core.body_candidate import (  # noqa: E402
    CandidateError,
    Surface,
    candidate_moves,
    matching_vertices,
    part_moves,
)
from modularcharacter.core.inspection.topology import same_indexed_mesh  # noqa: E402
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    VERIFY_POSITION_TOLERANCE,
    bind_pose_fingerprint,
    deform_rest_matrices,
    skeleton_problems,
    structural_fingerprint,
)


# How far a vertex of an anchored part may be from where the anchor puts it, in scene
# units: what verifying a skeleton read back from a file allows a bone.
PLACEMENT_TOLERANCE = VERIFY_POSITION_TOLERANCE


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
    # Read exactly as the inspector does, so the result is comparable with a profile.
    bones = armature_bones(armature)
    world = world_matrix(armature)
    return {"skeleton_fingerprint": structural_fingerprint(bones),
            "bind_pose_fingerprint": bind_pose_fingerprint(bones, world),
            "rest_matrices": deform_rest_matrices(bones, world)}


def rebind(mesh, own_armature, shared) -> None:
    """Make `mesh` follow `shared` instead of the armature it was imported with."""
    world = mesh.matrix_world.copy()
    for modifier in mesh.modifiers:
        if modifier.type == "ARMATURE" and modifier.object == own_armature:
            modifier.object = shared
    if mesh.parent == own_armature:
        mesh.parent = shared
        mesh.matrix_world = world
    data = own_armature.data
    bpy.data.objects.remove(own_armature, do_unlink=True)
    if data.users == 0:
        bpy.data.armatures.remove(data)


def own_coordinates(mesh, part: dict) -> Matrix:
    """The matrix that takes the mesh's stored coordinates to the part's own, the ones
    its record describes (`bounds_local`) and an anchor is about.

    A .blend stores them as they are. Other formats may scale or turn them and make up
    for it in the object's transform; where the vertices are in the scene stays. Which
    of the two it is follows from the format: fitting bounds could take a symmetrical
    mesh for one that was turned.
    """
    recorded = part["anchor"]["recorded_bounds"]
    stored = [tuple(vertex.co) for vertex in mesh.data.vertices]
    size = (Vector(recorded["max"]) - Vector(recorded["min"])).length
    # Bounds are recorded with six decimals, matrices too: allow a thousandth.
    allowed = max(1e-3 * size, 2e-6)
    if Path(part["file"]).suffix.lower() == ".blend":
        change = Matrix.Identity(4)
    else:
        change = Matrix(part["anchor"]["recorded_matrix"]).inverted_safe() @ mesh.matrix_world
    found = bounds_of([tuple(change @ Vector(point)) for point in stored])
    if all(abs(a - b) <= allowed for side in ("min", "max")
           for a, b in zip(found[side], recorded[side], strict=True)):
        return change
    raise RuntimeError(f"{part['part_id']}: the mesh in the part file does not have the "
                       "coordinates its record describes, so its anchor cannot be applied.")


def attach(part: dict, added: list, shared) -> tuple:
    """Put a rigid part where its anchor says and bind it to the anchor's bone.

    Returns the mesh and what was done to it."""
    part_id, anchor = part["part_id"], part["anchor"]
    meshes = [obj for obj in added if obj.type == "MESH"]
    # A .blend part brings along what its mesh was parented to.
    carriers = [obj for obj in added if obj.type in ("ARMATURE", "EMPTY")]
    others = [obj.name for obj in added if obj.type not in ("MESH", "ARMATURE", "EMPTY")]
    if len(meshes) != 1 or others:
        raise RuntimeError(f"{part_id}: expected one mesh in the part file, found "
                           f"{len(meshes)} meshes, other objects {others}.")
    mesh = meshes[0]
    if any(m.type == "ARMATURE" and m.object for m in mesh.modifiers):
        raise RuntimeError(f"{part_id}: an anchor was given, but an armature deforms the mesh.")
    if anchor["bone"] not in shared.data.bones:
        raise RuntimeError(f"{part_id}: the skeleton has no bone {anchor['bone']!r}.")
    if part.get("triangulated") and (differences := triangulated_differences(
            part["triangulated"], triangulated(mesh, part["weld_tolerance"]))):
        raise RuntimeError(f"{part_id}: the part file does not hold the part as it was "
                           "extracted: " + ", ".join(differences) + ".")
    own = own_coordinates(mesh, part)
    wanted = Matrix(anchor["matrix"]) @ own

    mesh.animation_data_clear()
    for constraint in list(mesh.constraints):
        mesh.constraints.remove(constraint)
    for modifier in [m for m in mesh.modifiers if m.type == "ARMATURE"]:
        mesh.modifiers.remove(modifier)  # without an armature: checked above
    mesh.parent_type, mesh.parent_bone = "OBJECT", ""
    mesh.parent = shared
    mesh.matrix_parent_inverse = Matrix.Identity(4)
    mesh.delta_location, mesh.delta_scale = (0, 0, 0), (1, 1, 1)
    mesh.delta_rotation_euler, mesh.delta_rotation_quaternion = (0, 0, 0), (1, 0, 0, 0)
    bpy.context.view_layer.update()
    mesh.matrix_world = wanted
    bpy.context.view_layer.update()
    off = max((mesh.matrix_world @ vertex.co - wanted @ vertex.co).length
              for vertex in mesh.data.vertices)
    if not off <= PLACEMENT_TOLERANCE:
        raise RuntimeError(f"{part_id}: the mesh could not be put where its anchor says; a "
                           f"vertex is {off:g} units off.")

    # Groups named like bones are left from another rig, or say nothing. With an armature
    # they would become weights beside the one bone the anchor names.
    bone_names = {bone.name for bone in shared.data.bones}
    leftover = [group for group in mesh.vertex_groups if group.name in bone_names]
    dropped = sorted(group.name for group in leftover)
    for group in leftover:
        mesh.vertex_groups.remove(group)
    mesh.vertex_groups.new(name=anchor["bone"]).add(
        [vertex.index for vertex in mesh.data.vertices], 1.0, "REPLACE")
    mesh.modifiers.new("Armature", "ARMATURE").object = shared
    for carrier in carriers:
        bpy.data.objects.remove(carrier, do_unlink=True)
    return mesh, {"bone": anchor["bone"], "bounds_world": bounds_of(world_points(mesh)),
                  "dropped_vertex_groups": dropped}


def anchored_differences(before: dict, mesh, armature, bone: str, weld_tolerance: float
                         ) -> list[str]:
    """How an anchored part in the written file differs from the one that was placed."""
    differences = []
    if not same_indexed_mesh(*before["mesh"], *indexed_mesh(mesh), weld_tolerance):
        differences += triangulated_differences(before["triangulated"],
                                                triangulated(mesh, weld_tolerance))
    off = farthest_apart(before["mesh"][0], world_points(mesh))
    if not off <= PLACEMENT_TOLERANCE:
        differences.append(f"it is up to {off:g} units from where its anchor puts it")
    if only_bone(mesh, armature) != bone:
        differences.append(f"it is not wholly bound to {bone}")
    return differences


def surface_of(mesh) -> Surface:
    points, triangles = indexed_mesh(mesh)
    return Surface(points, [tuple(polygon.vertices) for polygon in mesh.data.polygons],
                   triangles)


def read_candidate(job: dict) -> dict:
    """The source mesh of the body candidate and how far the candidate moved each of its
    vertices. Leaves an empty scene, so that names of the parts stay free."""
    surfaces = {}
    for label in ("source_mesh", "candidate_mesh"):
        path = Path(job[label])
        try:
            meshes = [obj for obj in load_part_file(path) if obj.type == "MESH"]
        except ValueError as error:
            raise RuntimeError(f"Body candidate: {label} {path.name} cannot be read as a "
                               f"mesh: {error}") from error
        if len(meshes) != 1:
            raise RuntimeError(f"Body candidate: {label} {path.name} must hold one mesh, "
                               f"found {len(meshes)}.")
        surfaces[label] = surface_of(meshes[0])
        reset_to_empty_scene()
    try:
        moves = candidate_moves(surfaces["source_mesh"], surfaces["candidate_mesh"])
    except CandidateError as error:
        raise RuntimeError(f"Body candidate: {error}.") from error
    return {"source": surfaces["source_mesh"], "moves": moves, "parts": set(job["parts"])}


def apply_candidate(candidate: dict, meshes: dict, recorded: dict, tolerance: float
                    ) -> tuple[str, dict]:
    """Give the part that is the candidate's source mesh the candidate's positions.
    Returns the part's ID and what was done."""
    found = {}
    for part_id in sorted(candidate["parts"] & set(meshes)):
        matches = matching_vertices(surface_of(meshes[part_id]), candidate["source"], tolerance)
        if matches is not None:
            found[part_id] = matches
    if len(found) != 1:
        raise RuntimeError(
            "Body candidate: its source mesh has to be exactly one skinned part of the asset, "
            "face by face and in the same place, and is "
            + (f"{len(found)} of them: " + ", ".join(found) if found else "none of them") + ".")
    [(part_id, matches)] = found.items()
    mesh = meshes[part_id]
    if mesh.data.shape_keys:
        raise RuntimeError(f"{part_id}: the body candidate cannot be applied to a mesh with "
                           "shape keys; it does not say how they should change.")
    if recorded.get(part_id) and (differences := triangulated_differences(
            recorded[part_id], triangulated(mesh, tolerance))):
        raise RuntimeError(f"{part_id}: the part file does not hold the part as it was "
                           "extracted: " + ", ".join(differences) + ".")
    try:
        moves = part_moves(matches, candidate["moves"], tolerance)
    except CandidateError as error:
        raise RuntimeError(f"{part_id}: {error}.") from error
    world = mesh.matrix_world
    back = world.inverted()
    wanted = []
    for vertex, move in zip(mesh.data.vertices, moves, strict=True):
        place = world @ vertex.co + Vector(move)
        wanted.append(place)
        if any(move):
            vertex.co = back @ place
    mesh.data.update()
    off = max((world @ vertex.co - place).length
              for vertex, place in zip(mesh.data.vertices, wanted, strict=True))
    if not off <= PLACEMENT_TOLERANCE:
        raise RuntimeError(f"{part_id}: a vertex is {off:g} units from where the body "
                           "candidate puts it.")
    lengths = [Vector(move).length for move in moves]
    return part_id, {"vertex_count": len(moves),
                     "moved_vertex_count": sum(length > tolerance for length in lengths),
                     "max_displacement": round(max(lengths), 6)}


def moved_differences(before: dict, mesh, weld_tolerance: float) -> list[str]:
    """How a part in the written file differs from what the body candidate made of it."""
    differences = []
    if not same_indexed_mesh(*before["mesh"], *indexed_mesh(mesh), weld_tolerance):
        differences += triangulated_differences(before["triangulated"],
                                                triangulated(mesh, weld_tolerance))
    off = farthest_apart(before["mesh"][0], world_points(mesh))
    if not off <= PLACEMENT_TOLERANCE:
        differences.append(f"it is up to {off:g} units from where the body candidate puts it")
    return differences


def export(path: Path, export_format: str) -> None:
    if export_format == "glb":
        export_glb(path)
    elif export_format == "fbx":
        export_fbx_with_textures(path, bake_anim=False, add_leaf_bones=False)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=str(path))


def name_and_describe(mesh, part_id: str, weighted: int) -> dict:
    source_name = mesh.name
    mesh.name = part_id
    mesh.data.name = part_id
    return {
        "part_id": part_id,
        "object_name": mesh.name,
        "source_object_name": source_name,
        "vertex_count": len(mesh.data.vertices),
        "polygon_count": len(mesh.data.polygons),
        "weighted_vertex_count": weighted,
        "materials": [slot.material.name for slot in mesh.material_slots if slot.material],
    }


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    target = {"target_structural": job["target_skeleton_fingerprint"],
              "target_bind_pose": job["target_bind_pose_fingerprint"],
              "target_rest_matrices": job.get("target_rest_matrices")}
    reset_to_empty_scene()
    candidate = read_candidate(job["body_candidate"]) if job.get("body_candidate") else None

    shared = None
    assembled = []
    placed = {}
    skinned = {}
    # The skeleton comes with the skinned parts, so the anchored ones follow them.
    for part in sorted(job["parts"], key=lambda part: part.get("anchor") is not None):
        part_id = part["part_id"]
        if part.get("anchor"):
            if shared is None:
                raise RuntimeError(f"{part_id}: there is no skinned part to take the "
                                   "skeleton from.")
            mesh, attachment = attach({**part, "weld_tolerance": job["weld_tolerance"]},
                                      load_part_file(Path(part["file"])), shared)
            assembled.append({**name_and_describe(mesh, part_id, len(mesh.data.vertices)),
                              "attachment": attachment})
            placed[part_id] = {"bone": attachment["bone"], "mesh": indexed_mesh(mesh),
                               "triangulated": triangulated(mesh, job["weld_tolerance"])}
            continue
        added = load_part_file(Path(part["file"]))
        meshes = [obj for obj in added if obj.type == "MESH"]
        armatures = [obj for obj in added if obj.type == "ARMATURE"]
        others = [obj.name for obj in added if obj.type not in ("MESH", "ARMATURE")]
        if len(meshes) != 1 or len(armatures) != 1 or others:
            raise RuntimeError(
                f"{part_id}: expected one mesh and one armature in the part file, found "
                f"{len(meshes)} meshes, {len(armatures)} armatures, other objects {others}."
            )
        mesh, armature = meshes[0], armatures[0]
        problems = skeleton_problems(skeleton_of(armature), **target)
        if problems:
            raise RuntimeError(
                f"{part_id}: the armature in the part file is not the target skeleton: "
                + "; ".join(problems) + "."
            )
        if not any(m.type == "ARMATURE" and m.object == armature for m in mesh.modifiers):
            raise RuntimeError(f"{part_id}: the mesh is not deformed by the armature in its file.")
        bone_names = {bone.name for bone in armature.data.bones}
        weighted = sum(
            1 for vertex in mesh.data.vertices
            if any(mesh.vertex_groups[g.group].name in bone_names and g.weight > 0
                   for g in vertex.groups)
        )
        if weighted != len(mesh.data.vertices):
            raise RuntimeError(
                f"{part_id}: {len(mesh.data.vertices) - weighted} vertices have no weight "
                "on the skeleton."
            )

        if shared is None:
            shared = armature
            shared.name = job["skeleton_name"]
            shared.data.name = job["skeleton_name"]
        else:
            rebind(mesh, armature, shared)
        assembled.append(name_and_describe(mesh, part_id, weighted))
        skinned[part_id] = mesh

    order = [part["part_id"] for part in job["parts"]]
    assembled.sort(key=lambda part: order.index(part["part_id"]))
    if shared is None:
        raise RuntimeError("The job lists no parts.")
    if (remaining := [obj.name for obj in bpy.data.objects if obj.type == "ARMATURE"]) != [
        shared.name
    ]:
        raise RuntimeError(f"Expected one armature after assembly, found {remaining}.")
    final = skeleton_of(shared)
    if problems := skeleton_problems(final, **target):
        raise RuntimeError("The shared skeleton is no longer the target skeleton: "
                           + "; ".join(problems) + ".")

    moved = {}
    if candidate is not None:
        part_id, applied = apply_candidate(
            candidate, skinned, {part["part_id"]: part.get("triangulated")
                                 for part in job["parts"]}, job["weld_tolerance"])
        next(part for part in assembled if part["part_id"] == part_id)[
            "body_candidate"] = applied
        moved[part_id] = {"mesh": indexed_mesh(skinned[part_id]),
                          "triangulated": triangulated(skinned[part_id], job["weld_tolerance"])}

    output = Path(job["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    export(output, job["export_format"])
    if not output.is_file():
        raise RuntimeError(f"Exporter did not write {output.name}.")

    skeleton = {"object_name": shared.name, "bone_count": len(shared.data.bones)}
    # The written file is read again: every part must still be the mesh that was
    # extracted, whatever the format did to it on the way.
    expected = {part["part_id"]: part.get("triangulated") for part in job["parts"]}
    reset_to_empty_scene()
    read = load_part_file(output)
    found = {obj.name: obj for obj in read if obj.type == "MESH" and obj.data.polygons}
    rig = next((obj for obj in read if obj.type == "ARMATURE"), None)
    changed = []
    for part_id, recorded in expected.items():
        if part_id not in found:
            changed.append(f"{part_id} is not in it")
        elif part_id in placed:
            # Compared with the part as it was placed: welding by position depends on
            # where a mesh is and how large.
            before = placed[part_id]
            if rig is None:
                changed.append(f"{part_id} has no armature")
            elif differences := anchored_differences(before, found[part_id], rig,
                                                     before["bone"], job["weld_tolerance"]):
                changed.append(f"{part_id}: " + ", ".join(differences))
        elif part_id in moved:
            if differences := moved_differences(moved[part_id], found[part_id],
                                                job["weld_tolerance"]):
                changed.append(f"{part_id}: " + ", ".join(differences))
        elif recorded:
            differences = triangulated_differences(
                recorded, triangulated(found[part_id], job["weld_tolerance"]))
            if differences:
                changed.append(f"{part_id}: " + ", ".join(differences))
    if changed:
        raise RuntimeError(
            "The assembled file does not hold the parts as they were extracted: "
            + "; ".join(changed) + ". "
            + ("GLB stores triangles only, and Blender drops triangles that coincide when "
               "it reads them back. " if job["export_format"] == "glb" else "")
            + "Set assembly.export_format to blend, which stores the meshes as they are.")

    result = {
        "blender": {"version": bpy.app.version_string},
        "skeleton": {
            **skeleton,
            "skeleton_fingerprint": final["skeleton_fingerprint"],
            "bind_pose_fingerprint": final["bind_pose_fingerprint"],
        },
        "parts": assembled,
    }
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Assembled {len(assembled)} parts on one skeleton.")


if __name__ == "__main__":
    main()
