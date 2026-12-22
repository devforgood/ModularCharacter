"""Part identity, categorisation, diagnostics and metadata records.

`scripts/blender_extract.py` produces a raw description of each extracted mesh;
the functions here turn those into part records (schemas/part.schema.json).
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from typing import Any

from modularcharacter.core.formats import COORDINATE_FRAME, COORDINATE_SYSTEM, PART_CATEGORIES

PART_SCHEMA_VERSION = "1.3"
_PART_HASH_LENGTH = 8


def make_part_id(
    asset_id: str, method: str, object_name: str, material_name: str | None
) -> str:
    """Derive a part ID from what the part was cut from.

    The same asset extracted the same way always yields the same IDs. Names are
    hashed rather than embedded so that any object or material name, in any
    script, gives a short ID that is safe to use as a file name.
    """
    key = "\x1f".join([method, object_name, material_name or ""])
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:_PART_HASH_LENGTH]
    stem = asset_id[len("asset-"):] if asset_id.startswith("asset-") else asset_id
    return f"part-{stem}-{digest}"


def match_category(
    rules: Sequence[Mapping[str, Any]], object_name: str, material_name: str | None
) -> tuple[str, str | None, str | None]:
    """Return (category, subcategory, matching pattern) from the first rule that matches.

    A rule is {"match": glob, "category": name, "subcategory": name or None,
    "applies_to": "object" | "material" | "any"}. Matching is case-insensitive.
    Without a match the category is "unknown": baseline extraction does not guess
    what a mesh is.
    """
    for rule in rules:
        applies_to = rule.get("applies_to", "any")
        candidates = []
        if applies_to in ("object", "any"):
            candidates.append(object_name)
        if applies_to in ("material", "any") and material_name:
            candidates.append(material_name)
        pattern = rule["match"].lower()
        if any(fnmatchcase(candidate.lower(), pattern) for candidate in candidates):
            category = rule["category"]
            if category not in PART_CATEGORIES:
                raise ValueError(f"Unknown part category in rule: {category!r}")
            return category, rule.get("subcategory"), rule["match"]
    return "unknown", None, None


def rig_state(rig: Mapping[str, Any]) -> tuple[str, str]:
    """Return (rig status, weight status) from what the extractor measured.

    A part is "skinned" when an armature deforms it and at least one vertex is
    weighted to one of that armature's bones. Its weights are "valid" when every
    vertex is, "partial" otherwise. This says the weights exist, not that they
    deform well.
    """
    weighted = rig.get("weighted_vertex_count", 0)
    if rig.get("armature"):
        if weighted == 0:
            return "invalid", "missing"
        return "skinned", "valid" if weighted == rig.get("vertex_count") else "partial"
    if rig.get("parent_bone"):
        return "rigid_attached", "missing"
    return "unrigged", "missing"


def diagnose(raw: Mapping[str, Any]) -> list[str]:
    """Describe conditions a reviewer should know about."""
    geometry = raw["geometry"]
    welded = geometry["welded"]
    warnings = []
    if geometry["polygon_count"] == 0:
        return ["Part has no polygons."]
    cut = geometry.get("cut_boundary_edge_count", 0)
    if cut:
        warnings.append(
            f"Splitting by material opened {cut} boundary edges; the part is not closed there."
        )
    other_boundary = welded["boundary_edge_count"] - cut
    if other_boundary > 0:
        warnings.append(f"Part has {other_boundary} open boundary edges from the source mesh.")
    if welded["non_manifold_edge_count"]:
        warnings.append(f"Part has {welded['non_manifold_edge_count']} non-manifold edges.")
    islands = geometry.get("islands", {})
    if islands.get("count", 0) > 1 and islands.get("tiny_count", 0):
        warnings.append(
            f"{islands['tiny_count']} of {islands['count']} islands have fewer than "
            f"{islands['tiny_threshold']} polygons."
        )
    if not raw.get("uv_layers"):
        warnings.append("Part has no UV layers.")
    if not raw.get("materials"):
        warnings.append("Part has no material.")
    rig = raw.get("rig", {})
    status, weights = rig_state(rig)
    if status == "invalid":
        warnings.append("Part has an armature modifier but no vertex is weighted to its bones.")
    elif weights == "partial":
        unweighted = rig["vertex_count"] - rig["weighted_vertex_count"]
        warnings.append(
            f"{unweighted} of {rig['vertex_count']} vertices have no weight on the armature."
        )
    return warnings


def build_part_record(
    raw: Mapping[str, Any],
    *,
    asset_id: str,
    source: Mapping[str, Any],
    unit_scale: float | None,
    category_rules: Sequence[Mapping[str, Any]] = (),
    material_textures: Mapping[str, list] | None = None,
    skeleton_profiles: Mapping[str, Mapping[str, Any]] | None = None,
    pose: Mapping[str, Any] | None = None,
    file_sha256: str | None = None,
) -> dict[str, Any]:
    """Build a part record (schemas/part.schema.json) from one raw extraction result."""
    extraction = raw["extraction"]
    measured = raw["geometry"]
    welded = measured["welded"]
    category, subcategory, matched = match_category(
        category_rules, extraction["object_name"], extraction["material_name"]
    )
    textures = material_textures or {}
    materials = [
        {"name": name, "textures": textures.get(name, [])} for name in raw.get("materials", [])
    ]
    texture_refs = list(dict.fromkeys(
        texture["image"] for material in materials for texture in material["textures"]
    ))
    rig = raw.get("rig", {})
    rig_status, weight_status = rig_state(rig)
    rigged = rig_status in ("skinned", "rigid_attached")
    profile = (skeleton_profiles or {}).get(rig.get("armature") or "", {})
    if not rigged:
        reason = "Part is not rigged."
    elif profile:
        reason = "Not yet compared with a target skeleton; the compatibility gate decides."
    else:
        reason = "Skeleton profile and fingerprints have not been computed."
    # `pose` is what the asset's pose profile says; see core.pose.profile.part_pose.
    # An unknown or unreviewed pose is never treated as a match.
    reasons = [reason]
    if pose is None:
        reasons.append("Pose has not been classified or normalized.")
    elif pose["status"] != "passed":
        reasons.append("Pose profile needs review; the asset is not confirmed to be in A-pose.")
    pose_label = pose["label"] if pose else None

    return {
        "schema_version": PART_SCHEMA_VERSION,
        "part_id": raw["part_id"],
        "category": category,
        "subcategory": subcategory,
        "parent_part_id": None,
        "category_source": {"method": "rule" if matched else "unassigned", "rule": matched},
        "source_asset_id": asset_id,
        "source_objects": [extraction["object_name"]],
        "source_file_sha256": source.get("sha256"),
        "pose_profile_id": pose["pose_profile_id"] if pose else None,
        "pose_status": pose["status"] if pose else None,
        "source": {"file_name": source.get("file_name") or "", "format": source["format"]},
        "extraction": dict(extraction),
        "file": {**raw["file"], "sha256": file_sha256},
        "geometry": {
            "vertex_count": measured["vertex_count"],
            "edge_count": measured["edge_count"],
            "polygon_count": measured["polygon_count"],
            "connected_component_count_raw": measured["connected_component_count"],
            "connected_component_count_welded": welded["connected_component_count"],
            # Boundary and non-manifold counts are the welded ones, so that
            # vertices a format duplicated at UV seams do not read as holes.
            "boundary_edge_count": welded["boundary_edge_count"],
            "non_manifold_edge_count": welded["non_manifold_edge_count"],
            "is_manifold": (
                measured["polygon_count"] > 0
                and welded["boundary_edge_count"] == 0
                and welded["non_manifold_edge_count"] == 0
            ),
            "boundary_edge_count_raw": measured["boundary_edge_count"],
            "non_manifold_edge_count_raw": measured["non_manifold_edge_count"],
            "cut_boundary_edge_count": measured.get("cut_boundary_edge_count", 0),
            "weld_tolerance": welded["tolerance"],
            "welded_vertex_count": welded["vertex_count"],
            "islands": measured.get("islands"),
            **({"triangulated": measured["triangulated"]} if "triangulated" in measured else {}),
            "bounds_local": measured["bounds_local"],
            "bounds_world": measured["bounds_world"],
        },
        "transform": {
            "coordinate_system": COORDINATE_SYSTEM,
            "coordinate_frame": dict(COORDINATE_FRAME),
            "unit_scale": unit_scale,
            "origin": raw["transform"]["origin"],
            "rotation_quaternion": raw["transform"]["rotation_quaternion"],
            "scale": raw["transform"]["scale"],
            "matrix_world": raw["transform"]["matrix_world"],
            "pose": pose_label,
        },
        "attributes": {
            "uv_layers": list(raw.get("uv_layers", [])),
            "material_refs": [material["name"] for material in materials],
            "texture_refs": texture_refs,
            "vertex_groups": list(raw.get("vertex_groups", [])),
            "shape_keys": list(raw.get("shape_keys", [])),
            "shape_key_details": list(raw.get("shape_key_details", [])),
            "materials": materials,
        },
        "rig": {
            "status": rig_status,
            "armature_id": rig.get("armature"),
            "parent_bone": rig.get("parent_bone"),
            "skeleton_profile_id": profile.get("skeleton_profile_id"),
            "fingerprint_version": profile.get("fingerprint_version"),
            "skeleton_fingerprint": profile.get("skeleton_fingerprint"),
            "bind_pose_fingerprint": profile.get("bind_pose_fingerprint"),
            "pose": pose_label if rigged else None,
            "weight_status": weight_status,
            "weighted_vertex_count": rig.get("weighted_vertex_count", 0),
            "conversion": None,
        },
        "segmentation": {
            "method": extraction["method"],
            "model": None,
            "confidence": None,
            "review_required": category == "unknown",
            "mask_domain": "face" if extraction["method"] == "material" else "object",
        },
        # Fail closed: compatibility is relative to a target skeleton, so a part
        # is not eligible for assembly until the gate has compared it with one.
        "compatibility": {
            "class": "unknown",
            "policy_version": None,
            "accepted_for_same_skeleton_mvp": False,
            "reasons": reasons,
        },
        "export": {"status": "not_exported", "format": None, "path": None},
        "warnings": diagnose(raw),
    }
