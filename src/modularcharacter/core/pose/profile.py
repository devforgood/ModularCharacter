"""Pose profiles (schemas/pose-profile.schema.json) for whole assets.

Only the first step of pose normalization exists: an asset whose skeleton
already rests in the target pose gets a profile that says so. Nothing is
transformed. Assets in any other pose, and assets without a usable rig, get a
profile that asks for review.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.formats import COORDINATE_SYSTEM
from modularcharacter.core.pose.classify import (
    ALGORITHM_VERSION,
    DEFAULT_PARAMETERS,
    classify_rest_pose,
)
from modularcharacter.core.rigging.cape import CAPE_ALGORITHM_VERSION
from modularcharacter.core.rigging.skirt import SKIRT_ALGORITHM_VERSION
from modularcharacter.core.rigging.status import asset_rig_class
from modularcharacter.core.rigging.stray import STRAY_ALGORITHM_VERSION
from modularcharacter.core.validation.deformation import (
    DEFAULT_TEAR_LIMITS,
    describe_summary,
    describe_tears,
)
from modularcharacter.core.validation.self_crossings import describe_self_crossings

POSE_PROFILE_SCHEMA_VERSION = "1.0"
TARGET_POSE = "a_pose"
CONFIDENCE_POLICY_VERSION = "uncalibrated-v1"


def mesh_rig_class(obj: Mapping[str, Any]) -> str:
    """Rig class of one mesh object of an inspection report (report version 1.3)."""
    mesh = obj.get("mesh") or {}
    if mesh.get("armature_modifiers"):
        weighted = mesh.get("weighted_vertex_count")
        if weighted is None:
            return "unknown"
        if weighted == 0:
            return "invalid"
        return "rigged" if weighted == mesh.get("vertex_count") else "partial"
    return "rigged" if obj.get("parent_bone") else "unrigged"


def rig_class_from_report(report: Mapping[str, Any]) -> str:
    return asset_rig_class(
        mesh_rig_class(obj) for obj in report["objects"]
        if obj["type"] == "MESH" and (obj.get("mesh") or {}).get("polygon_count")
    )


def build_pose_profile(
    *,
    asset_id: str,
    source_sha256: str,
    rig_status: str,
    skeleton_profiles: Sequence[Mapping[str, Any]],
    parameters: Mapping[str, float] | None = None,
    tool_versions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Classify an asset's pose and describe what was, and was not, done about it."""
    settings = {**DEFAULT_PARAMETERS, **(parameters or {})}
    skeleton = skeleton_profiles[0] if len(skeleton_profiles) == 1 else None
    reasons: list[str] = []
    classification: dict[str, Any] = {"label": "unknown", "confidence": None, "landmarks": [],
                                      "arm_angles": None, "arm_bones": None,
                                      "leg_bones": None, "convertible": False, "reasons": []}
    if rig_status != "rigged":
        reasons.append(
            f"Asset rig class is {rig_status}; only fully rigged assets are classified."
        )
    elif skeleton is None:
        reasons.append(
            f"Asset has {len(skeleton_profiles)} distinct skeletons; exactly one is supported."
        )
    else:
        classification = classify_rest_pose(skeleton["bones"], settings)
        reasons += classification["reasons"]

    label, confidence = classification["label"], classification["confidence"]
    in_target = label == TARGET_POSE
    confident = confidence is not None and confidence >= settings["min_confidence"]
    if in_target and not confident:
        reasons.append(
            f"Confidence {confidence} is below the required {settings['min_confidence']}."
        )
    elif label in ("t_pose", "other"):
        reasons.append("The asset was not converted to the target pose."
                       if classification["convertible"] else
                       "Conversion to the target pose is not implemented for this pose.")
    passed = in_target and confident

    identity = {
        "version": ALGORITHM_VERSION,
        "source_sha256": source_sha256,
        "skeleton": skeleton["bind_pose_fingerprint"] if skeleton else None,
        "rig_status": rig_status,
        "parameters": settings,
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "schema_version": POSE_PROFILE_SCHEMA_VERSION,
        "pose_profile_id": f"pose-{digest[:16]}",
        "source_asset_id": asset_id,
        "source_asset_sha256": source_sha256,
        # Nothing is transformed, so there is no derived asset.
        "derived_asset_id": None,
        "derived_asset_sha256": None,
        "rig_status": rig_status,
        "source_pose": label,
        # The pose of the asset the later stages work on. Without a conversion
        # that is the source asset, so it equals source_pose.
        "result_pose": label,
        "target_pose": TARGET_POSE,
        "normalization_method": "none",
        "status": "passed" if passed else "needs_review",
        "coordinate_system": COORDINATE_SYSTEM,
        "joint_landmarks": classification["landmarks"],
        "overall_confidence": confidence,
        "confidence_policy_version": CONFIDENCE_POLICY_VERSION,
        "tool_versions": dict(tool_versions or {}),
        "model_provenance": None,
        "rigging_performed": False,
        "weight_generation_performed": False,
        "bind_pose_baked": False,
        "source_skeleton_profile_id": skeleton["skeleton_profile_id"] if skeleton else None,
        "output_skeleton_profile_id": skeleton["skeleton_profile_id"] if skeleton else None,
        "preservation": {key: "preserved" for key in
                         ("uvs", "materials", "shape_keys", "weights", "topology")},
        "validation": {
            # Left and right arm were compared; nothing was deformed, and no
            # representative-pose deformation test exists.
            "symmetry": "passed" if passed else ("not_run" if label == "unknown"
                                                 else "needs_review"),
            "distortion": "not_applicable",
            "self_intersection": "not_applicable",
            "weight_integrity": "passed" if rig_status == "rigged" else "needs_review",
            "deformation": "not_run",
            "reasons": reasons,
        },
        "review_required": not passed,
        "warnings": [] if passed else list(reasons),
        "parameters": {**settings, "arm_angles": classification["arm_angles"],
                       "arm_bones": classification["arm_bones"],
                       "leg_bones": classification["leg_bones"],
                       "convertible": classification["convertible"],
                       "source_armature_name": skeleton["source_armature_name"] if skeleton
                       else None},
        "algorithm_version": ALGORITHM_VERSION,
    }


