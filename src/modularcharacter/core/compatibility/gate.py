"""Same-skeleton compatibility gate (docs/COMPATIBILITY.md).

Compares part records with one target skeleton profile and builds an assembly
plan (schemas/assembly-plan.schema.json). The gate fails closed: a part is
accepted only when its skeleton matches the target exactly and everything the
assembler relies on is known. Anything missing is a reason to reject, never a
reason to assume.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.fingerprint import profile_rest_matrices

PLAN_SCHEMA_VERSION = "1.1"
POLICY_VERSION = "same-skeleton-v1"
ACCEPTED_CLASSES = ("exact",)
SKELETON_ANCHOR = "skeleton"
TARGET_POSE = "a_pose"
UNIT_SCALE_TOLERANCE = 1e-9

REASONS = {
    # the skeleton comparison could not be made
    "not_rigged": "Part is not bound to a skeleton.",
    "rig_status_unknown": "Part's rig status is unknown.",
    "rigid_attachment_unsupported": (
        "Part is parented to a bone without skin weights; rigid attachments are not handled yet."
    ),
    "fingerprints_missing": "Part has no skeleton fingerprints.",
    "target_fingerprints_missing": "Target skeleton has no usable fingerprints.",
    "fingerprint_version_mismatch": (
        "Part and target were fingerprinted with different algorithm versions."
    ),
    # the comparison was made and failed
    "weights_missing": "Part has an armature but no vertex is weighted to it.",
    "skeleton_structure_mismatch": "Deform bone names or hierarchy differ from the target.",
    "bind_pose_mismatch": "Deform bones rest in different places than the target's.",
    # the skeleton matches but something the assembler needs is missing
    "category_unknown": "Part has no category.",
    "weights_partial": "Some vertices have no weight on the skeleton.",
    "coordinate_system_unknown": "Part's coordinate system is not recorded.",
    "coordinate_system_mismatch": "Part and target use different coordinate systems.",
    "unit_scale_unknown": "Unit scale of the part or the target is not recorded.",
    "unit_scale_mismatch": "Part and target use different unit scales.",
    "pose_unknown": "Part has no pose profile; its pose has not been classified or normalized.",
    "pose_not_validated": "Part's pose profile did not pass; it needs review.",
    "pose_not_target": "Part's pose is not the target pose.",
    "segmentation_needs_review": (
        "Part was cut out of a mesh by face labels, and that segmentation needs review "
        "or did not keep what the source had."
    ),
    "part_file_missing": "Part file is missing.",
    "part_file_changed": "Part file does not match the hash in its record.",
}


def classify_skeleton(part: Mapping[str, Any], target: Mapping[str, Any]) -> tuple[str, list[str]]:
    """Return (compatibility class, reason codes) for the part's skeleton against the target."""
    rig = part.get("rig") or {}
    status = rig.get("status")
    if status == "unrigged":
        return "unknown", ["not_rigged"]
    if status == "rigid_attached":
        return "unknown", ["rigid_attachment_unsupported"]
    if status == "invalid":
        return "incompatible", ["weights_missing"]
    if status != "skinned":
        return "unknown", ["rig_status_unknown"]

    target_prints = [target.get(key) for key in
                     ("fingerprint_version", "skeleton_fingerprint", "bind_pose_fingerprint")]
    deform_bones = [bone for bone in target.get("bones", []) if bone.get("use_deform")]
    if not all(target_prints) or not deform_bones:
        return "unknown", ["target_fingerprints_missing"]
    part_prints = [rig.get(key) for key in
                   ("fingerprint_version", "skeleton_fingerprint", "bind_pose_fingerprint")]
    if not all(part_prints):
        return "unknown", ["fingerprints_missing"]
    if part_prints[0] != target_prints[0]:
        return "unknown", ["fingerprint_version_mismatch"]

    reasons = []
    if part_prints[1] != target_prints[1]:
        reasons.append("skeleton_structure_mismatch")
    if part_prints[2] != target_prints[2]:
        reasons.append("bind_pose_mismatch")
    return ("incompatible", reasons) if reasons else ("exact", [])


