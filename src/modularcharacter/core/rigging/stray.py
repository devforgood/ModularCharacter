"""Find and remove limb weights on parts of a mesh that have nothing to do with the limb.

Automatic rigging weights a vertex to whatever bones are near it, or seem to be:
the side of a cape can end up following the forearm and the foot. Such weight
shows as an island: vertices weighted to the limb, joined to each other, none of
them anywhere near it. A sleeve, however wide, is joined to weighted vertices on
the arm itself and is left alone. Standard library only; see docs/POSE_CONVERSION.md.
"""
from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

STRAY_ALGORITHM_VERSION = "stray-weights-v1"
_MIN_WEIGHT = 0.01     # share of a vertex's weight below which a limb does not count
_RIGID_WEIGHT = 0.99   # a patch that follows the limb alone is a separate object on it
# With less than this share on other bones, those are no better guide than the limb was:
# scaling them up made a trace of head weight the only weight of a cape's corner.
_MIN_REMAINDER = 0.5
# How far from a limb a patch must stay to count as stray, relative to the upper arm
# or the thigh. Set on five rigs: the cape this was written for lies at 1.74 and 0.54
# or more. Patches with a noticeable share elsewhere were at most at 0.62 and 0.44.
_REACH = {"arm": 1.25, "leg": 0.5}
_NOTABLE_SHARE = 0.1  # a mesh whose stray patches nowhere exceed this is left alone
_JOINTS = {"arm": ("shoulder", "elbow"), "leg": ("hip", "knee")}

Point = Sequence[float]
Segment = tuple[Point, Point]
Weights = Mapping[str, float]


def limbs_of(parameters: Mapping[str, Any],
             landmarks: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """First bone and reach of each limb a pose profile found."""
    joints = {landmark["name"]: landmark["position"] for landmark in landmarks}
    limbs = []
    for kind, (first, second) in _JOINTS.items():
        for side, bone in sorted((parameters.get(f"{kind}_bones") or {}).items()):
            start, end = joints.get(f"{side}_{first}"), joints.get(f"{side}_{second}")
            if start and end:
                limbs.append({"limb": f"{side}_{kind}", "bone": bone,
                              "reach": _REACH[kind] * math.dist(start, end)})
    return limbs


def limb_bones(start: str, parents: Mapping[str, str | None]) -> set[str]:
    """`start` and every bone below it."""
    found = {start}
    grew = True
    while grew:
        more = {name for name, parent in parents.items() if parent in found} - found
        found |= more
        grew = bool(more)
    return found


def limb_segments(bones: Collection[str], parents: Mapping[str, str | None],
                  heads: Mapping[str, Point]) -> list[Segment]:
    """The lines between the joints of a limb."""
    return [(heads[parents[name]], heads[name]) for name in sorted(bones)
            if parents.get(name) in bones]


def distance_to_segments(point: Point, segments: Sequence[Segment]) -> float:
    best = math.inf
    px, py, pz = point
    for (ax, ay, az), (bx, by, bz) in segments:
        dx, dy, dz = bx - ax, by - ay, bz - az
        length = dx * dx + dy * dy + dz * dz
        along = 0.0
        if length > 0:
            along = ((px - ax) * dx + (py - ay) * dy + (pz - az) * dz) / length
            along = max(0.0, min(1.0, along))
        best = min(best, (px - ax - along * dx) ** 2 + (py - ay - along * dy) ** 2
                   + (pz - az - along * dz) ** 2)
    return math.sqrt(best)


def limb_share(weights: Weights, bones: Collection[str]) -> float:
    total = sum(weights.values())
    return sum(value for name, value in weights.items() if name in bones) / total if total else 0.0


def find_stray_patches(
    positions: Sequence[Point],
    neighbours: Sequence[Collection[int]],
    weights: Sequence[Weights],
    bones: Collection[str],
    segments: Sequence[Segment],
    reach: float,
) -> list[dict[str, Any]]:
    """Connected patches weighted to a limb that nowhere come within `reach` of it.

    `neighbours` joins vertices that share an edge or a position. Patches that
    follow the limb alone are not returned: an object floating beside a hand
    is meant to follow it.
    """
    shares = {index: share for index, vertex in enumerate(weights)
              if (share := limb_share(vertex, bones)) > _MIN_WEIGHT}
    patches = []
    unseen = set(shares)
    while unseen:
        stack = [unseen.pop()]
        patch = []
        while stack:
            index = stack.pop()
            patch.append(index)
            joined = [other for other in neighbours[index] if other in unseen]
            unseen.difference_update(joined)
            stack.extend(joined)
        if min(shares[index] for index in patch) >= _RIGID_WEIGHT:
            continue
        nearest = math.inf
        for index in patch:
            nearest = min(nearest, distance_to_segments(positions[index], segments))
            if nearest <= reach:
                break
        else:
            patches.append({"vertices": sorted(patch), "distance": nearest,
                            "max_share": max(shares[index] for index in patch)})
    return sorted(patches, key=lambda patch: patch["vertices"][0])


def notable(patches: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a mesh's stray patches, over all limbs, are worth doing anything about.

    Traces of weight are common and harmless. In a mesh with more than traces they
    have to go too: scaling up what is left after a removal would make them count.
    """
    return any(patch["max_share"] >= _NOTABLE_SHARE for patch in patches)


def without_limbs(
    vertices: Mapping[int, Collection[str]],
    neighbours: Sequence[Collection[int]],
    weights: Sequence[Weights],
) -> dict[int, dict[str, float]]:
    """New weights for `vertices`, each without the bones it is mapped to.

    What a vertex has on other bones is scaled up to its old total. Where that is less
    than half of it, the vertex takes the average of the vertices around it instead.
    """
    result: dict[int, dict[str, float]] = {}
    open_vertices = set()
    for index, bones in vertices.items():
        kept = {name: value for name, value in weights[index].items() if name not in bones}
        total, remainder = sum(weights[index].values()), sum(kept.values())
        if remainder >= _MIN_REMAINDER * total and remainder > 0:
            result[index] = {name: value * total / remainder for name, value in kept.items()}
        else:
            open_vertices.add(index)
    while open_vertices:
        filled = {}
        for index in open_vertices:
            around = [result.get(other, weights[other]) for other in neighbours[index]
                      if other not in open_vertices]
            mixed: dict[str, float] = {}
            for vertex in around:
                scale = sum(vertex.values())
                for name, value in vertex.items():
                    if name not in vertices[index] and scale > 0:
                        mixed[name] = mixed.get(name, 0.0) + value / scale
            if mixed:
                wanted = sum(weights[index].values()) / sum(mixed.values())
                filled[index] = {name: value * wanted for name, value in mixed.items()}
        if not filled:  # nothing around them either: leave these as they were
            break
        result.update(filled)
        open_vertices -= set(filled)
    return result
