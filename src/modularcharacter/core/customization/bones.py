"""Bone-driven body parameters generated from a humanoid rig. Standard library only.

A parameter moves a mirrored pair of joints sideways: at value v the head of
each bone is `v * offset` away from its rest position, in the skeleton's rest
frame. Children of the bone follow; its parent stays. The rest pose is not
changed, so skeleton fingerprints stay as they are.

Joints are found by position, from the landmarks of the pose profile, never by
bone name.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.formats import COORDINATE_SYSTEM

BONE_ALGORITHM_VERSION = "bone-offset-v1"
# Parameter -> the landmarks whose bones it moves apart.
JOINTS = {
    "shoulder_width": ("left_shoulder", "right_shoulder"),
    "hip_width": ("left_hip", "right_hip"),
}
_MATCH_TOLERANCE = 1e-4
JOINT_TOLERANCE = 1e-4


def _head(bone: Mapping[str, Any]) -> tuple[float, float, float]:
    return tuple(bone["rest_matrix"][row][3] for row in range(3))


def bone_at(position: Sequence[float], bones: Sequence[Mapping[str, Any]]) -> str | None:
    """The deform bone whose rest head is at a position, the closest if several are."""
    best, best_distance = None, _MATCH_TOLERANCE
    for bone in bones:
        if not bone.get("use_deform", True):
            continue
        distance = max(abs(a - b) for a, b in zip(_head(bone), position, strict=True))
        if distance <= best_distance and (best is None or distance < best_distance
                                          or bone["name"] < best):
            best, best_distance = bone["name"], distance
    return best


def bone_bindings(
    landmarks: Sequence[Mapping[str, Any]], skeleton: Mapping[str, Any],
    amounts: Mapping[str, float],
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Bindings for each parameter in `amounts` whose joints the rig has.

    `amounts` gives, per parameter, how far each joint moves at value 1 as a
    fraction of its distance from the centre line. Returns the bindings by
    parameter and a warning for each parameter that could not be bound.
    """
    positions = {landmark["name"]: landmark["position"] for landmark in landmarks}
    bindings: dict[str, list[dict[str, Any]]] = {}
    warnings = []
    for parameter, amount in amounts.items():
        if parameter not in JOINTS:
            raise ValueError(f"No bone-driven parameter {parameter!r} is defined.")
        if amount <= 0:
            continue
        found = []
        for joint in JOINTS[parameter]:
            position = positions.get(joint)
            bone = bone_at(position, skeleton["bones"]) if position else None
            if bone is None or abs(position[0]) <= _MATCH_TOLERANCE:
                warnings.append(f"Parameter {parameter!r} was not generated: no bone "
                                f"starts at the {joint.replace('_', ' ')} off the centre line.")
                found = []
                break
            found.append({
                "kind": "bone_translation",
                "source": "generated_from_rig",
                "algorithm_version": BONE_ALGORITHM_VERSION,
                "skeleton_profile_id": skeleton["skeleton_profile_id"],
                "bone": bone,
                "joint": joint,
                "offset": [round(amount * position[0], 6), 0.0, 0.0],
                "coordinate_system": COORDINATE_SYSTEM,
                "direction": "both",
            })
        if found and len({binding["bone"] for binding in found}) == len(found):
            bindings[parameter] = found
    return bindings, warnings


def judge_measurements(
    bindings: Mapping[str, Sequence[Mapping[str, Any]]],
    measured: Mapping[str, Mapping[str, Mapping[str, Any]]], max_edge_stretch: float,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Judge what Blender measured when each parameter was set to 1 and to -1.

    `measured` maps part IDs to {parameter: {"joint_error", "max_edge_stretch",
    "max_displacement", "finite"}}, the worst of both values. Returns a check per
    kept parameter and the rejected parameters with the reason.
    """
    checks, rejected = {}, []
    for parameter in bindings:
        per_part = {part: values[parameter] for part, values in measured.items()
                    if parameter in values}
        joint_error = max((m["joint_error"] for m in per_part.values()), default=None)
        stretch = max((m["max_edge_stretch"] for m in per_part.values()), default=None)
        summary = {
            "parts_measured": sorted(per_part),
            "affected_parts": sorted(part for part, m in per_part.items()
                                     if m["max_displacement"] > JOINT_TOLERANCE),
            "joint_error": joint_error,
            "max_edge_stretch": stretch,
            "edge_stretch_limit": max_edge_stretch,
        }
        reason = None
        if not per_part:
            reason = "no skinned part was measured"
        elif not all(m["finite"] for m in per_part.values()):
            reason = "a mesh has non-finite vertex positions when the parameter is applied"
        elif joint_error > JOINT_TOLERANCE:
            reason = f"a joint missed its place by {joint_error:g}"
        elif stretch > max_edge_stretch:
            reason = f"an edge changes length by a factor of {stretch:g}"
        if reason:
            rejected.append({"parameter_id": parameter, "kind": "bone_translation",
                             "reason": reason, "check": {**summary, "result": "failed"}})
        else:
            checks[parameter] = {**summary, "result": "passed"}
    return checks, rejected
