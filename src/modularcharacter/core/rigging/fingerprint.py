"""Skeleton fingerprint algorithm v2 and source skeleton profiles.

Specified in docs/SKELETON_FINGERPRINT.md. Two skeletons are the same skeleton
for assembly when their structural fingerprints are equal and their bind poses
are: by fingerprint, or within tolerance when the rest transforms are at hand
(`same_bind_pose`). A hash cannot be tolerant; a value near a grid boundary can
land on either side after a file round trip.

Input bones are plain dictionaries as written by the inspector:
    {"name": str, "parent": str | None, "use_deform": bool, "matrix_local": 4x4}
where matrix_local is the bone's rest transform in armature space, row-major.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.formats import COORDINATE_SYSTEM

FINGERPRINT_VERSION = "v2"
# Bone origins are snapped to this grid before hashing, in scene units, and the
# bone axes, made unit length, to AXIS_QUANTUM: how a rig is scaled in its file
# (an armature at 0.01 over bones a hundred times larger) changes neither.
QUANTUM = 1e-4
AXIS_QUANTUM = 1e-4
# When a file is read back to check that it still holds a known skeleton, rest
# transforms are compared with these tolerances instead of by hash: a value
# between two grid steps can land on either after a file round trip.
VERIFY_POSITION_TOLERANCE = 1e-4  # scene units
VERIFY_AXIS_TOLERANCE = 1e-3  # between the bones' axes, each made unit length
# The gate takes a bind pose as the same within this share of the skeleton's height:
# the same rig read from GLB or FBX moved by up to 0.000013 of it, and from an armature
# whose scale was applied by 0.00003; two characters on the same bone names by 0.04.
SAME_POSITION_SHARE = 1e-4
SKELETON_PROFILE_SCHEMA_VERSION = "1.1"
_PROFILE_ID_LENGTH = 16

Matrix = Sequence[Sequence[float]]
Bone = Mapping[str, Any]


def multiply(a: Matrix, b: Matrix) -> list[list[float]]:
    """Product of two row-major 4x4 matrices."""
    return [
        [sum(a[row][k] * b[k][column] for k in range(4)) for column in range(4)]
        for row in range(4)
    ]


def deform_parents(bones: Sequence[Bone]) -> dict[str, str | None]:
    """Map each deform bone to its nearest deform ancestor.

    Control and helper bones between two deform bones are skipped, so adding or
    removing them does not change the result.
    """
    by_name = {bone["name"]: bone for bone in bones}
    parents: dict[str, str | None] = {}
    for bone in bones:
        if not bone["use_deform"]:
            continue
        ancestor = bone.get("parent")
        seen = set()
        while ancestor is not None and ancestor in by_name and ancestor not in seen:
            if by_name[ancestor]["use_deform"]:
                break
            seen.add(ancestor)
            ancestor = by_name[ancestor].get("parent")
        else:
            ancestor = None
        parents[bone["name"]] = ancestor
    return parents


def _digest(payload: dict[str, Any]) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return "sha256:" + hashlib.sha256(text.encode("ascii")).hexdigest()


def structural_fingerprint(bones: Sequence[Bone]) -> str:
    """Hash the deform-bone names and their hierarchy.

    Bone order does not matter. Names do: skin weights bind to bones by name, so
    a renamed bone is a different skeleton for the purpose of sharing one.
    """
    parents = deform_parents(bones)
    return _digest({
        "algorithm": "modularcharacter-skeleton-structure",
        "version": FINGERPRINT_VERSION,
        "bones": [[name, parents[name]] for name in sorted(parents)],
    })


def quantize(matrix: Matrix) -> list[list[int]]:
    """The origin and the unit-length axes of a rest transform, snapped to their grids:
    first three rows, as in the matrix."""
    lengths = [sum(matrix[row][column] ** 2 for row in range(3)) ** 0.5 or 1.0
               for column in range(3)]
    return [[int(round(matrix[row][column] / lengths[column] / AXIS_QUANTUM))
             for column in range(3)] + [int(round(matrix[row][3] / QUANTUM))]
            for row in range(3)]


def world_rest_matrices(bones: Sequence[Bone], armature_world: Matrix) -> dict[str, list]:
    """Rest transform of every bone in the scene's coordinate system."""
    return {bone["name"]: multiply(armature_world, bone["matrix_local"]) for bone in bones}


def bind_pose_fingerprint(bones: Sequence[Bone], armature_world: Matrix) -> str:
    """Hash the quantized world-space rest transforms of the deform bones."""
    rest = world_rest_matrices(bones, armature_world)
    deform = sorted(bone["name"] for bone in bones if bone["use_deform"])
    return _digest({
        "algorithm": "modularcharacter-skeleton-bind-pose",
        "version": FINGERPRINT_VERSION,
        "coordinate_system": COORDINATE_SYSTEM,
        "quantum": QUANTUM,
        "axis_quantum": AXIS_QUANTUM,
        "bones": [[name, quantize(rest[name])] for name in deform],
    })


