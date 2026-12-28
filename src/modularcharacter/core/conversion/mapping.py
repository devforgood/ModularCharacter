"""Which bone of one skeleton answers to which of another, where the two have other bones
(docs/CONVERTIBLE.md section 5).

A person says it, in a mapping file. What the pose classifier found of arms and legs is a
check that a file, or equal names, can fail and never pass by; matching by structure and
position only drafts a file for a person to correct. No pair is made because of a name.
Standard library only.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.conversion.record import (
    ConversionError,
    limb_change,
    limbs_by_bone,
    marks_of,
)
from modularcharacter.core.export.naming import same_unreal_names
from modularcharacter.core.rigging.fingerprint import (
    deform_parents,
    profile_bones,
    profile_rest_matrices,
)
from modularcharacter.core.rigging.stray import limb_bones

MAPPING_SCHEMA_VERSION = "1.0"
DROP = "drop"
_DOCUMENT_KEYS = {"schema_version", "source_skeleton_profile_id", "target_skeleton_profile_id",
                  "reviewed_by", "bones"}
# What a draft says of its guesses. A person reads it; it is ignored here.
_EVIDENCE_KEYS = {"role", "distance", "names_equal"}
_BONE_KEYS = {"source", "target", "policy", "note"} | _EVIDENCE_KEYS
# How near a landmark a bone has to rest to be the bone of that joint, in shares of the
# skeleton's height. Landmarks are the places of bones, rounded to six decimals.
_AT_JOINT = 1e-5
_NOT_REVIEWED = ("reviewed_by is empty; a person has to go through the bones and put their "
                 "name there")


class MappingError(ConversionError):
    """A mapping file that cannot be used as it is."""


def parse_mapping(document: Any, source: Mapping[str, Any], target: Mapping[str, Any]
                  ) -> dict[str, dict[str, Any]]:
    """The bones of a mapping file (schemas/bone-mapping.schema.json) by source bone:
    `{"target": name or None, "policy", "note"}`. `source` and `target` are the skeleton
    profiles it has to be for."""
    if not isinstance(document, Mapping):
        raise MappingError("it is not a JSON object")
    if document.get("schema_version") != MAPPING_SCHEMA_VERSION:
        raise MappingError(f"schema_version is {document.get('schema_version')!r}, "
                           f"expected {MAPPING_SCHEMA_VERSION!r}")
    if unknown := sorted(set(document) - _DOCUMENT_KEYS):
        raise MappingError("unknown entries " + ", ".join(unknown))
    for whose, profile in (("source", source), ("target", target)):
        given, wanted = document.get(f"{whose}_skeleton_profile_id"), profile["skeleton_profile_id"]
        if given != wanted:
            raise MappingError(f"its {whose} skeleton is {given}, and here it is {wanted}")
    reviewer = document.get("reviewed_by")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise MappingError(_NOT_REVIEWED)
    listed = document.get("bones")
    if not isinstance(listed, list) or not listed:
        raise MappingError("it lists no bones")
    ours, theirs = (deform_parents(profile_bones(profile)) for profile in (source, target))
    found: dict[str, dict[str, Any]] = {}
    for number, bone in enumerate(listed, 1):
        if not isinstance(bone, Mapping):
            raise MappingError(f"bone {number} is not a JSON object")
        if unknown := sorted(set(bone) - _BONE_KEYS):
            raise MappingError(f"bone {number} has unknown entries " + ", ".join(unknown))
        name = bone.get("source")
        if not isinstance(name, str) or name not in ours:
            raise MappingError(f"bone {number}: the garment's skeleton has no deform bone {name}")
        if name in found:
            raise MappingError(f"{name} is listed more than once")
        if "target" not in bone:
            raise MappingError(f"{name}: no target is given; null says that there is none")
        other, policy, note = bone["target"], bone.get("policy"), bone.get("note")
        if other is not None and (not isinstance(other, str) or other not in theirs):
            raise MappingError(f"{name}: the target skeleton has no deform bone {other}")
        if other is None and policy != DROP:
            raise MappingError(f"{name} has no counterpart, which needs the policy {DROP!r}: "
                               "its vertices then follow the body")
        if other is not None and policy is not None:
            raise MappingError(f"{name} has a counterpart, so it takes no policy")
        if not isinstance(note, (str, type(None))):
            raise MappingError(f"{name}: note is not a text")
        found[name] = {"target": other, "policy": policy, "note": note}
    return found


def mapped_skeletons(document: Any) -> tuple[str, str]:
    """The profile IDs of the garment's skeleton and the target's that a mapping file a
    person went through is for. Its bones are read by `parse_mapping`, with the skeletons."""
    if not isinstance(document, Mapping):
        raise MappingError("it is not a JSON object")
    if document.get("schema_version") != MAPPING_SCHEMA_VERSION:
        raise MappingError(f"schema_version is {document.get('schema_version')!r}, "
                           f"expected {MAPPING_SCHEMA_VERSION!r}")
    if not str(document.get("reviewed_by") or "").strip():
        raise MappingError(_NOT_REVIEWED)
    source, target = (document.get(f"{whose}_skeleton_profile_id")
                      for whose in ("source", "target"))
    if not (isinstance(source, str) and source and isinstance(target, str) and target):
        raise MappingError("it does not say which two skeletons it is for")
    return source, target


def limb_roles(profile: Mapping[str, Any], pose_profile: Mapping[str, Any]) -> dict[str, str]:
    """The upper arms, forearms, thighs and calves a pose profile found: role to bone.
    One that cannot be told from another bone at the same joint is left out."""
    parents = deform_parents(profile_bones(profile))
    places = _places(profile)
    if not places:
        return {}
    reach = _AT_JOINT * max(max(place[2] for place in places.values())
                            - min(place[2] for place in places.values()), 1e-9)
    marks = marks_of(pose_profile)
    parameters = pose_profile.get("parameters") or {}
    found: dict[str, str] = {}
    for kind, upper, lower, joint in (("arm", "upper_arm", "forearm", "elbow"),
                                      ("leg", "thigh", "calf", "knee")):
        for side, start in (parameters.get(f"{kind}_bones") or {}).items():
            if start not in parents:
                continue
            found[f"{side}_{upper}"] = start
            mark = marks.get(f"{side}_{joint}")
            # Twist and helper bones can start at the joint too; the hand or the foot hangs
            # on the bone that goes on, so that one has the most bones below it.
            there = sorted(((len(limb_bones(name, parents)), name)
                            for name in limb_bones(start, parents) - {start}
                            if mark and math.dist(places[name], mark) <= reach + 1e-6),
                           reverse=True)
            if there and (len(there) == 1 or there[0][0] > there[1][0]):
                found[f"{side}_{lower}"] = there[0][1]
    return found


def contradictions(pairs: Mapping[str, str | None], source: Mapping[str, Any],
                   source_pose: Mapping[str, Any], target: Mapping[str, Any],
                   target_pose: Mapping[str, Any]) -> list[str]:
    """Where source bone to target bone `pairs` say something else than what was found of
    the arms and legs of both skeletons."""
    ours, theirs = limb_roles(source, source_pose), limb_roles(target, target_pose)
    said, told = [], set()
    for role in sorted(set(ours) & set(theirs)):
        bone, wanted = ours[role], theirs[role]
        if bone in pairs and pairs[bone] != wanted:
            told.add(bone)
            said.append(f"{bone} is the {role.replace('_', ' ')} of the garment's skeleton, and "
                        f"it is given to {pairs[bone] or 'no bone'}; the target's is {wanted}.")
    limbs, others = limbs_by_bone(source, source_pose), limbs_by_bone(target, target_pose)
    for bone, other in pairs.items():
        if other is None or bone in told:
            continue
        if limb_change(limbs[bone], others[other]) in ("opposite_side", "arm_against_leg"):
            said.append(f"{bone} is on the {limbs[bone].replace('_', ' ')} of the garment's "
                        f"skeleton, and it is given to {other} on the target's "
                        f"{others[other].replace('_', ' ')}.")
    return said


def equal_names(source: Mapping[str, Any]) -> dict[str, str]:
    """The pairs of two skeletons with the same bones: each with the one of its name."""
    return {name: name for name in deform_parents(profile_bones(source))}


def propose(source: Mapping[str, Any], source_pose: Mapping[str, Any],
            target: Mapping[str, Any], target_pose: Mapping[str, Any],
            placed: Mapping[str, Any]) -> dict[str, Any]:
    """A mapping file for a person to correct: every deform bone of the source with a guess
    and what it rests on. `placed` is what `place` gave, so that both skeletons stand in one
    place. `reviewed_by` is empty, and such a file is refused.

    The upper arms, forearms, thighs and calves that were found on both are paired. From
    the roots down, the bones below a pair are then paired one to one, the nearest first,
    as they lie to that pair: the garment's are turned so that the bone before it points
    the same way and sized to reach as far, or fingers of an A and a T pose, of a large and
    a small hand, would lie far apart. Bones of a pair have the same found limbs below them,
    so a clavicle is not taken for a neck. Bones that limbs hang on can be skipped on both
    sides, for spines of another number of bones. It is a guess all the same, and
    below a wrong pair everything is wrong."""
    ours, theirs = (deform_parents(profile_bones(profile)) for profile in (source, target))
    factor, offset = placed["scale"]["factor"], placed["offset"]
    height = placed["scale"]["target_height"]
    here = {name: [factor * value + move for value, move in zip(place, offset, strict=True)]
            for name, place in _places(source).items()}
    there = _places(target)
    roles, others = limb_roles(source, source_pose), limb_roles(target, target_pose)
    limbs, other_limbs = limbs_by_bone(source, source_pose), limbs_by_bone(target, target_pose)
    known = {role: (roles[role], others[role]) for role in sorted(set(roles) & set(others))}
    pairs: dict[str, str] = dict(known.values())
    named = {bone: role for role, (bone, _) in known.items()}
    found = {bone for _, bone in known.values()}

    def below(parents: Mapping[str, str | None], above: str | None) -> list[str]:
        return sorted(name for name, parent in parents.items() if parent == above)

    def reaches(parents: Mapping[str, str | None], which: int) -> dict[str, frozenset[str]]:
        """The found limbs at and below every bone."""
        found: dict[str, set[str]] = {name: set() for name in parents}
        for role, pair in known.items():
            at: str | None = pair[which]
            while at is not None:
                found[at].add(role)
                at = parents[at]
        return {name: frozenset(limbs) for name, limbs in found.items()}

    leads, other_leads = reaches(ours, 0), reaches(theirs, 1)
    waiting: list[tuple[str | None, str | None]] = [(None, None), *known.values()]
    while waiting:
        above, over = waiting.pop()
        # Only bones that found limbs hang on are skipped, and no found limb: a finger is no
        # joint of another, and a twist bone of the upper arm is not the hand.
        free, level, skipped = {}, below(theirs, over), 0
        while level:
            free.update(dict.fromkeys(level, skipped))
            level = [name for bone in level if other_leads[bone] and bone not in found
                     for name in below(theirs, bone)]
            skipped += 1
        turn, start, end = _turn(ours, here, above, theirs, there, over)
        size = 1.0
        if above is not None and over is not None:
            wide, wanted = (max((math.dist(at[name], at[top]) for name in below(tree, top)),
                                default=0.0)
                            for tree, at, top in ((ours, here, above), (theirs, there, over)))
            size = wanted / wide if min(wide, wanted) > 0 else 1.0
        near = []
        for bone in below(ours, above):
            if bone in pairs:
                continue
            at = [end[row] + size * _dot(turn[row], [here[bone][axis] - start[axis]
                                                     for axis in range(3)]) for row in range(3)]
            near += [(skipped, math.dist(at, there[name]), bone, name)
                     for name, skipped in free.items()
                     if name not in pairs.values() and leads[bone] == other_leads[name]
                     and limb_change(limbs[bone], other_limbs[name]) is None]
        for *_, bone, name in sorted(near):
            if bone not in pairs and name not in pairs.values():
                pairs[bone] = name
                waiting.append((bone, name))
        # A garment's bone that limbs hang on and that found no pair is skipped as well.
        waiting += [(bone, over) for bone in below(ours, above)
                    if leads[bone] and bone not in pairs]
    bones = []
    for name in _down(ours):
        other = pairs.get(name)
        bones.append({
            "source": name, "target": other, "role": named.get(name),
            "distance": (round(math.dist(here[name], there[other]) / height, 6)
                         if other else None),
            "names_equal": (name == other or bool(same_unreal_names([name, other], bone=True))
                            if other else None)})
    return {"schema_version": MAPPING_SCHEMA_VERSION,
            "source_skeleton_profile_id": source["skeleton_profile_id"],
            "target_skeleton_profile_id": target["skeleton_profile_id"],
            "reviewed_by": "", "bones": bones}


def _places(profile: Mapping[str, Any]) -> dict[str, list[float]]:
    return {name: [row[3] for row in matrix]
            for name, matrix in profile_rest_matrices(profile).items()}


def _turn(ours: Mapping[str, str | None], here: Mapping[str, Sequence[float]],
          above: str | None, theirs: Mapping[str, str | None],
          there: Mapping[str, Sequence[float]], over: str | None
          ) -> tuple[list[list[float]], Sequence[float], Sequence[float]]:
    """What brings places around `above` to places around `over`: the smallest rotation that
    makes the way from the bone before it point alike, and the two bones' places."""
    still = [[float(row == column) for column in range(3)] for row in range(3)]
    if above is None or over is None:
        return still, [0.0] * 3, [0.0] * 3
    start, end = here[above], there[over]
    before, prior = ours[above], theirs[over]
    if before is None or prior is None:
        return still, start, end
    ways = []
    for tip, root in ((start, here[before]), (end, there[prior])):
        length = math.dist(tip, root)
        if length <= 1e-9:
            return still, start, end
        ways.append([(tip[axis] - root[axis]) / length for axis in range(3)])
    a, b = ways
    cosine = _dot(a, b)
    if cosine < 0:  # The two do not lead the same way: nothing to go by.
        return still, start, end
    x, y, z = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    cross = [[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]]
    return ([[still[row][column] + cross[row][column]
              + _dot(cross[row], [cross[k][column] for k in range(3)]) / (1 + cosine)
              for column in range(3)] for row in range(3)], start, end)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _down(parents: Mapping[str, str | None]) -> Sequence[str]:
    """The bones from the roots down, each before what hangs on it."""
    ordered, waiting = [], sorted((name for name in parents if parents[name] is None),
                                  reverse=True)
    while waiting:
        ordered.append(waiting.pop())
        waiting += sorted((name for name in parents if parents[name] == ordered[-1]),
                          reverse=True)
    return ordered