def missing_requirements(
    part: Mapping[str, Any],
    target: Mapping[str, Any],
    *,
    require_pose_profile: bool,
    file_state: str | None,
) -> list[str]:
    """Reason codes for everything else the assembler needs to know about a part."""
    reasons = []
    if part.get("category") in (None, "unknown"):
        reasons.append("category_unknown")
    rig = part.get("rig") or {}
    if rig.get("status") == "skinned" and rig.get("weight_status") != "valid":
        reasons.append("weights_partial")

    transform = part.get("transform") or {}
    coordinate_system = transform.get("coordinate_system")
    if not coordinate_system or not target.get("coordinate_system"):
        reasons.append("coordinate_system_unknown")
    elif coordinate_system != target["coordinate_system"]:
        reasons.append("coordinate_system_mismatch")
    part_scale, target_scale = transform.get("unit_scale"), target.get("unit_scale")
    if part_scale is None or target_scale is None:
        reasons.append("unit_scale_unknown")
    elif abs(part_scale - target_scale) > UNIT_SCALE_TOLERANCE:
        reasons.append("unit_scale_mismatch")

    if require_pose_profile:
        if not part.get("pose_profile_id"):
            reasons.append("pose_unknown")
        elif part.get("pose_status") != "passed":
            reasons.append("pose_not_validated")
        elif transform.get("pose") != TARGET_POSE:
            reasons.append("pose_not_target")
    # A part cut out by face labels is taken only when nothing sent it to review.
    segmentation = part.get("segmentation") or {}
    if segmentation.get("label") is not None and (
            segmentation.get("review_required", True)
            or (segmentation.get("preservation") or {}).get("result") != "passed"):
        reasons.append("segmentation_needs_review")
    if file_state in ("missing", "changed"):
        reasons.append(f"part_file_{file_state}")
    return reasons


def evaluate_part(
    part: Mapping[str, Any],
    target: Mapping[str, Any],
    *,
    require_pose_profile: bool = True,
    file_state: str | None = None,
) -> dict[str, Any]:
    """Build one entry of an assembly plan's `parts` list.

    `file_state` is "ok", "missing" or "changed" when the caller checked the
    part file against its recorded hash, None when it did not.
    """
    compatibility_class, codes = classify_skeleton(part, target)
    codes = codes + missing_requirements(
        part, target, require_pose_profile=require_pose_profile, file_state=file_state
    )
    accepted = compatibility_class in ACCEPTED_CLASSES and not codes
    transform = part.get("transform") or {}
    return {
        "part_id": part["part_id"],
        "source_asset_id": part.get("source_asset_id"),
        "file": dict(part["file"]) if part.get("file") else None,
        "pose_profile_id": part.get("pose_profile_id"),
        "category": part.get("category") or "unknown",
        "subcategory": part.get("subcategory"),
        "accepted": accepted,
        "compatibility_class": compatibility_class,
        # A skinned part is placed by its binding to the shared skeleton.
        "attachment_anchor": SKELETON_ANCHOR if accepted else None,
        "local_transform": transform.get("matrix_world") if accepted else None,
        "reason_codes": codes,
        "reasons": [REASONS[code] for code in codes],
    }


def assembly_id(target_profile_id: str, part_ids: Sequence[str], require_pose_profile: bool) -> str:
    key = "|".join([POLICY_VERSION, str(require_pose_profile), target_profile_id,
                    *sorted(part_ids)])
    return "assembly-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def build_plan(
    parts: Sequence[Mapping[str, Any]],
    target: Mapping[str, Any],
    *,
    require_pose_profile: bool = True,
    file_states: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate every part against the target and return an assembly plan.

    The plan is "planned" only when there is at least one part and every part
    was accepted. One rejected part rejects the plan: the caller asked for that
    combination, and a plan that silently left a part out would not be it.
    """
    part_ids = [part["part_id"] for part in parts]
    duplicates = sorted({part_id for part_id in part_ids if part_ids.count(part_id) > 1})
    if duplicates:
        raise ValueError("Part listed more than once: " + ", ".join(duplicates))
    states = file_states or {}
    entries = [
        evaluate_part(part, target, require_pose_profile=require_pose_profile,
                      file_state=states.get(part["part_id"]))
        for part in sorted(parts, key=lambda part: part["part_id"])
    ]
    accepted = sum(1 for entry in entries if entry["accepted"])
    warnings = []
    if not entries:
        warnings.append("No parts were given.")
    if not require_pose_profile:
        warnings.append(
            "Experimental override: parts were not required to have a passed pose profile. "
            "Equal bind-pose fingerprints are the only evidence that their poses agree. "
            "This is a diagnostic plan, not a production assembly."
        )
    return {
        "schema_version": PLAN_SCHEMA_VERSION,
        "assembly_id": assembly_id(target["skeleton_profile_id"], part_ids, require_pose_profile),
        "compatibility_policy_version": POLICY_VERSION,
        "policy": {
            "accepted_classes": list(ACCEPTED_CLASSES),
            "require_pose_profile": require_pose_profile,
            "experimental_override": not require_pose_profile,
        },
        "target_skeleton_profile_id": target["skeleton_profile_id"],
        "target_fingerprint_version": target.get("fingerprint_version"),
        "target_skeleton_fingerprint": target.get("skeleton_fingerprint"),
        "target_bind_pose_fingerprint": target.get("bind_pose_fingerprint"),
        # Kept so that files read back later can be compared with the target within
        # tolerance; a fingerprint can only be compared exactly.
        "target_rest_matrices": profile_rest_matrices(target) if target.get("bones") else None,
        "parts": entries,
        "summary": {"part_count": len(entries), "accepted": accepted,
                    "rejected": len(entries) - accepted},
        "status": "planned" if entries and accepted == len(entries) else "rejected",
        "validation": None,
        "warnings": warnings,
    }
