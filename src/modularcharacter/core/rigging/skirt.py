"""Bones for a skirt: find the ring of cloth or armour around both legs, and lay chains into it.

A skirt skinned to the legs is pulled apart down the middle whenever they part,
and creases into the hip when one is raised. With chains of its own around the
body, hung on the pelvis, it keeps its shape, and an engine can let the legs
push it. Nothing is read from names; see docs/POSE_CONVERSION.md. Z is up and
the character faces -Y. Standard library only.
"""
from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.cape import (
    MAX_INFLUENCES,
    components,
    fragments,
    free_prefix,
    strongest,
)

SKIRT_ALGORITHM_VERSION = "skirt-chains-v2"
CHAINS = 8
SEGMENTS = 3
_SECTORS = 24
# Fractions of the skeleton's height.
_DISTANCE = 0.065      # from every bone line: enough to find the ring
_CLEAR = 0.085         # this far out it is not trousers, however wide those are
_ABOVE_HIPS = 0.03     # the skirt is looked for from this far above the hip joints down
_MIN_LENGTH = 0.15
_MIDDLE = 0.03         # a ring crosses the space between the legs, in front and behind
_LAYER = 0.03          # what lies this close under the outermost surface belongs to it
_HEM = 0.85            # the hem is where the outline shrinks to less than this of its widest
_INNER = 0.5           # of the outline: what is nearer to the middle is between the legs
_BLEND = 0.08
_FRAGMENT_GAP = 0.02
_MIN_COVERAGE = 0.8    # of the way around the body
_MIN_LEG_SHARE = 0.2   # a skirt that follows the legs less than this has bones already

Point = Sequence[float]


def _sector(point: Point, axis_y: float) -> int:
    angle = math.atan2(point[0], axis_y - point[1])
    return int((angle + math.pi) / (2.0 * math.pi) * _SECTORS) % _SECTORS


def find_skirt(
    positions: Sequence[Point], neighbours: Sequence[Collection[int]],
    distances: Sequence[float], leg_share: Sequence[float], *, size: float, axis_y: float,
    hip_z: float, exclude: Collection[int] = (),
) -> set[int]:
    """Vertices of a skirt around both legs that is skinned to them, or an empty set.

    `distances` is how far each vertex lies from the nearest line between two
    joints, `leg_share` how much of its weight is on the legs, `axis_y` and `hip_z`
    where the hip joints are. `exclude` is what belongs to something else, such as a
    cape or the arms.
    """
    top = hip_z + _ABOVE_HIPS * size
    left_out = set(exclude)
    below = [index for index, point in enumerate(positions)
             if point[2] < top and index not in left_out]
    ring: set[int] = set()
    for group in components([i for i in below if distances[i] > _DISTANCE * size], neighbours):
        if len(group) <= len(ring) or min(positions[i][2] for i in group) > hip_z \
                - _MIN_LENGTH * size:
            continue
        middle = [positions[i][1] - axis_y for i in group
                  if abs(positions[i][0]) < _MIDDLE * size
                  and positions[i][2] < hip_z - _MIN_LENGTH * size / 2]
        around = {_sector(positions[i], axis_y) for i in group}
        if middle and min(middle) < 0 < max(middle) \
                and len(around) >= _MIN_COVERAGE * _SECTORS:
            ring = group
    if not ring or sum(leg_share[i] for i in ring) / len(ring) < _MIN_LEG_SHARE:
        return set()

    # Down to the hem the outermost surface is the skirt, also where it lies too close
    # to a thigh to be told by distance. Below the hem the ring is wide trousers.
    bottom = min(positions[index][2] for index in ring)
    band = 0.015 * size
    outer: dict[tuple[int, int], float] = {}
    places = {}
    for index in below:
        x, y, z = positions[index]
        if z >= bottom:
            key = _sector(positions[index], axis_y), int((top - z) / band)
            radius = math.hypot(x, y - axis_y)
            places[index] = key, radius
            outer[key] = max(outer.get(key, 0.0), radius)
    # On a coarse mesh a place can hold nothing but lining; its neighbours know better.
    outline = {(sector, row): max(outer.get(((sector + turn) % _SECTORS, row + step), 0.0)
                                  for turn in (-1, 0, 1) for step in (-1, 0, 1))
               for sector, row in outer}
    hems = []
    for sector in range(_SECTORS):
        rows = {row: radius for (place, row), radius in outer.items() if place == sector}
        widest = max(rows.values(), default=0.0)
        hems.append(max((row for row, radius in rows.items() if radius >= _HEM * widest),
                        default=-1))
    allowed = {index for index, (key, radius) in places.items()
               if radius > _INNER * outline[key]
               and ((index in ring and distances[index] > _CLEAR * size)
                    or (key[1] <= hems[key[0]]
                        and (index in ring or radius > outer[key] - _LAYER * size)))}
    # Panels that hang side by side are one skirt, joined by the ring or not.
    skirt = set().union(*(group for group in components(allowed, neighbours)
                          if not ring.isdisjoint(group)))
    loose = fragments(skirt, positions, neighbours, _FRAGMENT_GAP * size)
    return skirt | {index for index in loose if index not in left_out}


