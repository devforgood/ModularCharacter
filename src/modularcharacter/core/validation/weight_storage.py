"""How Unreal Engine 5.9 stores the bone weights of a vertex, and what 8 bits cost.

A skeletal mesh keeps its weights in 8 bits unless "Use High Precision Skin Weights" is on
when it is built. The steps here are those of the engine's own code: TBoneWeights
(BoneWeights.h) makes 16-bit weights that add up to exactly 1, and
FSkeletalMeshLODRenderData::BuildFromLODModel cuts them to 8 bits and gives what is cut off
to the strongest bone. So no vertex loses weight; a part of it goes to another bone, and
the vertex moves where those two bones move differently.

How far depends on the pose, so it is measured on the posed character
(adapters/blender/weight_storage.py) and judged here.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .assembly import ENGINE_BONE_INFLUENCES

FULL = 65535
# A vertex further than this from where the character has it is wrong: the limit
# tools/verify_unreal.py holds a posed character to, in centimetres.
STORAGE_LIMIT_CM = 0.1


def stored_weights(weights: Sequence[float]) -> list[tuple[int, float, float]]:
    """The bones of a vertex that Unreal keeps, strongest first: for each its position in
    `weights`, its weight in 16 bits and its weight in 8 bits, as shares of 1."""
    strongest = sorted(((weight, -index) for index, weight in enumerate(weights) if weight > 0),
                       reverse=True)[:ENGINE_BONE_INFLUENCES]
    total = sum(weight for weight, _ in strongest)
    raw = [(-index, int(weight / total * FULL + 0.5)) for weight, index in strongest]
    raw = [(index, value) for index, value in raw if value]
    whole, carried, kept = sum(value for _, value in raw), 0, []
    for index, value in raw:
        scaled = value * FULL + carried
        kept.append((index, min(scaled // whole, FULL)))
        carried = scaled - kept[-1][1] * whole
    if not kept:
        return []
    kept.sort(key=lambda entry: -entry[1])  # carrying can make a later one the larger
    short = [value >> 8 for _, value in kept]
    short[0] += 255 - sum(short)
    return [(index, value / FULL, byte / 255)
            for (index, value), byte in zip(kept, short, strict=True)]


def judge_storage(pose: Mapping[str, Any] | None,
                  compound: Mapping[str, Any] | None) -> dict[str, Any]:
    """Whether a character needs 16-bit weights in Unreal, from the bends and the compound
    poses validation measured. Not measured is not known, and then the answer is None."""
    bend = (pose or {}).get("stored_weights")
    found = [(bend["name"], bend["largest_distance_cm"])] if bend else []
    found += [(entry["name"], entry["stored_weights_cm"])
              for entry in (compound or {}).get("poses") or [] if "stored_weights_cm" in entry]
    distance, mesh, pose_name = max(
        ((distance, mesh, name) for name, meshes in found for mesh, distance in meshes.items()),
        key=lambda one: one[0], default=(None, None, None))
    if distance is None:
        return {"high_precision_skin_weights": None, "limit_cm": STORAGE_LIMIT_CM,
                "largest_distance_cm": None, "part_id": None, "pose": None}
    return {"high_precision_skin_weights": distance > STORAGE_LIMIT_CM,
            "limit_cm": STORAGE_LIMIT_CM, "largest_distance_cm": distance,
            "part_id": mesh, "pose": pose_name}


def storage_note(judged: Mapping[str, Any]) -> list[str]:
    """What a person importing the character has to do about it, if anything."""
    if not judged["high_precision_skin_weights"]:
        return []
    return [f"{judged['part_id']}: Unreal Engine's default 8-bit weights carry a vertex "
            f"{judged['largest_distance_cm']:.2f} cm from its place in the pose "
            f"{judged['pose']} (limit {judged['limit_cm']} cm). Import the character with "
            "\"Use High Precision Skin Weights\"."]
