"""Skeleton fingerprint algorithm v1 and source skeleton profiles.

Specified in docs/SKELETON_FINGERPRINT.md. Two skeletons are the same skeleton
for assembly when both fingerprints are equal under the same algorithm version.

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

FINGERPRINT_VERSION = "v1"
# Rest-matrix elements are snapped to this grid before hashing. It absorbs the
# float noise of an export/import round trip; it is not a similarity threshold.
QUANTUM = 1e-4
# When a file is read back to check that it still holds a known skeleton, rest
# transforms are compared with these tolerances instead of by hash: a value
# between two grid steps can land on either after a file round trip.
VERIFY_POSITION_TOLERANCE = 1e-4  # scene units
VERIFY_AXIS_TOLERANCE = 1e-3  # relative to the length of the target bone's axes
SKELETON_PROFILE_SCHEMA_VERSION = "1.0"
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
    """The affine part (first three rows) of a matrix, snapped to the quantum grid."""
    return [[int(round(value / QUANTUM)) for value in row] for row in matrix[:3]]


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


def bind_pose_difference(
    found: Mapping[str, Matrix], target: Mapping[str, Matrix]
) -> dict[str, Any] | None:
    """How far two sets of rest transforms are apart; None when the bones differ.

    position_error is the largest distance between bone origins along one axis.
    axis_error is the largest difference in the rotation-and-scale part, relative
    to the length of the target bone's longest axis, so it does not depend on the
    scale the rig is stored at.
    """
    if set(found) != set(target):
        return None
    position_error, axis_error, worst = 0.0, 0.0, None
    for name, wanted in target.items():
        got = found[name]
        scale = max(sum(wanted[row][column] ** 2 for row in range(3)) ** 0.5
                    for column in range(3)) or 1.0
        position = max(abs(got[row][3] - wanted[row][3]) for row in range(3))
        axis = max(abs(got[row][column] - wanted[row][column])
                   for row in range(3) for column in range(3)) / scale
        if position > position_error:
            position_error, worst = position, name
        axis_error = max(axis_error, axis)
    return {"position_error": round(position_error, 9), "axis_error": round(axis_error, 9),
            "worst_bone": worst}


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
