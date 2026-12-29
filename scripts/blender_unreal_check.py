"""Blender side of the Unreal import check; see tools/verify_unreal.py.

    measure  read the assembled file an export was made from and write what each
             exported mesh should look like: at rest, with each morph target at 1,
             and with single bones turned or moved
    compare  hold the vertices Unreal wrote for the same poses against them

The assembled file is opened, not the FBX files, so that a fault in writing the
FBX shows as well as one in reading it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Vector
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.weight_storage import (  # noqa: E402
    StoredWeights,
    carried_bones,
)

TURN_DEGREES = 30.0
TURNED_BONES = 4


def arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["measure", "compare"])
    parser.add_argument("--export", type=Path, help="export directory (measure)")
    parser.add_argument("--work", type=Path, required=True)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1:])


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def posed_vertices(obj) -> numpy.ndarray:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    mesh = obj.evaluated_get(depsgraph).data
    if len(mesh.vertices) != len(obj.data.vertices):
        raise RuntimeError(f"{obj.name} has a modifier that changes its vertices.")
    flat = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float32)
    mesh.vertices.foreach_get("co", flat)
    world = numpy.array(obj.matrix_world)
    return flat.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]


def apply_pose(armature, moves: list[dict]) -> None:
    for bone in armature.pose.bones:
        bone.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    world = armature.matrix_world
    for move in moves:
        bone = armature.pose.bones[move["bone"]]
        current = world @ bone.matrix
        head = Matrix.Translation(current.translation)
        turned = head @ Matrix.Rotation(math.radians(move["degrees"]), 4, "X") @ head.inverted()
        wanted = Matrix.Translation(Vector(move["offset"])) @ turned @ current
        bone.matrix = world.inverted() @ wanted
        bpy.context.view_layer.update()
        reached = world @ armature.pose.bones[move["bone"]].matrix
        if (reached.translation - wanted.translation).length > 1e-5:
            raise RuntimeError(f"Bone {move['bone']} cannot be posed: it is held in place.")


def set_shape_keys(meshes: dict, values: dict[str, float]) -> None:
    for obj in meshes.values():
        obj.show_only_shape_key = False
        if obj.data.shape_keys:
            for block in obj.data.shape_keys.key_blocks[1:]:
                block.mute = False
                block.value = values.get(block.name, 0.0)


COLOUR_INPUTS = {"Base Color", "Emission Color", "Emission"}
DATA_INPUTS = {"Normal", "Metallic", "Roughness"}
# The inputs whose texture Unreal 5.9 takes from an FBX file written by Blender, seen by
# importing a character with a different image on each. Blender links metallic, specular
# and emission strength to factors, of which Unreal reads the number and not the texture.
UNREAL_READS = {"Base Color", "Emission Color", "Emission", "Normal", "Roughness"}
# How near two corners of a triangle are when Unreal's skeletal mesh build makes them one
# vertex (UE_THRESH_POINTS_ARE_SAME, in cm, and UE_THRESH_UVS_ARE_SAME).
SAME_POINT_CM = 0.00002
SAME_UV = 1 / 1024


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exported_files(export: Path, manifest: dict) -> dict:
    """The hashes of the export being checked; refuses files the manifest does not describe.

    A result is tied to these hashes: without them it names a folder, and a folder can
    hold another export by the time somebody reads the result.
    """
    listed = {manifest["combined"]["file"]: manifest["combined"]["sha256"],
              **{part["file"]: part["sha256"] for part in manifest["parts"]},
              **{texture["file"]: texture["sha256"] for texture in manifest.get("textures", [])}}
    for name, wanted in sorted(listed.items()):
        if not (export / name).is_file():
            raise RuntimeError(f"{name} is in export.json but not in {export}.")
        if sha256(export / name) != wanted:
            raise RuntimeError(f"{name} is not the file export.json describes: it changed "
                               "after the export.")
    return {"manifest_sha256": sha256(export / "export.json"), "files": listed}


def expected_textures(manifest: dict) -> dict:
    """For each material, the exported textures it uses and how Unreal should read them.

    `in_fbx` is false for a link the manifest warns that FBX did not carry: Unreal
    cannot have it, and it is to be connected by hand. `srgb` is None where the inputs
    do not say whether the image is colour or data. `read_by_unreal` is false for a link
    that is in the FBX file but that Unreal does not take a texture from.
    """
    found: dict[str, list] = {}
    for texture in manifest.get("textures", []):
        for use in texture["used_by"]:
            inputs = set(use["inputs"])
            lost = any(f"does not connect {texture['file']} to material {use['material']} "
                       in warning for warning in manifest.get("warnings", []))
            found.setdefault(use["material"], []).append({
                "file": texture["file"], "inputs": sorted(inputs), "in_fbx": not lost,
                "read_by_unreal": bool(inputs & UNREAL_READS),
                "srgb": True if inputs & COLOUR_INPUTS else
                False if inputs & DATA_INPUTS else None})
    return found


def collapsible_triangles(obj) -> int:
    """How many triangles Unreal's build may drop: two corners in one place, UVs alike.

    Unreal joins such corners and leaves out a triangle that is left with two. It joins
    them only when tangents and weights agree too, so this is the most it can drop. None
    of them has an area. Triangles without area whose UVs differ are kept.
    """
    mesh = obj.data
    mesh.calc_loop_triangles()
    points = [obj.matrix_world @ vertex.co * 100 for vertex in mesh.vertices]
    layers = [[item.vector.copy() for item in layer.uv] for layer in mesh.uv_layers]

    def same(a: int, b: int) -> bool:
        one, other = (points[mesh.loops[index].vertex_index] for index in (a, b))
        return (max(map(abs, one - other)) <= SAME_POINT_CM
                and all(max(map(abs, uv[a] - uv[b])) <= SAME_UV for uv in layers))

    return sum(any(same(triangle.loops[i], triangle.loops[i - 1]) for i in range(3))
               for triangle in mesh.loop_triangles)


def signed_volume(obj) -> float:
    """The volume a mesh encloses in cm3, negative when its faces look inwards.

    As Blender shows them: under a mirrored scale it turns the faces back. For an open
    mesh the number is no volume, but it still changes its sign when the faces turn.
    """
    obj.data.calc_loop_triangles()
    points = [obj.matrix_world @ vertex.co * 100 for vertex in obj.data.vertices]
    total = sum(points[a].dot(points[b].cross(points[c]))
                for a, b, c in (triangle.vertices for triangle in obj.data.loop_triangles)) / 6
    return -total if obj.matrix_world.determinant() < 0 else total


def measure(export: Path, work: Path) -> None:
    manifest = read(export / "export.json")
    files = exported_files(export, manifest)
    bpy.ops.wm.open_mainfile(filepath=str((export / manifest["source"]["path"]).resolve()))
    armature, = (obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    armature.animation_data_clear()
    armature.data.pose_position = "POSE"
    bones = {bone.name for bone in armature.data.bones}
    meshes = {part["mesh_name"]: bpy.data.objects[part["part_id"]] for part in manifest["parts"]}
    usage: dict[str, float] = {}
    described = {}
    for part in manifest["parts"]:
        obj = meshes[part["mesh_name"]]
        for modifier in obj.modifiers:
            if modifier.type == "ARMATURE":  # Unreal blends matrices, not dual quaternions
                modifier.use_deform_preserve_volume = False
        names = {group.index: group.name for group in obj.vertex_groups if group.name in bones}
        influences = 0
        for vertex in obj.data.vertices:
            used = [item for item in vertex.groups if item.group in names and item.weight > 0]
            influences = max(influences, len(used))
            for item in used:
                usage[names[item.group]] = usage.get(names[item.group], 0.0) + item.weight
        obj.data.calc_loop_triangles()
        used_materials = {polygon.material_index for polygon in obj.data.polygons}
        described[part["mesh_name"]] = {
            "file": part["file"],
            "triangles": len(obj.data.loop_triangles),
            "collapsible_triangles": collapsible_triangles(obj),
            "bone_influences": influences,
            "signed_volume_cm3": signed_volume(obj),
            "materials": sorted(slot.material.name for index, slot in enumerate(obj.material_slots)
                                if slot.material and index in used_materials),
            "morph_targets": [key.name for key in obj.data.shape_keys.key_blocks[1:]]
            if obj.data.shape_keys else [],
        }

    # The bones that carry most of the character, and what its parameters move.
    turned = sorted(usage, key=lambda name: (-usage[name], name))[:TURNED_BONES]
    poses = [{"name": "rest", "moves": [], "morphs": []}]
    poses += [{"name": f"turn {bone}", "morphs": [],
               "moves": [{"bone": bone, "degrees": TURN_DEGREES, "offset": [0.0, 0.0, 0.0]}]}
              for bone in turned]
    for entry in (manifest["customization"] or {}).get("parameters", []):
        moves = [{"bone": binding["bone"], "degrees": 0.0, "offset": binding["offset"]}
                 for binding in entry["bindings"] if binding["kind"] == "bone_translation"]
        if moves:
            poses.append({"name": f"parameter {entry['parameter_id']}", "moves": moves,
                          "morphs": []})
    keys = sorted({key for mesh in described.values() for key in mesh["morph_targets"]})
    poses += [{"name": f"morph {key}", "moves": [], "morphs": [key]} for key in keys]

    stored = {name: StoredWeights(obj, armature) for name, obj in meshes.items()}
    for index, pose in enumerate(poses):
        apply_pose(armature, pose["moves"])
        if pose["moves"]:  # how far Unreal's 8-bit weights should carry a vertex
            carried = carried_bones(armature)
            pose["eight_bit_distance_cm"] = {
                name: stored[name].largest_distance_cm(carried) for name in stored}
        set_shape_keys(meshes, dict.fromkeys(pose["morphs"], 1.0))
        pose["meshes"] = [name for name, mesh in described.items()
                          if not pose["morphs"] or set(pose["morphs"]) & set(mesh["morph_targets"])]
        pose["index"] = index
        for name in pose["meshes"]:
            posed_vertices(meshes[name]).astype(numpy.float32).tofile(
                work / f"blender_{index}_{name}.f32")
    world = armature.matrix_world
    deform = {bone.name for bone in armature.data.bones if bone.use_deform}
    settings = manifest["fbx_settings"]
    kept = set(deform)
    if settings["deform_bones_only"]:  # the exporter keeps parents of deform bones
        for bone in armature.data.bones:
            if bone.name in deform:
                kept.update(parent.name for parent in bone.parent_recursive)
    else:
        kept = bones
    expected = {
        "name": manifest["name"], "combined": manifest["combined"]["file"],
        "export_directory": str(export.resolve()),
        "export": files, "textures": expected_textures(manifest),
        "bones": {bone.name: {"parent": bone.parent.name if bone.parent else None,
                              "head": list(world @ bone.head_local)}
                  for bone in armature.data.bones if bone.name in kept},
        "meshes": described, "poses": poses,
    }
    (work / "expected.json").write_text(json.dumps(expected, indent=1), encoding="utf-8")


def tree(points: numpy.ndarray) -> KDTree:
    built = KDTree(len(points))
    for index, point in enumerate(points):
        built.insert(point, index)
    built.balance()
    return built


def distances(points: numpy.ndarray, others: KDTree) -> numpy.ndarray:
    return numpy.array([others.find(point)[2] for point in points])


def compare(work: Path) -> None:
    """Distances in centimetres, both ways: nothing missing and nothing extra."""
    expected = read(work / "expected.json")
    result = {}
    for pose in expected["poses"] + expected.get("motion", []):
        for name in pose["meshes"]:
            found_file = work / f"unreal_{pose['index']}_{name}.f32"
            if not found_file.is_file():
                continue
            wanted = numpy.fromfile(work / f"blender_{pose['index']}_{name}.f32",
                                    dtype=numpy.float32).reshape(-1, 3)
            wanted = wanted * numpy.array([100.0, -100.0, 100.0])  # Y flips; metres to cm
            found = numpy.fromfile(found_file, dtype=numpy.float32).reshape(-1, 3).astype(float)
            extra = distances(found, tree(wanted))
            missing = distances(wanted, tree(found))
            result.setdefault(name, {})[pose["name"]] = {
                "largest_distance_cm": round(float(max(extra.max(), missing.max())), 5),
                "vertices_over_0.01_cm": int((extra > 0.01).sum() + (missing > 0.01).sum()),
                "bounds_blender_cm": [wanted.min(0).round(3).tolist(),
                                      wanted.max(0).round(3).tolist()],
                "bounds_unreal_cm": [found.min(0).round(3).tolist(),
                                     found.max(0).round(3).tolist()],
            }
            played = work / f"unreal_{pose['index']}_{name}_compressed.f32"
            if played.is_file():  # the same vertices in the same order
                moved = numpy.fromfile(played, dtype=numpy.float32).reshape(-1, 3) - found
                result[name][pose["name"]]["moved_by_compression_cm"] = round(
                    float(numpy.linalg.norm(moved, axis=1).max()), 5)
    (work / "compared.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


def main() -> None:
    args = arguments()
    if args.mode == "measure":
        measure(args.export, args.work)
    else:
        compare(args.work)


if __name__ == "__main__":
    main()