def _around(value: float) -> list[tuple[int, float]]:
    """Shares of the two chains next to a place on the ring."""
    first = math.floor(value)
    part = value - first
    return [(index % CHAINS, share) for index, share in ((first, 1.0 - part), (first + 1, part))
            if share > 1e-6]


def build_skirt(
    skirt: Collection[int], positions: Sequence[Point], weights: Sequence[Mapping[str, float]],
    *, size: float, axis_y: float, hip_z: float, parent: str, limb_bones: Collection[str],
    taken: Collection[str],
) -> dict[str, Any]:
    """Chains around the body, the first in front: bones in creation order, and new
    weights by vertex. `parent` is the bone both legs hang on."""
    top = hip_z + _ABOVE_HIPS * size
    turn = {index: math.atan2(positions[index][0], axis_y - positions[index][1])
            / (2.0 * math.pi) * CHAINS for index in skirt}  # 0 in front, to the left
    columns: list[list[int]] = [[] for _ in range(CHAINS)]
    for index in sorted(skirt):
        columns[round(turn[index]) % CHAINS].append(index)
    if any(len(column) < 2 for column in columns):
        raise ValueError("The skirt has too few vertices for its chains.")
    bottoms = [min(positions[index][2] for index in column) for column in columns]

    prefix = free_prefix("skirt", taken)
    names = [[f"{prefix}_{chain + 1:02d}_{segment + 1:02d}" for segment in range(SEGMENTS)]
             for chain in range(CHAINS)]
    bones = []
    for chain, column in enumerate(columns):
        direction = 2.0 * math.pi * chain / CHAINS
        joints = []
        for row in range(SEGMENTS + 1):
            height = top + (bottoms[chain] - top) * row / SEGMENTS
            near = sorted(column, key=lambda index, z=height: (abs(positions[index][2] - z), index)
                          )[:max(2, len(column) // (2 * SEGMENTS))]
            radius = sum(math.hypot(positions[i][0], positions[i][1] - axis_y)
                         for i in near) / len(near)
            joints.append((radius * math.sin(direction), axis_y - radius * math.cos(direction),
                           height))
        for segment in range(SEGMENTS):
            bones.append({"name": names[chain][segment],
                          "parent": names[chain][segment - 1] if segment else parent,
                          "head": joints[segment], "tail": joints[segment + 1]})

    changed: dict[int, dict[str, float]] = {}
    for index in skirt:
        across = _around(turn[index])
        bottom = sum(bottoms[chain] * share for chain, share in across)
        along = (top - positions[index][2]) / (top - bottom) * SEGMENTS - 0.5
        along = max(0.0, min(SEGMENTS - 1.0, along))
        first = min(int(along), SEGMENTS - 2)
        ramp = max(0.0, min(1.0, (top - positions[index][2]) / (_BLEND * size)))
        ramp = ramp * ramp * (3.0 - 2.0 * ramp)
        total = sum(weights[index].values())
        mixed: dict[str, float] = {}
        for name, value in weights[index].items():
            # At the waist too the skirt lets go of the legs, or they would crease it.
            holder = parent if name in limb_bones else name
            mixed[holder] = mixed.get(holder, 0.0) + value * (1.0 - ramp)
        for chain, share in across:
            for segment, part in ((first, 1.0 - along + first), (first + 1, along - first)):
                mixed[names[chain][segment]] = total * ramp * share * part
        changed[index] = strongest(mixed, total, MAX_INFLUENCES)
    return {"parent": parent, "bones": bones, "weights": changed}
