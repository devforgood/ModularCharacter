"""Blender background-mode assembly of parts that share one skeleton.

Normally started by `python -m modularcharacter assemble`; see docs/ASSEMBLY.md.

Reads a job file listing part files in assembly order. The armature of the first
part becomes the shared skeleton; every later part is re-bound to it and its own
copy of the armature is removed. Meshes stay separate objects. A part whose
armature does not have the expected fingerprints stops the run.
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
    reset_to_empty_scene,
    world_matrix,
)
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    bind_pose_fingerprint,
    deform_rest_matrices,
    skeleton_problems,
    structural_fingerprint,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def load_part(path: Path) -> list:
    """Bring one part file into the scene and return the objects it added."""
    before = set(bpy.data.objects)
    if path.suffix.lower() == ".blend":
        with bpy.data.libraries.load(str(path)) as (source, target):
            target.objects = list(source.objects)
        for obj in target.objects:
            bpy.context.scene.collection.objects.link(obj)
    else:
        import_asset(path)
    return [obj for obj in bpy.data.objects if obj not in before]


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


def export(path: Path, export_format: str) -> None:
    if export_format == "glb":
        export_glb(path)
    elif export_format == "fbx":
        bpy.ops.export_scene.fbx(filepath=str(path), bake_anim=False, add_leaf_bones=False)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=str(path))


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    target = {"target_structural": job["target_skeleton_fingerprint"],
              "target_bind_pose": job["target_bind_pose_fingerprint"],
              "target_rest_matrices": job.get("target_rest_matrices")}
    reset_to_empty_scene()

    shared = None
    assembled = []
    for part in job["parts"]:
        part_id = part["part_id"]
        added = load_part(Path(part["file"]))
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
        source_name = mesh.name
        mesh.name = part_id
        mesh.data.name = part_id
        assembled.append({
            "part_id": part_id,
            "object_name": mesh.name,
            "source_object_name": source_name,
            "vertex_count": len(mesh.data.vertices),
            "polygon_count": len(mesh.data.polygons),
            "weighted_vertex_count": weighted,
            "materials": [slot.material.name for slot in mesh.material_slots if slot.material],
        })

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

    output = Path(job["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    export(output, job["export_format"])
    if not output.is_file():
        raise RuntimeError(f"Exporter did not write {output.name}.")

    result = {
        "blender": {"version": bpy.app.version_string},
        "skeleton": {
            "object_name": shared.name,
            "bone_count": len(shared.data.bones),
            "skeleton_fingerprint": final["skeleton_fingerprint"],
            "bind_pose_fingerprint": final["bind_pose_fingerprint"],
        },
        "parts": assembled,
    }
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Assembled {len(assembled)} parts on one skeleton.")


if __name__ == "__main__":
    main()
