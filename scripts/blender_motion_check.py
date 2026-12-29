"""Blender side of tools/verify_unreal.py --motion; blender_clip_motion.py runs between the two.

    prepare  say which bones of an exported character are its limbs (job.json)
    expect   put motion.fbx, as Blender reads it, on the assembled file the export was made
             from, and write where every vertex is at some moments of every clip

The moments are added to expected.json under "motion"; blender_unreal_check.py compares them.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Matrix, Vector

sys.path[:0] = [str(Path(__file__).resolve().parent),
                str(Path(__file__).resolve().parents[1] / "src")]

from blender_unreal_check import posed_vertices, read, set_shape_keys  # noqa: E402

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    load_source,
    world_matrix,
)
from modularcharacter.adapters.blender.weight_storage import (  # noqa: E402
    StoredWeights,
    carried_bones,
)
from modularcharacter.core.pose.classify import classify_rest_pose  # noqa: E402
from modularcharacter.core.rigging.fingerprint import build_skeleton_profile  # noqa: E402

SHARES = (0.35, 0.7)  # of each clip: past the blend from the one before


def only_armature():
    armature, = (obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    return armature


def prepare(export: Path, work: Path) -> None:
    fbx = export / read(export / "export.json")["combined"]["file"]
    load_source(fbx)
    armature = only_armature()
    profile = build_skeleton_profile(armature.name, armature_bones(armature),
                                     world_matrix(armature), asset_id="motion", unit_scale=1.0)
    found = classify_rest_pose(profile["bones"])
    if not found["leg_bones"] or not found["arm_bones"]:
        raise SystemExit("The limbs were not found: " + " ".join(found["reasons"]))
    knees = {mark["name"]: Vector(mark["position"]) for mark in found["landmarks"]}
    roles = {}
    for side, thigh in found["leg_bones"].items():
        away = {bone: ((armature.matrix_world @ bone.head_local) - knees[f"{side}_knee"]).length
                for bone in armature.data.bones[thigh].children_recursive}
        # A helper bone may lie in the same place; the leg goes on under the calf.
        calf = max((bone for bone in away if away[bone] <= min(away.values()) + 1e-3),
                   key=lambda bone: len(bone.children_recursive))
        roles[f"{side}_thigh"], roles[f"{side}_calf"] = [thigh], [calf.name]
    (work / "job.json").write_text(json.dumps(
        {"fbx": str(fbx.resolve()), "roles": roles,
         "arms": sorted(found["arm_bones"].values())}, indent=1), encoding="utf-8")


def read_motion(path: Path, frames: list[int]) -> dict[int, dict[str, Matrix]]:
    """How every bone is carried away from its rest, in the world, at each frame."""
    load_source(path)
    armature = only_armature()
    world = armature.matrix_world
    first = armature.animation_data.action.frame_range[0]
    rest = {bone.name: (world @ bone.matrix_local).inverted() for bone in armature.data.bones}
    found = {}
    for frame in frames:
        bpy.context.scene.frame_set(round(first + frame))
        found[frame] = {bone.name: armature.matrix_world @ bone.matrix @ rest[bone.name]
                        for bone in armature.pose.bones}
    return found


def carry(armature, carried: dict[str, Matrix]) -> None:
    """Bring the bones where the motion has them; one it does not name follows its parent."""
    world = armature.matrix_world
    back = world.inverted()
    posed: dict[str, Matrix] = {}
    for bone in armature.data.bones:  # parents come first
        above = posed[bone.parent.name] if bone.parent else Matrix.Identity(4)
        local = (bone.parent.matrix_local.inverted() if bone.parent
                 else Matrix.Identity(4)) @ bone.matrix_local
        posed[bone.name] = (back @ carried[bone.name] @ world @ bone.matrix_local
                            if bone.name in carried else above @ local)
        armature.pose.bones[bone.name].matrix_basis = (
            local.inverted() @ above.inverted() @ posed[bone.name])
    bpy.context.view_layer.update()
    for name, wanted in posed.items():
        if (armature.pose.bones[name].matrix.translation - wanted.translation).length > 1e-4:
            raise RuntimeError(f"Bone {name} cannot be posed: it is held in place.")


def expect(export: Path, work: Path) -> None:
    job, expected = read(work / "job.json"), read(work / "expected.json")
    moments = []
    for phase in job["phases"]:
        start, end = (round(phase[key] * job["frames_per_second"]) for key in ("start", "end"))
        for share in SHARES:
            frame = start + round((end - 1 - start) * share)
            moments.append({"clip": phase["name"], "frame": frame,
                            "time": frame / job["frames_per_second"]})
    motion = read_motion(work / "motion.fbx", [moment["frame"] for moment in moments])

    manifest = read(export / "export.json")
    bpy.ops.wm.open_mainfile(filepath=str((export / manifest["source"]["path"]).resolve()))
    armature = only_armature()
    armature.animation_data_clear()
    armature.data.pose_position = "POSE"
    meshes = {part["mesh_name"]: bpy.data.objects[part["part_id"]] for part in manifest["parts"]}
    for obj in meshes.values():
        for modifier in obj.modifiers:
            if modifier.type == "ARMATURE":  # Unreal blends matrices, not dual quaternions
                modifier.use_deform_preserve_volume = False
    set_shape_keys(meshes, {})
    stored = {name: StoredWeights(obj, armature) for name, obj in meshes.items()}
    for index, moment in enumerate(moments, len(expected["poses"])):
        carry(armature, motion[moment["frame"]])
        carried = carried_bones(armature)
        moment["eight_bit_distance_cm"] = {
            name: stored[name].largest_distance_cm(carried) for name in stored}
        for name, obj in meshes.items():
            posed_vertices(obj).astype(numpy.float32).tofile(work / f"blender_{index}_{name}.f32")
        moment.update(index=index, meshes=list(meshes),
                      name=f"{moment['clip']} at {moment['time']:.2f} s")
    expected["motion"] = moments
    (work / "expected.json").write_text(json.dumps(expected, indent=1), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "expect"])
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    (prepare if args.mode == "prepare" else expect)(args.export, args.work)


if __name__ == "__main__":
    main()
