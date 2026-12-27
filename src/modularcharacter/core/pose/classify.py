"""Classify the rest pose of a humanoid skeleton as A-pose, T-pose or other.

Works on bone positions and hierarchy only. Bone names are never read, so a rig
with unfamiliar or missing naming conventions is treated the same way; see
docs/POSE_CLASSIFICATION.md for the method and its limits.

Positions are in the scene's coordinate system (Z up, character facing -Y), so
the character's left side is +X.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.fingerprint import deform_parents
from modularcharacter.core.validation.deformation import measured_bones

ALGORITHM_VERSION = "rest-pose-v5"

# Uncalibrated defaults; override through the `pose` section of the configuration.
DEFAULT_PARAMETERS = {
    "t_pose_max_angle": 15.0,      # arm within this many degrees of horizontal
    "a_pose_min_angle": 25.0,      # arm this far below horizontal ...
    "a_pose_max_angle": 65.0,      # ... but no further than this
    "max_side_difference": 10.0,   # left and right arm may differ by this much
    "max_elbow_bend": 30.0,
    "min_confidence": 0.75,
}

_MIRROR_TOLERANCE = 0.02      # of skeleton height
_MIN_LIMB_LENGTH = 0.15       # of skeleton height, first two segments
_LEAD_SEGMENT_RATIO = 0.6     # a first segment shorter than this times the second is a clavicle
_FOREARM_RATIO = 0.7          # a third segment this long, relative to the second, is a forearm
_LEG_DROP = 0.2               # of skeleton height: a leg ends this far below where it starts

Vector = tuple[float, float, float]


def _sub(a: Vector, b: Vector) -> Vector:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _length(v: Vector) -> float:
    return math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)


def _angle_between(a: Vector, b: Vector) -> float:
    denominator = _length(a) * _length(b)
    if denominator == 0:
        return 0.0
    cosine = max(-1.0, min(1.0, (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / denominator))
    return math.degrees(math.acos(cosine))


def _unknown(reason: str, **extra: Any) -> dict[str, Any]:
    return {"label": "unknown", "confidence": 0.0, "landmarks": [], "arm_angles": None,
            "arm_bones": None, "leg_bones": None, "convertible": False, "reasons": [reason], **extra}


def _limb(start: str, positions: Mapping[str, Vector],
          children: Mapping[str, list[str]]) -> list[str]:
    """Follow a limb from its first bone to its end.

    Where a bone has several children (twist bones along it, fingers on a hand),
    the child whose head lies farthest away continues the limb.
    """
    chain = [start]
    while children.get(chain[-1]):
        here = positions[chain[-1]]
        chain.append(max(children[chain[-1]],
                         key=lambda name: (_length(_sub(positions[name], here)), name)))
    return chain


def _limb_pair(left: str, right: str, positions: Mapping[str, Vector],
               children: Mapping[str, list[str]], tolerance: float
               ) -> tuple[float, list[str], list[str]]:
    """Follow two limbs at once along the bones that both have, and how far they reach.

    Two bones match when they lie equally far from the bones above them, however the
    limbs are posed. A weapon in one hand has no match. Among those that match, the limb
    goes on to the one under which a match lies farthest away: a helper bone at the knee
    can lie as far as the joint itself, but no foot hangs on it.
    """
    matches: dict[tuple[str, str], list[tuple[str, str]]] = {}
    ends: dict[tuple[str, str], set[tuple[str, str]]] = {}

    def below(pair: tuple[str, str]) -> set[tuple[str, str]]:
        """`pair` and every pair of matching bones under it."""
        if pair not in ends:
            matches[pair] = [
                (one, other) for one in sorted(children.get(pair[0], ()))
                for other in sorted(children.get(pair[1], ()))
                if abs(_length(_sub(positions[one], positions[pair[0]]))
                       - _length(_sub(positions[other], positions[pair[1]]))) <= tolerance]
            ends[pair] = {pair}.union(*(below(match) for match in matches[pair]))
        return ends[pair]

    def reach(pair: tuple[str, str], here: tuple[str, str]) -> float:
        return max(min(_length(_sub(positions[end[side]], positions[here[side]]))
                       for side in (0, 1)) for end in below(pair))

    pair = (left, right)
    chain = [pair]
    far = reach(pair, pair)
    while matches[chain[-1]]:
        here = chain[-1]
        chain.append(max(matches[here], key=lambda match: reach(match, here)))
    return far, [one for one, _ in chain], [other for _, other in chain]


def _joints(chain: Sequence[str], positions: Mapping[str, Vector]) -> list[str]:
    """Bones whose heads are the joints of a limb, without a leading clavicle-like
    segment and without zero-length steps."""
    joints: list[str] = []
    for name in chain:
        if not joints or _length(_sub(positions[name], positions[joints[-1]])) > 1e-9:
            joints.append(name)
    if len(joints) >= 3:
        first = _length(_sub(positions[joints[1]], positions[joints[0]]))
        second = _length(_sub(positions[joints[2]], positions[joints[1]]))
        # A long clavicle shows by what follows: upper arm and forearm are about as
        # long as each other, while a hand is much shorter than the forearm before it.
        third = (_length(_sub(positions[joints[3]], positions[joints[2]]))
                 if len(joints) > 3 else 0.0)
        if (first < _LEAD_SEGMENT_RATIO * second
                or (first < second and third >= _FOREARM_RATIO * second)):
            joints = joints[1:]
    return joints


def classify_rest_pose(
    bones: Sequence[Mapping[str, Any]], parameters: Mapping[str, float] | None = None
) -> dict[str, Any]:
    """Classify a skeleton from its bones' world-space rest positions.

    `bones` are skeleton-profile bones: name, parent_name, use_deform and a
    row-major 4x4 rest_matrix. Returns the label, a confidence between 0 and 1,
    joint landmarks, the measured arm angles, the reasons for the verdict, and
    whether turning the upper arms alone would bring it to A-pose.

    A rig whose limbs are not found, or whose arms seem to hang from the bone the legs
    hang from, as weapons at a belt do, is looked at once more: without the bones far
    from the body, and following what both sides have alike (`_limb_pair`). Anything
    else keeps its verdict: something long that hangs on both sides, a cape on the
    clavicles say, misleads the second way and not the first.
    """
    found = _classify(bones, parameters, matched=False)
    if found["label"] != "unknown" and not _arms_at_the_hips(bones, found):
        return found
    again = _classify(bones, parameters, matched=True)
    if again["label"] == "unknown" or _arms_at_the_hips(bones, again):
        return found
    again["reasons"].append("Helper bones or weapons hid the limbs; what both sides have "
                            "alike was followed.")
    return again


def _arms_at_the_hips(bones: Sequence[Mapping[str, Any]], found: Mapping[str, Any]) -> bool:
    """Whether the arms and the legs that were found meet at the same bone."""
    parents = deform_parents([{"name": bone["name"], "parent": bone.get("parent_name"),
                               "use_deform": bone["use_deform"]} for bone in bones])

    def meet(pair: Mapping[str, str]) -> str | None:
        above: list[list[str]] = []
        for name in pair.values():
            line, parent = [], parents.get(name)
            while parent is not None:
                line.append(parent)
                parent = parents.get(parent)
            above.append(line)
        return next((name for name in above[0] if name in above[1]), None)

    if not found["arm_bones"] or not found["leg_bones"]:
        return False
    arms = meet(found["arm_bones"])
    return arms is not None and arms == meet(found["leg_bones"])


def _classify(bones: Sequence[Mapping[str, Any]], parameters: Mapping[str, float] | None,
              *, matched: bool) -> dict[str, Any]:
    settings = {**DEFAULT_PARAMETERS, **(parameters or {})}
    plain = [{"name": bone["name"], "parent": bone.get("parent_name"),
              "use_deform": bone["use_deform"]} for bone in bones]
    parents = deform_parents(plain)
    positions: dict[str, Vector] = {
        bone["name"]: tuple(bone["rest_matrix"][row][3] for row in range(3))
        for bone in bones if bone["name"] in parents
    }
    if matched:
        near = measured_bones(parents, (), positions)
        for name in list(parents):              # a far bone goes with all that hangs on it
            line: str | None = name
            while line is not None and line in near:
                line = parents.get(line)
            if line is not None:
                near.discard(name)
        parents = {name: parent for name, parent in parents.items() if name in near}
        positions = {name: positions[name] for name in parents}
    if len(positions) < 5:
        return _unknown("Too few deform bones to be a humanoid skeleton.")
    heights = [position[2] for position in positions.values()]
    height = max(heights) - min(heights)
    if height <= 0:
        return _unknown("Skeleton has no vertical extent.")
    tolerance = _MIRROR_TOLERANCE * height
    children: dict[str, list[str]] = {}
    for name, parent in parents.items():
        if parent is not None:
            children.setdefault(parent, []).append(name)

    def centered(name: str | None) -> bool:
        return name is None or abs(positions[name][0]) <= tolerance

    # Limbs start at bones that sit off the centre line under a centred parent
    # and have a mirror image on the other side.
    starts = [name for name in positions if centered(parents[name])]
    left_starts = sorted(name for name in starts if positions[name][0] > tolerance)
    right_starts = [name for name in starts if positions[name][0] < -tolerance]
    pairs = []
    for left in left_starts:
        mirrored = (-positions[left][0], positions[left][1], positions[left][2])
        partners = [name for name in right_starts
                    if _length(_sub(positions[name], mirrored)) <= 2 * tolerance]
        if partners and matched:
            # Helper bones share the place of a thigh; the partner is the one with a leg.
            pairs.append((left, max(sorted(partners), key=lambda name: _limb_pair(
                left, name, positions, children, tolerance)[0])))
        elif partners:
            pairs.append((left, min(partners, key=lambda name: (
                _length(_sub(positions[name], mirrored)), name))))
    # The middle of a rig need not be exactly at X = 0, and clavicles can start close
    # to it. Two children of one bone that mirror each other about a line near the
    # centre are a pair as well, however close they are to X = 0.
    for siblings in children.values():
        for left in sorted(siblings):
            for right in sorted(siblings):
                apart = _sub(positions[left], positions[right])
                middle = (positions[left][0] + positions[right][0]) / 2
                if (apart[0] > tolerance and abs(middle) <= tolerance
                        and math.hypot(apart[1], apart[2]) <= tolerance
                        and not any(left in pair or right in pair for pair in pairs)):
                    pairs.append((left, right))
    limbs = []
    first_bones: dict[int, tuple[str, str]] = {}  # limb -> the bones at its first joints
    for left, right in pairs:
        chains = (_limb_pair(left, right, positions, children, tolerance)[1:] if matched
                  else [_limb(start, positions, children) for start in (left, right)])
        names = [_joints(chain, positions) for chain in chains]
        if any(len(joints) < 2 for joints in names):
            continue
        sides = [[positions[name] for name in joints] for joints in names]
        first_bones[id(sides)] = (names[0][0], names[1][0])
        reach = min(
            sum(_length(_sub(points[i + 1], points[i])) for i in range(min(2, len(points) - 1)))
            for points in sides
        )
        if reach >= _MIN_LIMB_LENGTH * height:
            limbs.append(sides)

    legs = [sides for sides in limbs
            if all(points[0][2] - points[min(2, len(points) - 1)][2] >= _LEG_DROP * height
                   for points in sides)]
    if not legs:
        return _unknown("No mirrored pair of legs was found.")
    # A skirt or coat with bones of its own hangs beside the thighs, and can start below
    # them; the legs are what reaches the ground.
    leg = min(legs, key=lambda sides: (
        max(min(point[2] for point in points) for points in sides), sides[0][0][2]))
    arms = [sides for sides in limbs if sides is not leg and sides[0][0][2] > leg[0][0][2]]
    if not arms:
        return _unknown("No mirrored pair of arms was found above the legs.")
    arm = max(arms, key=lambda sides: sides[0][0][2])

    landmarks = []
    for side, points in zip(("left", "right"), arm, strict=True):
        for joint, point in zip(("shoulder", "elbow", "wrist"), points, strict=False):
            landmarks.append({"name": f"{side}_{joint}", "position": [round(v, 6) for v in point],
                              "evidence": ["mirrored limb chain", "bone hierarchy"]})
    for side, points in zip(("left", "right"), leg, strict=True):
        for joint, point in zip(("hip", "knee", "ankle"), points, strict=False):
            landmarks.append({"name": f"{side}_{joint}", "position": [round(v, 6) for v in point],
                              "evidence": ["mirrored limb chain", "bone hierarchy"]})

    angles, bends, outward = [], [], []
    for points in arm:
        upper = _sub(points[1], points[0])
        angles.append(math.degrees(math.atan2(-upper[2], math.hypot(upper[0], upper[1]))))
        outward.append(upper[0] * (1 if points[0][0] > 0 else -1))
        bends.append(_angle_between(upper, _sub(points[2], points[1])) if len(points) > 2 else 0.0)
    mean = sum(angles) / 2
    difference = abs(angles[0] - angles[1])
    measured = {"left": round(angles[0], 3), "right": round(angles[1], 3),
                "mean": round(mean, 3), "elbow_bend": [round(bend, 3) for bend in bends]}

    reasons = []
    if difference > settings["max_side_difference"]:
        label = "other"
        reasons.append(f"Arms differ by {difference:.1f} degrees.")
    elif max(bends) > settings["max_elbow_bend"]:
        label = "other"
        reasons.append(f"An elbow is bent by {max(bends):.1f} degrees.")
    elif abs(mean) <= settings["t_pose_max_angle"] and min(outward) > 0:
        label = "t_pose"
        reasons.append(f"Arms are {mean:.1f} degrees below horizontal.")
    elif settings["a_pose_min_angle"] <= mean <= settings["a_pose_max_angle"] and min(outward) > 0:
        label = "a_pose"
        reasons.append(f"Arms are {mean:.1f} degrees below horizontal.")
    else:
        label = "other"
        reasons.append(f"Arms are {mean:.1f} degrees below horizontal, in neither range.")

    # How far the angle is from the nearest boundary between labels, how alike the
    # two sides are, and whether the wrists were found.
    boundaries = [settings["t_pose_max_angle"], -settings["t_pose_max_angle"],
                  settings["a_pose_min_angle"], settings["a_pose_max_angle"]]
    margin = min(abs(mean - boundary) for boundary in boundaries)
    confidence = min(
        1.0,
        0.5 + margin / 20.0,
        1.0 - difference / (2 * settings["max_side_difference"]),
        1.0 if all(len(points) > 2 for points in arm) else 0.7,
    )
    confidence = round(max(0.0, confidence), 3)
    for landmark in landmarks:
        landmark["confidence"] = confidence
    if not all(len(points) > 2 for points in arm):
        reasons.append("No wrist joint was found; the elbow bend could not be measured.")
    upper_arms = first_bones[id(arm)]
    # Between T-pose and A-pose, or one arm in each: the same turn, by another amount.
    # Bent elbows would stay bent, and arms along the body are left alone.
    convertible = label == "t_pose" or (
        label == "other" and min(outward) > 0 and max(bends) <= settings["max_elbow_bend"]
        and all(-settings["t_pose_max_angle"] <= angle <= settings["a_pose_max_angle"]
                for angle in angles))
    return {"label": label, "confidence": confidence, "landmarks": landmarks,
            "arm_angles": measured, "convertible": convertible, "reasons": reasons,
            # The bones that turn at the shoulders: what a pose conversion rotates.
            "arm_bones": {"left": upper_arms[0], "right": upper_arms[1]},
            "leg_bones": dict(zip(("left", "right"), first_bones[id(leg)], strict=True))}