def part_pose(profile: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """What a part record says about the pose of the asset it was cut from."""
    if profile is None:
        return None
    return {
        "pose_profile_id": profile["pose_profile_id"],
        "label": profile.get("result_pose", profile["source_pose"]),
        "status": "passed" if profile["status"] == "passed" else "needs_review",
    }


def derived_asset_id(profile_id: str) -> str:
    """ID of the asset a pose conversion produces.

    Derived from the conversion, not from the file: a .blend file does not hash
    the same twice, and the same conversion should land in the same workspace.
    """
    return "asset-" + hashlib.sha256(("derived|" + profile_id).encode("utf-8")).hexdigest()[:16]


def conversion_profile_id(base: Mapping[str, Any], target_arm_angle: float | None,
                          repair_stray_weights: bool = False, cape_bones: bool = False,
                          skirt_bones: bool = False) -> str:
    key = f"{base['pose_profile_id']}|bone_transform|{target_arm_angle!r}"
    if repair_stray_weights:
        key += f"|{STRAY_ALGORITHM_VERSION}"
    if cape_bones:
        key += f"|{CAPE_ALGORITHM_VERSION}"
    if skirt_bones:
        key += f"|{SKIRT_ALGORITHM_VERSION}"
    return "pose-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def build_conversion_profile(
    base: Mapping[str, Any],
    *,
    derived_sha256: str,
    derived_skeleton: Mapping[str, Any] | None,
    conversion: Mapping[str, Any],
    target_arm_angle: float | None,
    max_edge_stretch: float,
    tear_limits: Mapping[str, float] | None = None,
    accept_converted: bool,
) -> dict[str, Any]:
    """Pose profile of an asset whose arms were turned to the target pose, or, with a
    `target_arm_angle` of None, that was in it and only got bones for its cloth.

    `base` is the profile of the source asset, `conversion` what
    scripts/blender_pose_convert.py reported, `derived_skeleton` the skeleton
    profile of the converted file. The conversion is checked by classifying that
    skeleton again and by what the meshes kept; whether a result whose checks
    pass counts as passed is the caller's `accept_converted` policy.
    """
    settings = {key: base["parameters"][key] for key in DEFAULT_PARAMETERS}
    # None when they were not asked for.
    chains = {kind: conversion.get(kind) for kind in ("cape", "skirt")}
    asked = {kind: found for kind, found in chains.items() if found is not None}
    added = {bone["name"] for found in asked.values() for bone in found["bones"]}
    # Chains hanging in mirrored pairs would pass for limbs.
    after = (classify_rest_pose([bone for bone in derived_skeleton["bones"]
                                 if bone["name"] not in added], settings) if derived_skeleton
             else {"label": "unknown", "confidence": None, "landmarks": [], "arm_angles": None,
                   "arm_bones": None, "reasons": ["The converted file has no single skeleton."]})
    reasons: list[str] = []
    in_target = (after["label"] == TARGET_POSE
                 and (after["confidence"] or 0) >= settings["min_confidence"])
    if not in_target:
        reasons.append(
            f"After conversion the skeleton classifies as {after['label']} "
            f"(confidence {after['confidence']})."
        )
    stray = conversion.get("stray_weights") or {"patches": [], "repaired": False}
    repaired = bool(stray["repaired"] and stray["patches"])
    # A repair changes weights on purpose; the script reports any other change.
    lost = sorted(key for key, value in conversion["preservation"].items() if value != "preserved")
    if lost:
        reasons.append("Not preserved by the conversion: " + ", ".join(lost) + ".")
    stretch = conversion["max_edge_stretch"]
    torn = [mesh for mesh in conversion["meshes"] if mesh["tears"]["torn"]]
    distorted = bool(torn)
    reasons += [f"{mesh['name']} is torn: {describe_tears(mesh['tears'])} "
                f"{describe_summary(mesh['edge_changes'])}" for mesh in torn]
    # What the asset had is its author's; what turning the arms added is for a person.
    crossed = [mesh for mesh in conversion["meshes"] if mesh["self_crossings"]["added_pairs"]]
    reasons += [describe_self_crossings(mesh["name"], mesh["self_crossings"])
                for mesh in crossed]
    if stray["patches"] and not repaired:
        count = sum(patch["vertex_count"] for patch in stray["patches"])
        limbs = ", ".join(sorted({patch["limb"] for patch in stray["patches"]}))
        reasons.append(
            f"{count} vertices far from the limbs are weighted to them ({limbs}), as cloth is "
            "after automatic rigging; pose.repair_stray_weights removes such weight."
        )
    checks_passed = in_target and not lost and not distorted and not crossed
    if checks_passed and not accept_converted:
        reasons.append(
            "Converted assets need review before assembly; pose.accept_converted is off."
        )
    passed = checks_passed and accept_converted
    profile_id = conversion_profile_id(base, target_arm_angle, stray["repaired"],
                                       "cape" in asked, "skirt" in asked)
    return {
        **base,
        "pose_profile_id": profile_id,
        "derived_asset_id": derived_asset_id(profile_id),
        "derived_asset_sha256": derived_sha256,
        "result_pose": after["label"] if in_target else "unknown",
        "normalization_method": "bone_transform",
        "status": "passed" if passed else "needs_review",
        "joint_landmarks": after["landmarks"],
        "overall_confidence": after["confidence"],
        "bind_pose_baked": True,
        "output_skeleton_profile_id": (derived_skeleton["skeleton_profile_id"]
                                       if derived_skeleton else None),
        "preservation": {**conversion["preservation"],
                         **({"weights": "changed"} if repaired or added else {})},
        "validation": {
            "symmetry": "passed" if in_target else "needs_review",
            "distortion": "needs_review" if distorted else "passed",
            "self_intersection": "needs_review" if crossed else "passed",
            "weight_integrity": "passed" if conversion["preservation"]["weights"] == "preserved"
            else "needs_review",
            "deformation": "not_run",
            "reasons": reasons,
        },
        "review_required": not passed,
        "warnings": [*conversion.get("warnings", []),
                     *([f"Weights of {stray['changed_vertices']} vertices were changed: weight on "
                        "limbs far away from them was removed."] if repaired else []),
                     *(f"{len(found['bones'])} {kind} bones were added under {found['parent']}; "
                       "the skeleton is no longer the source's." if found["bones"]
                       else f"No {kind} was found; no bones were added."
                       for kind, found in asked.items()),
                     *([] if passed else reasons)],
        "parameters": {
            **base["parameters"],
            "target_arm_angle": target_arm_angle,
            "max_edge_stretch_limit": max_edge_stretch,
            "accept_converted": accept_converted,
            "source_arm_angles": base["parameters"]["arm_angles"],
            "arm_angles": after["arm_angles"],
            "max_edge_stretch": stretch,
            "tear_limits": {**DEFAULT_TEAR_LIMITS, **(tear_limits or {})},
            "stray_weights": stray,
            **chains,
            "meshes": conversion["meshes"],
        },
    }
