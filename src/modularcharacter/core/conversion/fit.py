"""Where a garment goes when its limbs are fitted to another character's joints
(docs/CONVERTIBLE.md section 8).

One uniform scale leaves a sleeve beside the arm of a character with other proportions.
Between two joints that were found on both skeletons a garment is turned and made longer or
shorter along the way between them, and nothing else: how wide it is stays. A vertex moves
by the author's weights, as it would if the skeleton were moved. No bone of the target has
to answer to one of the garment's. Standard library only.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.conversion.record import TRUNK, ConversionError, limbs_by_bone
from modularcharacter.core.rigging.fingerprint import (
    deform_parents,
    profile_bones,
    profile_rest_matrices,
)
from modularcharacter.core.rigging.stray import limb_bones

_JOINTS = {"arm": ("shoulder", "elbow", "wrist"), "leg": ("hip", "knee", "ankle")}
_PARTS = {"arm": ("upper_arm", "forearm", "hand"), "leg": ("thigh", "calf", "foot")}
# In shares of the target's height. Landmarks are the places of bones, rounded to six
# decimals; joints nearer to each other than the second give no direction.
_AT_JOINT = 1e-5
_SHORT = 1e-3

Point = Sequence[float]


def smallest_turn(a: Point, b: Point) -> list[list[float]] | None:
    """The smallest rotation that brings the unit vector `a` to `b`, or None when they do
    not lead the same way: then there is nothing to go by."""
    cosine = dot(a, b)
    if cosine <= 0:
        return None
    x, y, z = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    cross = [[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]]
    return [[float(row == column) + cross[row][column]
             + dot(cross[row], [cross[k][column] for k in range(3)]) / (1 + cosine)
             for column in range(3)] for row in range(3)]


def dot(a: Point, b: Point) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def moved(matrix: Sequence[Sequence[float]], point: Point) -> list[float]:
    """`point` moved by three rows of four."""
    return [dot(row[:3], point) + row[3] for row in matrix]


def _about(linear: Sequence[Sequence[float]], start: Point, wanted: Point) -> list[list[float]]:
    """`linear` as three rows of four, with `start` coming to `wanted`."""
    return [[*row, wanted[axis] - dot(row, start)] for axis, row in enumerate(linear)]


def _middle(marks: Mapping[str, Point], joint: str) -> list[float]:
    return [(marks[f"left_{joint}"][axis] + marks[f"right_{joint}"][axis]) / 2
            for axis in range(3)]


class _Fit:
    def __init__(self, height: float) -> None:
        self.height, self.segments, self.turns = height, {}, {}

    def between(self, name: str, start: Point, end: Point, wanted: Point, goal: Point) -> None:
        """The segment `name` from `start` to `end` comes to lie from `wanted` to `goal`."""
        lengths = math.dist(start, end), math.dist(wanted, goal)
        said = name.replace("_", " ")
        if min(lengths) <= _SHORT * self.height:
            raise ConversionError(f"The joints at the ends of the {said} lie at one place, so "
                                  "the garment cannot be fitted to it.")
        way, other = ([(b - a) / length for a, b in zip(*ends, strict=True)]
                      for ends, length in zip(((start, end), (wanted, goal)), lengths, strict=True))
        turn = smallest_turn(way, other)
        if turn is None:
            raise ConversionError(f"The {said} of the two skeletons point 90 degrees or more "
                                  "apart, so the garment cannot be fitted to it.")
        factor = lengths[1] / lengths[0]
        # Along the way first, then the turn.
        along = [[float(row == column) + (factor - 1) * way[row] * way[column]
                  for column in range(3)] for row in range(3)]
        linear = [[dot(row, [along[k][column] for k in range(3)]) for column in range(3)]
                  for row in turn]
        self.turns[name] = turn
        self.keep(name, _about(linear, start, wanted), factor,
                  math.degrees(math.acos(min(1.0, dot(way, other)))))

    def keep(self, name: str, matrix: list[list[float]], factor: float = 1.0,
             degrees: float = 0.0) -> None:
        self.segments[name] = {"length_factor": round(factor, 6),
                               "turned_degrees": round(degrees, 4), "matrix": matrix}


def fit_limbs(source: Mapping[str, Any], source_pose: Mapping[str, Any],
              source_marks: Mapping[str, Point], target_marks: Mapping[str, Point],
              placed: Mapping[str, Any]) -> dict[str, Any]:
    """What to do with a garment that was scaled and put in place by `placed` (of `place`):
    `segments`, by name how long it becomes, how far it is turned and the matrix (three rows
    of four) for a point, and `bones`, which segment each deform bone of the garment's
    skeleton is of. ConversionError where a joint is missing or two do not compare.

    Upper arms, forearms, thighs and calves go from joint to joint, the trunk from the middle
    of the hips to that of the shoulders. A bone the arm alone hangs on carries the shoulder
    from there to the target's. A hand goes with the forearm and a foot with the ankle, a
    neck with where the trunk brings it, none of them longer or shorter. Bones of the trunk
    that rest below the hips, as a skirt's do, are fitted from the hips to the ankles."""
    wanted_marks = [f"{side}_{joint}" for side in ("left", "right")
                    for joints in _JOINTS.values() for joint in joints]
    for whose, marks in (("garment", source_marks), ("target", target_marks)):
        if missing := [name.replace("_", " ") for name in wanted_marks if name not in marks]:
            raise ConversionError(f"To fit limbs, these joints of the {whose} would have to be "
                                  "known: " + ", ".join(missing) + ".")
    factor, offset = placed["scale"]["factor"], placed["offset"]
    height = placed["scale"]["target_height"]

    def put(point: Point) -> list[float]:
        return [factor * value + move for value, move in zip(point, offset, strict=True)]

    parents = deform_parents(profile_bones(source))
    places = {name: put([row[3] for row in matrix])
              for name, matrix in profile_rest_matrices(source).items()}
    ours, theirs = {name: put(source_marks[name]) for name in wanted_marks}, target_marks
    limbs = limbs_by_bone(source, source_pose)
    fit, bones = _Fit(height), {}
    hips, shoulders = _middle(ours, "hip"), _middle(ours, "shoulder")
    fit.between("trunk", hips, shoulders, _middle(theirs, "hip"), _middle(theirs, "shoulder"))
    trunk = fit.segments["trunk"]["matrix"]
    starts = (source_pose.get("parameters") or {}).get("arm_bones") or {}

    for kind, joints in _JOINTS.items():
        for side in ("left", "right"):
            limb = f"{side}_{kind}"
            of_limb = {name for name, belongs in limbs.items() if belongs == limb}
            first, second, last = (f"{side}_{joint}" for joint in joints)
            upper, lower, end = (f"{side}_{part}" for part in _PARTS[kind])
            fit.between(upper, ours[first], ours[second], theirs[first], theirs[second])
            fit.between(lower, ours[second], ours[last], theirs[second], theirs[last])
            still = [[float(row == column) for column in range(3)] for row in range(3)]
            fit.keep(end, _about(fit.turns[lower] if kind == "arm" else still,
                                 ours[last], theirs[last]),
                     degrees=fit.segments[lower]["turned_degrees"] if kind == "arm" else 0.0)
            bones.update(dict.fromkeys(of_limb, upper))
            for segment, joint in ((lower, second), (end, last)):
                # Whatever starts at the joint, and all below it. A twist bone there too:
                # both segments agree on the joint.
                below = {name for start in of_limb
                         if math.dist(places[start], ours[joint]) <= _AT_JOINT * height + 1e-6
                         for name in limb_bones(start, parents)}
                if segment == lower and of_limb and not below:
                    raise ConversionError(f"No deform bone of the garment's skeleton starts at "
                                          f"the {joint.replace('_', ' ')}, so what follows it "
                                          "cannot be told apart.")
                bones.update(dict.fromkeys(below, segment))

    rest = {name for name, belongs in limbs.items() if belongs == TRUNK}
    bones.update(dict.fromkeys(rest, "trunk"))
    carried = {name: {side for side, start in starts.items()
                      if start in limb_bones(name, parents)} for name in rest}
    legs = {start for start in ((source_pose.get("parameters") or {}).get("leg_bones")
                                or {}).values()}
    for side in ("left", "right"):
        above = [name for name in rest if carried[name] == {side}
                 and carried.get(parents[name]) != {side}]
        if len(above) == 1 and math.dist(
                places[above[0]], ours[f"{side}_shoulder"]) > _SHORT * height:
            [bone], name = above, f"{side}_shoulder"
            fit.between(name, places[bone], ours[name], moved(trunk, places[bone]), theirs[name])
            bones.update(dict.fromkeys(limb_bones(bone, parents) & rest, name))

    way = [b - a for a, b in zip(hips, shoulders, strict=True)]

    def share(name: str) -> float:
        """How far up the trunk a bone starts: 0 at the hips, 1 at the shoulders."""
        return dot([b - a for a, b in zip(hips, places[name], strict=True)], way) / dot(way, way)

    hanging = {name for name in rest if bones[name] == "trunk" and not carried[name]
               and not legs & limb_bones(name, parents)}
    if below := {name for name in hanging if share(name) < 0}:
        fit.between("below_hips", hips, _middle(ours, "ankle"),
                    _middle(theirs, "hip"), _middle(theirs, "ankle"))
        bones.update(dict.fromkeys(below, "below_hips"))
    beyond = {name for name in hanging if share(name) >= 1}
    for bone in sorted(name for name in beyond if parents[name] not in beyond):
        to = moved(trunk, places[bone])
        fit.keep(f"above:{bone}", [[float(row == column) for column in range(3)]
                                   + [to[row] - places[bone][row]] for row in range(3)])
        bones.update(dict.fromkeys(limb_bones(bone, parents) & hanging, f"above:{bone}"))
    used = set(bones.values())
    return {"segments": {name: said for name, said in fit.segments.items() if name in used},
            "bones": dict(sorted(bones.items()))}
