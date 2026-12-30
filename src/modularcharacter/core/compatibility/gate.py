"""Same-skeleton compatibility gate (docs/COMPATIBILITY.md).

Compares part records with one target skeleton profile and builds an assembly
plan (schemas/assembly-plan.schema.json). The gate fails closed: a part is
accepted only when its skeleton matches the target exactly and everything the
assembler relies on is known. Anything missing is a reason to reject, never a
reason to assume.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from modularcharacter.core.approval.records import kind_of
from modularcharacter.core.assembly.anchors import BONE_ANCHOR, scene_transform
from modularcharacter.core.conversion.record import (
    record_problem,
    summary,
    transferred_sentence,
)
from modularcharacter.core.rigging.fingerprint import (
    FINGERPRINT_VERSION,
    deform_parents,
    profile_bones,
    profile_rest_matrices,
    same_bind_pose,
    structure_difference,
)
from modularcharacter.core.validation.deformation import body_bones, skeleton_size

PLAN_SCHEMA_VERSION = "1.17"
POLICY_VERSION = "same-skeleton-v2"
ACCEPTED_CLASSES = ("exact",)
SKELETON_ANCHOR = "skeleton"
# The class of a rigid part a person gave an anchor for. It has no skeleton to compare.
ANCHORED = "anchored"
# The class of a garment whose skin weights were taken from a body on the target skeleton
# (core.conversion). Its fingerprints are the target's, and it is still never `exact`.
CONVERTED = "converted"
# The class of a garment on a skeleton with other bones for which a person's mapping file was
# given. It is rejected as before; only the next step is known.
CONVERTIBLE = "convertible"
RIGID_STATUSES = ("unrigged", "rigid_attached")
TARGET_POSE = "a_pose"
UNIT_SCALE_TOLERANCE = 1e-9
# A skeleton this many times as high as the other, or more, is said to be of another size.
# Uncalibrated, and no more than a word for a figure that is given with it: the ratios of
# real characters run on without a gap from 1.0 to 1.4 (docs/REAL_CHARACTER_RESULTS.md).
SIZE_BAND = 1.1

REASONS = {
    # the skeleton comparison could not be made
    "not_rigged": "Part is not bound to a skeleton, and no anchor says where it belongs.",
    "rig_status_unknown": "Part's rig status is unknown.",
    "rigid_attachment_unsupported": (
        "Part is parented to a bone without skin weights, and no anchor says where it belongs."
    ),
    "fingerprints_missing": "Part has no skeleton fingerprints.",
    "target_fingerprints_missing": "Target skeleton has no usable fingerprints.",
    "fingerprint_version_mismatch": (
        "Part and target were fingerprinted with different algorithm versions."
    ),
    "fingerprint_version_unsupported": (
        "Part and target were fingerprinted with a version this tool no longer computes; "
        "extract the assets again."
    ),
    # an anchor was given and cannot be used
    "anchor_not_applicable": (
        "An anchor was given for a part that is not rigid: its own binding places it."
    ),
    "anchor_bone_unknown": "The target skeleton has no bone with the anchor's name.",
    "anchor_bone_not_deform": (
        "The anchor's bone deforms nothing, so an export may leave it out."
    ),
    "anchor_without_skeleton": (
        "No skinned part is planned with the anchored one; the shared skeleton comes from one."
    ),
    # the comparison was made and failed
    "weights_missing": "Part has an armature but no vertex is weighted to it.",
    "skeleton_structure_mismatch": "Deform bone names or hierarchy differ from the target.",
    "bind_pose_mismatch": "Deform bones rest in different places than the target's.",
    "skeleton_size_mismatch": "The skeleton is of another size than the target's.",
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
    # a person's mapping file was given for the part's skeleton (docs/CONVERSION.md)
    "conversion_required": (
        "A mapping file says which of its bones answer to the target's: `convert --mapping` "
        "can fit this garment, for a person to review."
    ),
    # the part's skin weights were converted (docs/CONVERSION.md)
    "conversion_needs_review": (
        "Part's skin weights were taken from another body, and nobody approved that "
        "(`approve <its workspace> --subject conversion`)."
    ),
    "conversion_record_missing": "The record of the part's conversion is not in its workspace.",
    "conversion_record_unsupported": (
        "The record of the part's conversion is of a kind this tool does not read."
    ),
    "conversion_record_mismatch": "The record of the part's conversion is not of this part file.",
    "conversion_failed": "The part's conversion failed.",
    "part_file_missing": "Part file is missing.",
    "part_file_changed": "Part file does not match the hash in its record.",
}


def classify_skeleton(
    part: Mapping[str, Any], target: Mapping[str, Any],
    rest: Mapping[str, Any] | None = None, match: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """Return (compatibility class, reason codes) for the part's skeleton against the target.

    `rest` holds the deform bones' rest transforms of the part's skeleton profile, by
    name. With them, a bind pose whose fingerprint differs is compared within
    tolerance: the same rig read from another file comes back a little moved, and a
    hash cannot tell that from a different rig. `match` gets how the bind pose agreed.
    """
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
    # Files are fingerprinted again when they are assembled, with the current
    # algorithm. Records of an older one would agree here and fail there.
    if part_prints[0] != FINGERPRINT_VERSION:
        return "unknown", ["fingerprint_version_unsupported"]

    reasons = []
    if part_prints[1] != target_prints[1]:
        reasons.append("skeleton_structure_mismatch")
    if part_prints[2] == target_prints[2]:
        if match is not None:
            match["by"] = "fingerprint"
    elif rest and not reasons:
        same, difference = same_bind_pose(rest, profile_rest_matrices(target))
        if match is not None and difference is not None:
            match.update(by="tolerance", position_error=difference["position_error"],
                         axis_error=difference["axis_error"], bone=difference["worst_bone"],
                         target_height=difference["height"])
        if not same:
            reasons.append("bind_pose_mismatch")
    else:
        reasons.append("bind_pose_mismatch")
    return ("incompatible", reasons) if reasons else ("exact", [])


def classify_conversion(
    part: Mapping[str, Any], target: Mapping[str, Any], rest: Mapping[str, Any] | None,
    match: dict[str, Any], conversion: Mapping[str, Any] | None,
    approvals: Mapping[str, Mapping[str, Any]], used: list[Mapping[str, Any]],
) -> tuple[str, list[str]]:
    """Return (compatibility class, reason codes) for a part whose skin weights were
    converted. `conversion` is the conversion record of its workspace, None without one.

    Looked at before the fingerprints: those are the target's, because the part is bound
    to a copy of the target's skeleton, and do not say that its weights were replaced."""
    problem = record_problem(part, conversion)
    if problem is not None:
        return "incompatible" if problem == "conversion_failed" else "unknown", [problem]
    compatibility_class, codes = classify_skeleton(part, target, rest, match)
    if compatibility_class != "exact":      # converted for another skeleton than this one
        return compatibility_class, codes
    if "conversion" not in approvals:
        return CONVERTED, ["conversion_needs_review"]
    used.append(approvals["conversion"])
    return CONVERTED, []


