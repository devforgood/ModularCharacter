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
from modularcharacter.core.rigging.status import asset_rig_class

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
                                      "arm_angles": None, "reasons": []}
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
        reasons.append("Conversion to the target pose is not implemented.")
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
        "parameters": {**settings, "arm_angles": classification["arm_angles"]},
        "algorithm_version": ALGORITHM_VERSION,
    }


def part_pose(profile: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """What a part record says about the pose of the asset it was cut from."""
    if profile is None:
        return None
    return {
        "pose_profile_id": profile["pose_profile_id"],
        "label": profile["source_pose"],
        "status": "passed" if profile["status"] == "passed" else "needs_review",
    }
