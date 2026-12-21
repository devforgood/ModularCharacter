"""Blender background-mode export of an assembled character.

Normally started by `python -m modularcharacter export`; see docs/EXPORT.md.

Writes one FBX with every part, one FBX per part (each with the whole skeleton),
and a GLB for review. Every FBX is then imported again and compared with what
was exported. The assembled file is not changed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    export_glb,
    import_asset,
    load_source,
    reset_to_empty_scene,
    world_matrix,
)
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    bind_pose_fingerprint,
    deform_rest_matrices,
    structural_fingerprint,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def export_fbx(path: Path, objects, settings: dict) -> None:
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        bake_anim=False,
        use_armature_deform_only=settings["deform_bones_only"],
        mesh_smooth_type=settings["mesh_smooth_type"],
    )
    if not path.is_file():
        raise RuntimeError(f"Exporter did not write {path.name}.")


def weighted_count(mesh, armature) -> int:
    bone_names = {bone.name for bone in armature.data.bones}
    groups = {group.index for group in mesh.vertex_groups if group.name in bone_names}
    return sum(1 for vertex in mesh.data.vertices
               if any(g.group in groups and g.weight > 0 for g in vertex.groups))


def read_back(path: Path) -> dict:
    """Import an exported FBX into an empty scene and describe what it holds."""
    reset_to_empty_scene()
    import_asset(path)
    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    described = {"armatures": [obj.name for obj in armatures], "meshes": {}}
    if len(armatures) == 1:
        bones = armature_bones(armatures[0])
        described["skeleton_fingerprint"] = structural_fingerprint(bones)
        described["bind_pose_fingerprint"] = bind_pose_fingerprint(
            bones, world_matrix(armatures[0]))
        described["rest_matrices"] = deform_rest_matrices(bones, world_matrix(armatures[0]))
        described["bone_count"] = len(bones)
        for mesh in meshes:
            described["meshes"][mesh.name] = {
                "vertex_count": len(mesh.data.vertices),
                "polygon_count": len(mesh.data.polygons),
                "weighted_vertex_count": weighted_count(mesh, armatures[0]),
                "materials": [slot.material.name for slot in mesh.material_slots if slot.material],
                "shape_keys": ([key.name for key in mesh.data.shape_keys.key_blocks[1:]]
                               if mesh.data.shape_keys else []),
            }
    return described


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    load_source(args.input.expanduser().resolve() if args.input else None)
    out_dir = Path(job["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    scene = bpy.context.scene
    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    if len(armatures) != 1:
        raise RuntimeError(f"Expected one armature in the assembled file, found {len(armatures)}.")
    armature = armatures[0]
    armature.name = job["armature"]
    armature.data.name = job["armature"]
    meshes = {}
    for part in job["parts"]:
        mesh = scene.objects.get(part["part_id"])
        if mesh is None or mesh.type != "MESH":
            raise RuntimeError(f"Part {part['part_id']} is not in the assembled file.")
        meshes[part["part_id"]] = mesh
    for part in job["parts"]:  # rename after all were found, so names cannot collide midway
        meshes[part["part_id"]].name = part["mesh_name"]
        meshes[part["part_id"]].data.name = part["mesh_name"]

    expected = {}
    for part in job["parts"]:
        mesh = meshes[part["part_id"]]
        expected[part["mesh_name"]] = {
            "vertex_count": len(mesh.data.vertices),
            "weighted_vertex_count": weighted_count(mesh, armature),
        }
    export_glb(out_dir / job["review"])
    export_fbx(out_dir / job["combined"], [armature, *meshes.values()], job["fbx"])
    for part in job["parts"]:
        export_fbx(out_dir / part["file"], [armature, meshes[part["part_id"]]], job["fbx"])

    files = {job["combined"]: [part["mesh_name"] for part in job["parts"]],
             **{part["file"]: [part["mesh_name"]] for part in job["parts"]}}
    checked = {}
    for file_name, mesh_names in files.items():
        found = read_back(out_dir / file_name)
        problems = []
        if found["armatures"] != [job["armature"]]:
            problems.append(f"armatures are {found['armatures']}")
        if sorted(found["meshes"]) != sorted(mesh_names):
            problems.append(f"meshes are {sorted(found['meshes'])}")
        for name in mesh_names:
            mesh = found["meshes"].get(name)
            if mesh and mesh["weighted_vertex_count"] != mesh["vertex_count"]:
                problems.append(f"{name} has vertices without weight")
            if mesh and mesh["vertex_count"] < expected[name]["vertex_count"]:
                problems.append(f"{name} lost vertices")
        checked[file_name] = {**found, "problems": problems}

    result = {"blender": {"version": bpy.app.version_string}, "files": checked}
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Exported {len(files)} FBX files and a review GLB.")


if __name__ == "__main__":
    main()