def compare_sizes(skeleton: Mapping[str, Any], target: Mapping[str, Any]
                  ) -> dict[str, float] | None:
    """How high the deform bones of a skeleton profile stand and those of the target, in
    scene units, and the first as a multiple of the second; None when one has no size.

    Bones far away from the body do not count: a point for gunfire metres under the
    floor is no part of a character's height."""
    heights = []
    for profile in (skeleton, target):
        origins = {name: [row[3] for row in matrix]
                   for name, matrix in profile_rest_matrices(profile).items()}
        kept = body_bones(deform_parents(profile_bones(profile)), origins)
        heights.append(skeleton_size([origins[name] for name in sorted(kept)]))
    height, target_height = heights
    if min(heights) <= 0:
        return None
    return {"height": round(height, 6), "target_height": round(target_height, 6),
            "ratio": round(height / target_height, 6)}


BONES_NAMED = 6


def difference_text(entry: Mapping[str, Any]) -> str | None:
    """What a plan entry says of where its skeleton differs from the target's, or None when
    it does not or nothing was measured."""
    told = [said for said in (_bones_text(entry), _size_text(entry)) if said]
    return " ".join(told) or None


def _size_text(entry: Mapping[str, Any]) -> str | None:
    size = entry.get("skeleton_size")
    if not size or "skeleton_size_mismatch" not in (entry.get("reason_codes") or []):
        return None
    return (f"The skeleton is {size['ratio']:.3g} times as high as the target's "
            f"({size['height']:.4g} against {size['target_height']:.4g} scene units).")


