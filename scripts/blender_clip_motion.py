"""Put animation clips made for one rig on an exported character, one after the other.

Run by tools/try_cape.py --motion, after blender_cape_trial.py prepare, and by
tools/verify_unreal.py --motion, after blender_motion_check.py prepare. The motion file is JSON:

    {"directory": "clips", "rest": "character in the pose the clips are relative to.fbx",
     "clips": [{"file": "walk.fbx", "name": "walk", "repeat": 3},
               {"file": "turn left.fbx", "name": "turn", "turn": 90}]}

`turn` is by how many degrees to its left a clip leaves the character turned. Where the
rigs name their bones differently, `bones` says which of the clips' bones goes to which
of the character's, {"Hips": "pelvis"}; an entry whose bone the character does not have
is not used. Their rest poses and proportions may differ. Each bone
gets the turn the clip gives it against the source's rest pose. The limbs are first laid
along the source's, because a character converted to A-pose rests with its arms down.
A bone above the hips stays where it is, and one the clips do not name follows its parent.
Travel stays in the hips. Writes motion.fbx and adds the phases to job.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import load_source  # noqa: E402
from modularcharacter.core.rigging.stray import limb_bones  # noqa: E402

FPS = 30
BLEND = 6        # frames to go from one clip into the next
FIRST_BLEND = 30  # and from the character's own rest pose into the first


def only_armature():
    armature, = (obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    return armature


class Rest:
    """World rest pose of a rig, free of scale."""

    def __init__(self, armature) -> None:
        world = armature.matrix_world
        self.order = [bone.name for bone in armature.data.bones]  # parents come first
        self.parent = {bone.name: bone.parent.name if bone.parent else None
                       for bone in armature.data.bones}
        self.turn = {bone.name: (world @ bone.matrix_local).to_quaternion()
                     for bone in armature.data.bones}
        self.head = {bone.name: world @ bone.head_local for bone in armature.data.bones}

    def rename(self, names: dict[str, str]) -> None:
        self.order = [names.get(name, name) for name in self.order]
        self.parent = {names.get(name, name): names.get(parent, parent)
                       for name, parent in self.parent.items()}
        self.turn = {names.get(name, name): turn for name, turn in self.turn.items()}
        self.head = {names.get(name, name): head for name, head in self.head.items()}

    def along(self, name: str, common: set[str]) -> Vector | None:
        """From a bone to the farthest child both rigs have."""
        ends = [self.head[child] - self.head[name] for child, parent in self.parent.items()
                if parent == name and child in common]
        longest = max(ends, key=lambda way: way.length, default=None)
        return longest if longest is not None and longest.length > 1e-6 else None


def read_clip(path: Path, rest: Rest) -> list[tuple[Vector, dict[str, Quaternion]]]:
    """For each frame where the hips are, and each bone's turn against the rest pose."""
    load_source(path)
    armature = only_armature()
    action = armature.animation_data.action
    first, last = (int(round(value)) for value in action.frame_range)
    names = [name for name in rest.order if name in armature.pose.bones]
    hips = names[0]
    frames = []
    for number in range(first, last + 1):
        bpy.context.scene.frame_set(number)
        world = armature.matrix_world
        frames.append((
            (world @ armature.pose.bones[hips].matrix).translation.copy(),
            {name: (world @ armature.pose.bones[name].matrix).to_quaternion()
             @ rest.turn[name].inverted() for name in names}))
    return frames


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--motion", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads((args.work / "job.json").read_text(encoding="utf-8"))
    motion = json.loads(args.motion.read_text(encoding="utf-8"))
    folder = args.motion.parent / motion["directory"]

    load_source(folder / motion["rest"])
    source = Rest(only_armature())
    clips = {}
    for clip in motion["clips"]:
        if clip["file"] not in clips:
            clips[clip["file"]] = read_clip(folder / clip["file"], source)

    load_source(Path(job["fbx"]))
    armature = only_armature()
    for obj in list(bpy.data.objects):
        if obj != armature:
            bpy.data.objects.remove(obj)
    target = Rest(armature)
    names = {theirs: ours for theirs, ours in motion.get("bones", {}).items()
             if ours in target.head and theirs in source.head}
    source.rename(names)
    clips = {file: [(at, {names.get(name, name): turn for name, turn in turns.items()})
                    for at, turns in frames] for file, frames in clips.items()}
    common = set(source.order) & set(target.order)
    if not common:
        raise SystemExit("The clips and the character share no bone names; "
                         "say in the motion file under \"bones\" which are the same.")
    hips = next(name for name in target.order if name in common)

    # The trunk keeps the posture it was modelled in; limbs are laid along the source's.
    limbs = set().union(*(limb_bones(name, target.parent) for name in job["arms"]))
    limbs |= {name for key in ("left_thigh", "left_calf", "right_thigh", "right_calf")
              for name in job["roles"][key]}
    lay = {}
    for name in target.order:
        parent = target.parent[name]
        lay[name] = lay[parent] if name in limbs and parent in limbs else Quaternion()
        if name in limbs & common:
            ours, theirs = target.along(name, common), source.along(name, common)
            if ours is not None and theirs is not None:
                lay[name] = ours.rotation_difference(theirs)
    foot = target.head[job["roles"]["left_calf"][0]].z, source.head[job["roles"]["left_calf"][0]].z
    ratio = (target.head[hips].z - foot[0]) / (source.head[hips].z - foot[1])

    timeline: list[tuple[Vector, dict[str, Quaternion]]] = []
    phases = []
    heading, place = 0.0, Vector((0.0, 0.0, 0.0))
    held = target.head[hips].copy(), {name: target.turn[name].copy() for name in common}
    for clip in motion["clips"]:
        frames = clips[clip["file"]]
        start = len(timeline)
        for turn_number in range(clip.get("repeat", 1)):
            turned = Quaternion((0.0, 0.0, 1.0), math.radians(heading))
            origin = frames[0][0]
            for number, (at, turns) in enumerate(frames):
                if turn_number and not number:
                    continue  # the same as the last one
                travel = turned @ Vector((at.x - origin.x, at.y - origin.y, 0.0))
                spot = place + ratio * travel
                spot.z = target.head[hips].z + ratio * (at.z - source.head[hips].z)
                pose = {name: turned @ turns[name] @ lay[name] @ target.turn[name]
                        for name in common if name in turns}
                since = len(timeline) - start
                blend = BLEND if start else FIRST_BLEND
                if since < blend:
                    share = (since + (1 if start else 0)) / blend
                    share = share * share * (3.0 - 2.0 * share)
                    pose = {name: held[1][name].slerp(turn, share) for name, turn in pose.items()}
                    spot.z = held[0].z + (spot.z - held[0].z) * share
                timeline.append((spot, pose))
            last = turned @ Vector((frames[-1][0].x - origin.x, frames[-1][0].y - origin.y, 0.0))
            place = place + ratio * last
        heading += clip.get("turn", 0.0)
        held = timeline[-1]
        phases.append({"name": clip["name"], "start": start / FPS, "end": len(timeline) / FPS})

    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = FPS, 1.0
    scene.frame_start, scene.frame_end = 0, len(timeline) - 1
    armature.animation_data_clear()
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    root = armature.matrix_world @ armature.data.bones[hips].matrix_local
    for bone in armature.pose.bones:
        bone.rotation_mode = "QUATERNION"
        bone.matrix_basis = Matrix.Identity(4)
    before: dict[str, Quaternion] = {}
    for number, (spot, pose) in enumerate(timeline):
        world: dict[str, Quaternion] = {}
        for name in target.order:
            parent = target.parent[name]
            above = target.turn[parent] if parent else Quaternion()
            local = above.inverted() @ target.turn[name]
            hold = world[parent] if parent else Quaternion()
            world[name] = pose.get(name, hold @ local)
            if name not in pose:
                continue
            basis = local.inverted() @ hold.inverted() @ world[name]
            if name in before:
                basis.make_compatible(before[name])
            before[name] = basis
            bone = armature.pose.bones[name]
            bone.rotation_quaternion = basis
            bone.keyframe_insert("rotation_quaternion", frame=number)
        armature.pose.bones[hips].location = root.inverted() @ spot
        armature.pose.bones[hips].keyframe_insert("location", frame=number)

    # Without a mesh Unreal takes no notice of the axes the armature object stands for,
    # and the character lies on its back. A triangle to a bone is enough.
    data = bpy.data.meshes.new("Carrier")
    corners = [target.head[name] + Vector(offset) for name in target.order
               for offset in ((0.0, 0.0, 0.0), (0.01, 0.0, 0.0), (0.0, 0.0, 0.01))]
    data.from_pydata(corners, [], [(at, at + 1, at + 2) for at in range(0, len(corners), 3)])
    carrier = bpy.data.objects.new("Carrier", data)
    scene.collection.objects.link(carrier)
    for number, name in enumerate(target.order):
        carrier.vertex_groups.new(name=name).add(
            range(3 * number, 3 * number + 3), 1.0, "REPLACE")
    carrier.modifiers.new("Armature", "ARMATURE").object = armature
    scene.frame_set(0)
    carrier.parent = armature
    carrier.matrix_parent_inverse = armature.matrix_world.inverted()

    carrier.select_set(True)
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.export_scene.fbx(
        filepath=str(args.work / "motion.fbx"), use_selection=True,
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False, bake_anim=True, bake_anim_use_all_actions=False,
        bake_anim_use_nla_strips=False, bake_anim_simplify_factor=0.0,
        use_armature_deform_only=True)
    job["phases"] = phases
    job["hips"] = hips
    job["frames_per_second"] = FPS
    (args.work / "job.json").write_text(json.dumps(job, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
