"""Test poses that move several bones at once, and how alike left and right are weighted.

A bend of one bone at a time does not show what tears or cuts through only when
an arm is raised and its elbow bent. The poses here turn the limbs the pose
classifier finds from positions and hierarchy; bone names are never read, so
there is no table of names to fall out of step with a rig. A rig in which the
limbs are not found gets no compound poses, and the result says so.

Positions are in the scene's coordinate system (Z up). A character faces -Y unless
its toes point the other way. Every angle here is a choice, not a calibrated
value: what the poses show is recorded and judges nothing.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.fingerprint import deform_parents

Vector = tuple[float, float, float]

UP: Vector = (0.0, 0.0, 1.0)
FORWARD: Vector = (0.0, -1.0, 0.0)
BACK: Vector = (0.0, 1.0, 0.0)

# Each pose: a role, how far it turns, and either the direction its limb turns
# toward or the axis it turns about. A turn is given as the limb lies at rest
# and is carried along by the bones above it, as a joint's turn is.
COMPOUND_POSES: tuple[dict[str, Any], ...] = (
    {"name": "arms_raised_elbows_bent", "turns": (
        ("upper_arm", 60.0, "toward", UP), ("forearm", 75.0, "toward", FORWARD))},
    {"name": "arms_forward", "turns": (("upper_arm", 70.0, "toward", FORWARD),)},
    {"name": "crouch", "turns": (
        ("thigh", 70.0, "toward", FORWARD), ("calf", 100.0, "toward", BACK))},
    {"name": "spine_twist", "turns": (("spine", 40.0, "about", UP),)},
)
SIDES = ("left", "right")
_PARALLEL = 1e-6
_TOE_REACH = 0.01             # of skeleton height: toes this far behind the ankle point back
_JOINT_REACH = 0.03           # of skeleton height: bones this close share a joint
_MIRROR_TOLERANCE = 0.02      # of skeleton height, as in the pose classifier
WORST_PAIRS = 5


def _sub(a: Sequence[float], b: Sequence[float]) -> Vector:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _length(v: Sequence[float]) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _unit(v: Sequence[float]) -> Vector | None:
    length = _length(v)
    return None if length <= _PARALLEL else (v[0] / length, v[1] / length, v[2] / length)


def _cross(a: Sequence[float], b: Sequence[float]) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _heads(bones: Sequence[Mapping[str, Any]]) -> dict[str, Vector]:
    return {bone["name"]: tuple(bone["rest_matrix"][row][3] for row in range(3))
            for bone in bones}


def _parents(bones: Sequence[Mapping[str, Any]]) -> dict[str, str | None]:
    return deform_parents([{"name": bone["name"], "parent": bone.get("parent_name"),
                            "use_deform": bone["use_deform"]} for bone in bones])


def _ancestors(name: str, parents: Mapping[str, str | None]) -> list[str]:
    """A bone and the deform bones above it, nearest first."""
    found = [name]
    while parents.get(found[-1]) is not None:
        found.append(parents[found[-1]])
    return found


def limb_roles(bones: Sequence[Mapping[str, Any]],
               classification: Mapping[str, Any]) -> dict[str, Any]:
    """The bones the compound poses turn, found from what the pose classifier found.

    `bones` are skeleton-profile bones (name, parent_name, use_deform, world-space
    rest_matrix) and `classification` is the result of `classify_rest_pose` for
    them. Returns `roles` (by side for the limbs, a list for the spine), the joint
    positions the turns need, and `missing`: the roles that were not found. With
    no arms or legs at all, `roles` is empty and `reason` says why.
    """
    if not classification.get("arm_bones") or not classification.get("leg_bones"):
        reasons = classification.get("reasons") or ["The limbs were not found."]
        return {"roles": {}, "joints": {}, "missing": [], "reason": reasons[0]}
    heads, parents = _heads(bones), _parents(bones)
    marks = {mark["name"]: tuple(mark["position"]) for mark in classification["landmarks"]}
    children: dict[str, list[str]] = {}
    for name, parent in parents.items():
        if parent is not None:
            children.setdefault(parent, []).append(name)

    def below(name: str) -> list[str]:
        found, queue = [], list(children.get(name, []))
        while queue:
            found.append(queue.pop())
            queue.extend(children.get(found[-1], []))
        return found

    height = max(head[2] for head in heads.values()) - min(head[2] for head in heads.values())

    def at(mark: str, under: str) -> str | None:
        """The bone under `under` that turns at the joint the classifier marked.

        Game rigs have several bones there: the forearm or calf, and twist, elbow and
        sleeve bones beside or under it. The limb is the one that carries the most, a
        hand with its fingers or a foot; turning a helper would leave them behind.
        """
        if mark not in marks:
            return None
        here = [name for name in below(under)
                if _length(_sub(heads[name], marks[mark])) <= _JOINT_REACH * height]
        return min(here, default=None, key=lambda name: (
            -len(below(name)), _length(_sub(heads[name], marks[mark])), name))

    def end_of(lower: str, mark: Vector | None) -> Vector | None:
        """Where a forearm or calf ends: at the classifier's mark if a bone under it is
        there, else at the bone below it that carries the most. None if nothing is."""
        if mark is not None and any(
                _length(_sub(heads[name], mark)) <= _JOINT_REACH * height
                for name in below(lower)):
            return mark
        apart = [name for name in children.get(lower, [])
                 if _length(_sub(heads[name], heads[lower])) > _JOINT_REACH * height]
        if not apart:
            return None
        return heads[min(apart, key=lambda name: (-len(below(name)), name))]

    roles: dict[str, Any] = {"upper_arm": {}, "forearm": {}, "thigh": {}, "calf": {}}
    joints: dict[str, dict[str, Any]] = {}
    for side in SIDES:
        for first, second, start, middle, end in (
                ("upper_arm", "forearm", "shoulder", "elbow", "wrist"),
                ("thigh", "calf", "hip", "knee", "ankle")):
            top = (classification["arm_bones"] if first == "upper_arm"
                   else classification["leg_bones"])[side]
            roles[first][side] = top
            points = [marks.get(f"{side}_{joint}") for joint in (start, middle, end)]
            if points[0] and points[1]:
                joints[top] = {"pivot": list(points[0]),
                               "direction": list(_sub(points[1], points[0]))}
            lower = at(f"{side}_{middle}", top)
            end = end_of(lower, points[2]) if lower is not None else None
            if end is not None:
                roles[second][side] = lower
                joints[lower] = {"pivot": list(heads[lower]),
                                 "direction": list(_sub(end, heads[lower]))}
    # The spine: from the bone both arms hang from, up to but without the bone
    # both legs hang from.
    arm_lines = [_ancestors(name, parents) for name in roles["upper_arm"].values()]
    leg_lines = [_ancestors(name, parents) for name in roles["thigh"].values()]
    chest = next((name for name in arm_lines[0][1:] if name in arm_lines[1][1:]), None)
    pelvis = next((name for name in leg_lines[0][1:] if name in leg_lines[1][1:]), None)
    if chest is not None and chest == pelvis:
        # A pair of things at the belt, weapons or a coat, taken for arms that were not
        # found. Turning them would test nothing that the pose is named for.
        return {"roles": {}, "joints": {}, "missing": [], "reason": (
            f"What was found as arms hangs from {pelvis}, as the legs do; the arms were "
            "not found.")}
    spine: list[str] = []
    if chest is not None and pelvis is not None:
        line, hips = _ancestors(chest, parents), _ancestors(pelvis, parents)
        # Usually the pelvis itself; on some rigs pelvis and spine hang side by side.
        base = next((name for name in line if name in hips), None)
        spine = list(reversed(line[:line.index(base)])) if base else []    # lowest first
        for name in spine:
            joints[name] = {"pivot": list(heads[name]), "direction": None}
    roles["spine"] = spine
    missing = sorted(
        [f"{side}_{role}" for role in ("upper_arm", "forearm", "thigh", "calf")
         for side in SIDES if side not in roles[role]] + ([] if spine else ["spine"]))
    toes = []
    for side in SIDES:
        ankle = marks.get(f"{side}_ankle")
        under = [heads[name] for name in below(roles["thigh"][side])
                 if ankle and heads[name][2] < ankle[2]]
        toes.append(min(under, key=lambda head: head[2])[1] - ankle[1] if under else 0.0)
    return {"roles": roles, "joints": joints, "missing": missing, "reason": None,
            "faces_back": min(toes) > _TOE_REACH * height}


def pose_turns(pose: Mapping[str, Any], found: Mapping[str, Any]) -> dict[str, Any]:
    """The turns of one compound pose for a skeleton: for each bone its pivot, a unit
    axis and degrees, all in world space at rest, parents before children.

    A role the skeleton lacks is listed in `skipped` and its turn left out: the
    pose is then another pose than the one named, and the record shows which.
    """
    roles, joints = found["roles"], found["joints"]
    turns, skipped = [], []
    for role, degrees, kind, vector in pose["turns"]:
        if found["faces_back"]:
            vector = (vector[0], -vector[1], vector[2])
        if role == "spine":
            names = roles.get("spine") or []
            if not names:
                skipped.append("spine")
            turns += [{"bone": name, "role": "spine", "pivot": joints[name]["pivot"],
                       "axis": list(vector), "degrees": round(degrees / len(names), 6)}
                      for name in names]
            continue
        for side in SIDES:
            name = (roles.get(role) or {}).get(side)
            joint = joints.get(name) if name else None
            direction = _unit(joint["direction"]) if joint and joint["direction"] else None
            axis = (list(vector) if kind == "about"
                    else _unit(_cross(direction, vector)) if direction else None)
            if name is None or axis is None:
                skipped.append(f"{side}_{role}")
                continue
            turns.append({"bone": name, "role": f"{side}_{role}", "pivot": joint["pivot"],
                          "axis": list(axis), "degrees": degrees})
    return {"name": pose["name"], "turns": turns, "skipped": sorted(skipped)}


def compound_poses(bones: Sequence[Mapping[str, Any]],
                   classification: Mapping[str, Any]) -> dict[str, Any]:
    """Every compound pose for a skeleton, or the reason there are none."""
    found = limb_roles(bones, classification)
    if not found["roles"]:
        return {"status": "not_run", "reason": found["reason"], "missing": [], "poses": []}
    poses = [pose_turns(pose, found) for pose in COMPOUND_POSES]
    return {"status": "measured", "reason": None, "missing": found["missing"],
            "poses": [pose for pose in poses if pose["turns"]]}


def mirrored_bone_pairs(bones: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """Deform bones that are each other's mirror image about X = 0, left (+X) first.

    Found by position alone. A bone on the centre line has no partner, and neither
    has one whose mirror position holds no bone.
    """
    heads = {name: head for name, head in _heads(bones).items() if name in _parents(bones)}
    if not heads:
        return []
    height = max(head[2] for head in heads.values()) - min(head[2] for head in heads.values())
    tolerance = _MIRROR_TOLERANCE * height
    right = {name for name, head in heads.items() if head[0] < -tolerance}
    pairs = []
    for left in sorted(name for name, head in heads.items() if head[0] > tolerance):
        mirrored = (-heads[left][0], heads[left][1], heads[left][2])
        near = [name for name in right
                if _length(_sub(heads[name], mirrored)) <= 2 * tolerance]
        if near:
            partner = min(near, key=lambda name: (_length(_sub(heads[name], mirrored)), name))
            right.discard(partner)
            pairs.append((left, partner))
    return pairs


def weight_symmetry(pairs: Sequence[tuple[str, str]],
                    totals: Mapping[str, float]) -> dict[str, Any]:
    """How alike the two bones of each mirrored pair are weighted in one mesh.

    `totals` is the sum of a mesh's vertex weights per bone. The difference of a
    pair is |left - right| / (left + right): 0 for the same weight on both sides,
    1 for weight on one side only. A garment worn on one side is as lopsided as a
    rig whose sides were confused; the figure cannot tell them apart.
    """
    compared = []
    for left, right in pairs:
        one, other = float(totals.get(left, 0.0)), float(totals.get(right, 0.0))
        if one + other > 0:
            compared.append({"left": left, "right": right, "left_weight": round(one, 6),
                             "right_weight": round(other, 6),
                             "difference": round(abs(one - other) / (one + other), 6)})
    compared.sort(key=lambda pair: (-pair["difference"], pair["left"]))
    return {"pairs_compared": len(compared),
            "max_difference": compared[0]["difference"] if compared else None,
            "one_sided_pairs": sum(1 for pair in compared if pair["difference"] == 1.0),
            "worst": compared[:WORST_PAIRS]}