def _bones_text(entry: Mapping[str, Any]) -> str | None:
    def named(bones: Sequence[str]) -> str:
        more = len(bones) - BONES_NAMED
        return ", ".join(bones[:BONES_NAMED]) + (f" and {more} more" if more > 0 else "")

    codes = entry.get("reason_codes") or []
    if "skeleton_structure_mismatch" in codes:
        difference = entry.get("skeleton_difference")
        if not difference:
            return None
        told = []
        if difference["missing"]:
            told.append(f"missing {len(difference['missing'])} "
                        f"({named(difference['missing'])})")
        if difference["extra"]:
            told.append(f"not in the target {len(difference['extra'])} "
                        f"({named(difference['extra'])})")
        if difference["reparented"]:
            told.append(f"on another parent {len(difference['reparented'])} ("
                        + named([f"{bone['bone']} on {bone['parent'] or 'nothing'}, in the target "
                                 f"on {bone['target_parent'] or 'nothing'}"
                                 for bone in difference["reparented"]]) + ")")
        return "Deform bones: " + "; ".join(told) + "." if told else None
    match = entry.get("bind_pose_match") or {}
    if "bind_pose_mismatch" in codes and "position_error" in match:
        height = match.get("target_height")
        return (f"The same bones, resting up to {match['position_error']:.4g} scene units apart"
                + (f" ({match['position_error'] / height:.2%} of the target's height)"
                   if height else "")
                + (f", furthest at {match['bone']}" if match.get("bone") else "")
                + f"; their axes differ by up to {match['axis_error']:.4g}.")
    return None


def classify_anchor(anchor: Mapping[str, Any], target: Mapping[str, Any],
                    skeleton_planned: bool) -> tuple[str, list[str]]:
    """Return (compatibility class, reason codes) for a rigid part with an anchor."""
    bones = {bone["name"]: bone for bone in target.get("bones", [])}
    if not all(target.get(key) for key in
               ("fingerprint_version", "skeleton_fingerprint", "bind_pose_fingerprint")
               ) or not any(bone.get("use_deform") for bone in bones.values()):
        return "unknown", ["target_fingerprints_missing"]
    if anchor["bone"] not in bones:
        return "unknown", ["anchor_bone_unknown"]
    if not bones[anchor["bone"]].get("use_deform"):
        return "unknown", ["anchor_bone_not_deform"]
    if not skeleton_planned:
        return ANCHORED, ["anchor_without_skeleton"]
    return ANCHORED, []