def deform_rest_matrices(bones: Sequence[Bone], armature_world: Matrix) -> dict[str, list]:
    """World-space rest transform (first three rows) of every deform bone."""
    rest = world_rest_matrices(bones, armature_world)
    return {bone["name"]: [[round(float(value), 6) for value in row]
                           for row in rest[bone["name"]][:3]]
            for bone in bones if bone["use_deform"]}


def profile_rest_matrices(profile: Mapping[str, Any]) -> dict[str, list]:
    """The same, read from a skeleton profile."""
    return {bone["name"]: [list(row) for row in bone["rest_matrix"][:3]]
            for bone in profile["bones"] if bone["use_deform"]}


def profile_bones(profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A skeleton profile's bones as the inspector writes them: a profile calls the
    parent `parent_name`."""
    return [{"name": bone["name"], "parent": bone.get("parent_name"),
             "use_deform": bone["use_deform"]} for bone in profile["bones"]]


def structure_difference(found: Sequence[Bone], target: Sequence[Bone]) -> dict[str, list]:
    """Where the deform bones of two skeletons differ, by name: the target's that are not
    in `found` (`missing`), the ones only `found` has (`extra`), and those both have under
    another deform parent (`reparented`). All empty when the structures are the same.

    A renamed bone is one missing and one extra: names are all there is to go by."""
    ours, theirs = deform_parents(found), deform_parents(target)
    return {
        "missing": sorted(set(theirs) - set(ours)),
        "extra": sorted(set(ours) - set(theirs)),
        "reparented": [{"bone": name, "parent": ours[name], "target_parent": theirs[name]}
                       for name in sorted(set(ours) & set(theirs)) if ours[name] != theirs[name]],
    }


def bind_pose_difference(
    found: Mapping[str, Matrix], target: Mapping[str, Matrix]
) -> dict[str, Any] | None:
    """How far two sets of rest transforms are apart; None when the bones differ.

    position_error is the largest distance between bone origins along one axis.
    axis_error is the largest difference between the bones' axes, each made unit
    length first: the scale a rig is stored at (an armature at 0.01 over bones a
    hundred times larger, or the same with the scale applied) is in the axes'
    length and nowhere else. `height` is the target's, from its lowest to its
    highest bone origin.
    """
    if set(found) != set(target):
        return None
    position_error, axis_error, worst = 0.0, 0.0, None
    for name, wanted in target.items():
        got = found[name]
        position = max(abs(got[row][3] - wanted[row][3]) for row in range(3))
        axis = max(abs(unit_axis(got, column)[row] - unit_axis(wanted, column)[row])
                   for row in range(3) for column in range(3))
        if position > position_error:
            position_error, worst = position, name
        axis_error = max(axis_error, axis)
    heights = [matrix[2][3] for matrix in target.values()]
    return {"position_error": round(position_error, 9), "axis_error": round(axis_error, 9),
            "worst_bone": worst, "height": round(max(heights) - min(heights), 9)}


def unit_axis(matrix: Matrix, column: int) -> list[float]:
    """One axis of a rest transform, unit length."""
    length = sum(matrix[row][column] ** 2 for row in range(3)) ** 0.5 or 1.0
    return [matrix[row][column] / length for row in range(3)]


def same_bind_pose(found: Mapping[str, Matrix], target: Mapping[str, Matrix]
                   ) -> tuple[bool, dict[str, Any] | None]:
    """Whether two sets of deform-bone rest transforms are one bind pose, within what
    saving a rig to another file or scale moves it, and how far apart they are (None
    when the bones differ). Positions are compared in shares of the skeleton's height,
    so scene units do not matter. Bone roll counts: axes are compared whole."""
    difference = bind_pose_difference(found, target)
    return (difference is not None
            and difference["position_error"] <= SAME_POSITION_SHARE * max(
                difference["height"], 1e-9)
            and difference["axis_error"] <= VERIFY_AXIS_TOLERANCE), difference


def skeleton_problems(
    found: Mapping[str, Any], *, target_structural: str | None, target_bind_pose: str | None,
    target_rest_matrices: Mapping[str, Matrix] | None,
) -> list[str]:
    """Why a skeleton read back from a file is not the target skeleton; empty if it is.

    `found` holds "skeleton_fingerprint", "bind_pose_fingerprint" and, when the
    reader supplies them, "rest_matrices". Structure must match exactly. The bind
    pose is compared within tolerance when both sides have rest transforms, and
    by fingerprint otherwise.
    """
    if found.get("skeleton_fingerprint") != target_structural:
        return ["the skeleton's bones or hierarchy differ from the target skeleton"]
    if found.get("bind_pose_fingerprint") == target_bind_pose:
        return []
    if not target_rest_matrices or not found.get("rest_matrices"):
        return ["the skeleton's bind pose fingerprint differs from the target skeleton's"]
    difference = bind_pose_difference(found["rest_matrices"], target_rest_matrices)
    if difference is None:
        return ["the skeleton's deform bones differ from the target skeleton's"]
    if difference["position_error"] > VERIFY_POSITION_TOLERANCE:
        return [f"the bind pose differs from the target skeleton: bone "
                f"{difference['worst_bone']} is {difference['position_error']:g} away"]
    if difference["axis_error"] > VERIFY_AXIS_TOLERANCE:
        return [f"the bind pose differs from the target skeleton: bone axes differ by "
                f"{difference['axis_error']:g} of their length"]
    return []


def parents_first(bones: Sequence[Bone]) -> list[Bone]:
    """Order bones so that every parent precedes its children, otherwise by name."""
    children: dict[str | None, list[Bone]] = {}
    names = {bone["name"] for bone in bones}
    for bone in bones:
        parent = bone.get("parent")
        children.setdefault(parent if parent in names else None, []).append(bone)
    ordered: list[Bone] = []
    stack = sorted(children.get(None, []), key=lambda bone: bone["name"], reverse=True)
    while stack:
        bone = stack.pop()
        ordered.append(bone)
        stack.extend(
            sorted(children.get(bone["name"], []), key=lambda b: b["name"], reverse=True)
        )
    return ordered


def profile_id(structural: str, bind_pose: str) -> str:
    """ID shared by every skeleton with the same two fingerprints."""
    key = f"{FINGERPRINT_VERSION}|{structural}|{bind_pose}"
    return "skeleton-" + hashlib.sha256(key.encode("ascii")).hexdigest()[:_PROFILE_ID_LENGTH]


def build_skeleton_profile(
    armature_name: str,
    bones: Sequence[Bone],
    armature_world: Matrix,
    *,
    asset_id: str | None,
    unit_scale: float,
    source_file_sha256: str | None = None,
) -> dict[str, Any]:
    """Build a source skeleton profile (schemas/skeleton-profile.schema.json)."""
    structural = structural_fingerprint(bones)
    bind_pose = bind_pose_fingerprint(bones, armature_world)
    rest = world_rest_matrices(bones, armature_world)
    deform_count = sum(1 for bone in bones if bone["use_deform"])
    warnings = []
    if deform_count == 0:
        warnings.append("Armature has no deform bones; its fingerprints carry no information.")
    return {
        "schema_version": SKELETON_PROFILE_SCHEMA_VERSION,
        "skeleton_profile_id": profile_id(structural, bind_pose),
        "profile_kind": "source",
        "source_asset_id": asset_id,
        "source_armature_name": armature_name,
        "fingerprint_version": FINGERPRINT_VERSION,
        "skeleton_fingerprint": structural,
        "bind_pose_fingerprint": bind_pose,
        "pose_label": None,
        "coordinate_system": COORDINATE_SYSTEM,
        "unit_scale": unit_scale,
        "bones": [
            {
                "name": bone["name"],
                "parent_name": bone.get("parent"),
                "use_deform": bool(bone["use_deform"]),
                "rest_matrix": [[round(value, 6) for value in row] for row in rest[bone["name"]]],
            }
            for bone in parents_first(bones)
        ],
        "canonical_mapping": None,
        "provenance": {
            "source_file_sha256": source_file_sha256,
            "quantum": QUANTUM,
            "axis_quantum": AXIS_QUANTUM,
            "bone_count": len(bones),
            "deform_bone_count": deform_count,
        },
        "warnings": warnings,
    }


def profiles_from_report(report: Mapping[str, Any], asset_id: str | None) -> dict[str, dict]:
    """Build a profile for every armature in an inspection report, keyed by object name."""
    profiles = {}
    for obj in report["objects"]:
        armature = obj.get("armature")
        if obj["type"] != "ARMATURE" or armature is None:
            continue
        if any("matrix_local" not in bone for bone in armature["bones"]):
            raise ValueError(
                "The inspection report has no bone rest matrices; inspect the asset again "
                "with the current inspector."
            )
        profiles[obj["name"]] = build_skeleton_profile(
            obj["name"],
            armature["bones"],
            obj["matrix_world"],
            asset_id=asset_id,
            unit_scale=report["scene"]["scale_length"],
            source_file_sha256=report["source"].get("sha256"),
        )
    return profiles