def missing_requirements(
    part: Mapping[str, Any],
    target: Mapping[str, Any],
    *,
    require_pose_profile: bool,
    file_state: str | None,
    approvals: Mapping[str, Mapping[str, Any]] | None = None,
    used: list[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Reason codes for everything else the assembler needs to know about a part.

    `approvals` holds, by subject, a person's standing approval of a review this
    part was sent to (core.approval). It answers "needs review" and nothing
    else: not a missing profile, a wrong pose or a part that lost what its
    source had. Approvals that decided something are appended to `used`.
    """
    reasons = []
    approvals = approvals or {}
    used = used if used is not None else []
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
        elif part.get("pose_status") != "passed" and not (
                part.get("pose_status") == "needs_review" and "pose" in approvals):
            reasons.append("pose_not_validated")
        elif transform.get("pose") != TARGET_POSE:
            reasons.append("pose_not_target")
        elif part.get("pose_status") != "passed":
            used.append(approvals["pose"])
    # A part cut out by face labels is taken only when nothing sent it to review.
    segmentation = part.get("segmentation") or {}
    if segmentation.get("label") is not None:
        kept = (segmentation.get("preservation") or {}).get("result") == "passed"
        review = segmentation.get("review_required", True)
        if not kept or (review and not (
                segmentation.get("review_required") is True and "segmentation" in approvals)):
            reasons.append("segmentation_needs_review")
        elif review:
            used.append(approvals["segmentation"])
    if file_state in ("missing", "changed"):
        reasons.append(f"part_file_{file_state}")
    return reasons


def approval_entry(approval: Mapping[str, Any]) -> dict[str, Any]:
    """An approval as a plan keeps it."""
    return {**{key: approval.get(key) for key in (
        "approval_id", "subject", "reviewer", "approved_at", "accepted")},
        "kind": kind_of(approval)}


def evaluate_part(
    part: Mapping[str, Any],
    target: Mapping[str, Any],
    *,
    require_pose_profile: bool = True,
    file_state: str | None = None,
    approvals: Mapping[str, Mapping[str, Any]] | None = None,
    rest: Mapping[str, Any] | None = None,
    anchor: Mapping[str, Any] | None = None,
    skeleton_planned: bool = True,
    skeleton: Mapping[str, Any] | None = None,
    conversion: Mapping[str, Any] | None = None,
    mapped: bool = False,
) -> dict[str, Any]:
    """Build one entry of an assembly plan's `parts` list.

    `file_state` is "ok", "missing" or "changed" when the caller checked the
    part file against its recorded hash, None when it did not. `approvals` are
    the standing approvals of reviews of this part's asset, by subject. `anchor` is
    what a person said about where this part is attached (core.assembly.anchors);
    `skeleton_planned` whether a skinned part is planned with it. `skeleton` is the part's
    skeleton profile: it accepts nothing, and says how the skeleton of a rejected part
    differs, in its bones and in its size. `conversion` is the conversion record in the
    workspace of a part that says its skin weights were converted; the standing `approvals`
    of such a part are of its conversion and of the pose of the target it now rests in.
    `mapped` says that a person's mapping file leads from the part's skeleton to the target.
    """
    match: dict[str, Any] = {}
    approvals = approvals or {}
    used: list[Mapping[str, Any]] = []
    converted = bool((part.get("rig") or {}).get("conversion"))
    rigid = (part.get("rig") or {}).get("status") in RIGID_STATUSES
    if anchor is not None and rigid:
        compatibility_class, codes = classify_anchor(anchor, target, skeleton_planned)
        # What a pose profile answers, whether the bones of two assets rest in one pose,
        # is not asked of a part without bones: its place is given on the target's.
        require_pose_profile = False
    else:
        if converted:
            compatibility_class, codes = classify_conversion(
                part, target, rest, match, conversion, approvals, used)
        else:
            compatibility_class, codes = classify_skeleton(part, target, rest, match)
        if anchor is not None:
            codes = codes + ["anchor_not_applicable"]
    difference = (structure_difference(profile_bones(skeleton), profile_bones(target))
                  if skeleton and "skeleton_structure_mismatch" in codes else None)
    size = (compare_sizes(skeleton, target)
            if skeleton and compatibility_class in ("exact", CONVERTED, "incompatible")
            else None)
    # Said of a part that is rejected already, so that "rests in different places" can be
    # told from "is twice as large". It never rejects one by itself.
    if (size and {"skeleton_structure_mismatch", "bind_pose_mismatch"} & set(codes)
            and not 1 / SIZE_BAND < size["ratio"] < SIZE_BAND):
        codes = codes + ["skeleton_size_mismatch"]
    if (mapped and not converted and compatibility_class == "incompatible"
            and "skeleton_structure_mismatch" in codes and part.get("category") == "clothing"):
        compatibility_class, codes = CONVERTIBLE, codes + ["conversion_required"]
    codes = codes + missing_requirements(
        part, target, require_pose_profile=require_pose_profile, file_state=file_state,
        approvals=approvals, used=used,
    )
    accepted = compatibility_class in (*ACCEPTED_CLASSES, ANCHORED, CONVERTED) and not codes
    if accepted and converted:
        # What the garment rested on where it came from, it still rests on.
        known = {approval["approval_id"] for approval in used}
        used += [approval for approval in conversion["source"].get("approvals") or []
                 if approval["approval_id"] not in known]
    anchored = accepted and compatibility_class == ANCHORED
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
        # A skinned part is placed by its binding to the shared skeleton, a rigid one
        # by the anchor a person gave; `anchor` is that anchor as it was given.
        "attachment_anchor": (BONE_ANCHOR if anchored else SKELETON_ANCHOR) if accepted else None,
        "anchor": dict(anchor) if anchor is not None else None,
        "local_transform": (scene_transform(anchor, profile_rest_matrices(target)) if anchored
                            else transform.get("matrix_world")) if accepted else None,
        "reason_codes": codes,
        "reasons": [REASONS[code] for code in codes],
        # How the bind pose was found to agree, or how far apart it is.
        "bind_pose_match": match or None,
        # Which deform bones differ, when names or hierarchy do.
        "skeleton_difference": difference,
        # How high both skeletons stand, whether or not the part fits.
        "skeleton_size": size,
        # Reviews a person approved, without which this part would have been rejected.
        "approvals": [approval_entry(approval) for approval in used] if accepted else [],
        # What the skin weights were taken from, for a part they were converted for.
        "conversion": (summary(conversion) if compatibility_class == CONVERTED else None),
    }


def approval_kind_warnings(kinds: Iterable[str]) -> list[str]:
    """What has to be said of approvals that are not a person's own review."""
    kinds = list(kinds)
    warnings = []
    for kind, text in (
            ("development", "development approvals, entered while developing or testing. "
                            "Nobody signed off; this is not a production result."),
            ("delegated", "delegated approvals: a tool or agent decided for a person."),
            ("unrecorded", "approvals from before kinds were recorded; it is not known "
                           "whether a person reviewed.")):
        if kind in kinds:
            warnings.append(f"Rests on {kinds.count(kind)} {text}")
    return warnings


def assembly_id(target_profile_id: str, part_ids: Sequence[str], require_pose_profile: bool,
                approval_ids: Sequence[str] = (),
                anchors: Mapping[str, Mapping[str, Any]] | None = None,
                conversion_ids: Sequence[str] = ()) -> str:
    # A plan that rests on approvals is another plan than the one without them, and so
    # is one that puts a part elsewhere. What a note says changes nothing.
    placed = [json.dumps([part_id, anchor["bone"], anchor["space"], anchor["transform"]])
              for part_id, anchor in sorted((anchors or {}).items())]
    key = "|".join([POLICY_VERSION, str(require_pose_profile), target_profile_id,
                    *sorted(part_ids), *sorted(set(approval_ids)), *placed,
                    *sorted(set(conversion_ids))])
    return "assembly-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def build_plan(
    parts: Sequence[Mapping[str, Any]],
    target: Mapping[str, Any],
    *,
    require_pose_profile: bool = True,
    file_states: Mapping[str, str] | None = None,
    approvals: Mapping[str, Mapping[str, Mapping[str, Any]]] | None = None,
    rests: Mapping[str, Mapping[str, Any]] | None = None,
    anchors: Mapping[str, Mapping[str, Any]] | None = None,
    skeletons: Mapping[str, Mapping[str, Any]] | None = None,
    conversions: Mapping[str, Mapping[str, Any]] | None = None,
    mapped: Collection[str] = (),
) -> dict[str, Any]:
    """Evaluate every part against the target and return an assembly plan.

    `rests` has, by part ID, the rest transforms of the part's skeleton profile,
    `anchors` the anchors a person gave for rigid parts, and `skeletons` the profiles
    themselves, which only tell a rejected part's bones from the target's. `conversions`
    has the conversion records of the parts whose skin weights were converted, and `mapped`
    the IDs of the parts for whose skeleton a person's mapping file was given.

    The plan is "planned" only when there is at least one part and every part
    was accepted. One rejected part rejects the plan: the caller asked for that
    combination, and a plan that silently left a part out would not be it.
    """
    part_ids = [part["part_id"] for part in parts]
    duplicates = sorted({part_id for part_id in part_ids if part_ids.count(part_id) > 1})
    if duplicates:
        raise ValueError("Part listed more than once: " + ", ".join(duplicates))
    # One file under two IDs is the same mesh twice. Only an anchored part can be meant
    # so: its anchor puts each copy somewhere else.
    by_file: dict[str, list[str]] = {}
    for part in parts:
        digest = (part.get("file") or {}).get("sha256")
        if digest and part["part_id"] not in (anchors or {}):
            by_file.setdefault(digest, []).append(part["part_id"])
    if same := sorted(sorted(ids) for ids in by_file.values() if len(ids) > 1):
        raise ValueError("The same part file is planned more than once: "
                         + "; ".join(" and ".join(ids) for ids in same))
    states = file_states or {}
    approvals = approvals or {}     # part ID -> subject -> standing approval
    anchors = {part_id: anchors[part_id] for part_id in part_ids if part_id in (anchors or {})}
    skeleton_planned = any((part.get("rig") or {}).get("status") == "skinned" for part in parts)
    entries = [
        evaluate_part(part, target, require_pose_profile=require_pose_profile,
                      file_state=states.get(part["part_id"]),
                      approvals=approvals.get(part["part_id"]),
                      rest=(rests or {}).get(part["part_id"]),
                      anchor=anchors.get(part["part_id"]), skeleton_planned=skeleton_planned,
                      skeleton=(skeletons or {}).get(part["part_id"]),
                      conversion=(conversions or {}).get(part["part_id"]),
                      mapped=part["part_id"] in mapped)
        for part in sorted(parts, key=lambda part: part["part_id"])
    ]
    accepted = sum(1 for entry in entries if entry["accepted"])
    warnings = []
    if not entries:
        warnings.append("No parts were given.")
    approved = sorted({approval["approval_id"] for entry in entries
                       for approval in entry["approvals"]})
    if approved:
        warnings.append(
            f"{sum(1 for entry in entries if entry['approvals'])} parts were accepted on a "
            "person's approval of a result that needed review. The checks did not pass "
            "them; the reviewer did.")
        kinds = {approval["approval_id"]: approval["kind"] for entry in entries
                 for approval in entry["approvals"]}
        warnings += approval_kind_warnings(kinds.values())
    anchored = sum(1 for entry in entries if entry["attachment_anchor"] == BONE_ANCHOR)
    if anchored:
        warnings.append(
            f"{anchored} parts are placed by anchors a person gave. That they follow their "
            "bone is checked; that this is where they belong is not.")
    converted = [entry for entry in entries if entry["conversion"]]
    hashes = {part["part_id"]: (part.get("file") or {}).get("sha256") for part in parts}
    for entry in converted:
        body = entry["conversion"]["body"]
        warnings.append(transferred_sentence(entry["part_id"], entry["conversion"]))
        if body["part_id"] not in hashes:
            warnings.append(f"Part {entry['part_id']} is planned without the body "
                            f"{body['part_id']} its weights were taken from; how it sits on "
                            "another was not looked at.")
        elif hashes[body["part_id"]] != body["file_sha256"]:
            warnings.append(f"The body {body['part_id']} changed since part "
                            f"{entry['part_id']} was converted on it.")
    conversion_ids = sorted({entry["conversion"]["conversion_id"] for entry in converted})
    if not require_pose_profile:
        warnings.append(
            "Experimental override: parts were not required to have a passed pose profile. "
            "Equal bind-pose fingerprints are the only evidence that their poses agree. "
            "This is a diagnostic plan, not a production assembly."
        )
    return {
        "schema_version": PLAN_SCHEMA_VERSION,
        "assembly_id": assembly_id(target["skeleton_profile_id"], part_ids,
                                   require_pose_profile, approved, anchors, conversion_ids),
        "compatibility_policy_version": POLICY_VERSION,
        "policy": {
            "accepted_classes": [*ACCEPTED_CLASSES, *([ANCHORED] if anchors else []),
                                 *([CONVERTED] if converted else [])],
            "require_pose_profile": require_pose_profile,
            "experimental_override": not require_pose_profile,
            "approvals_used": approved,
            "conversions_used": conversion_ids,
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
