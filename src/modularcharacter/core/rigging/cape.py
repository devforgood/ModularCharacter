"""Bones for a cape: find the cloth hanging behind a character, and lay chains into it.

A cape skinned to the body is pulled apart whenever the body bends, because its
upper half follows the back and its lower half the hips and legs. With chains of
its own, hung on the bone its upper edge follows, it moves as one sheet and an
engine can swing it. Nothing is read from names; see docs/POSE_CONVERSION.md.
Z is up and the character faces -Y. Standard library only.
"""
from __future__ import annotations

import heapq
import math
import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any

CAPE_ALGORITHM_VERSION = "cape-chains-v1"
CHAINS = 5
SEGMENTS = 4
# Fractions of the skeleton's height.
_CORE_DISTANCE = 0.14   # cloth this far from every bone line is surely not body
_EDGE_DISTANCE = 0.10   # the sheet is followed up to here
_MIN_WIDTH = 0.30       # narrower is hair, a tail or a scabbard
_MIN_HEIGHT = 0.25
_FRONT_MARGIN = 0.03    # a sheet reaching further forward than this is a skirt
_BLEND = 0.08           # over this distance from its upper edge the chains take over
_FRAGMENT_GAP = 0.02    # loose pieces lying this close to the sheet all over belong to it
MAX_INFLUENCES = 8
_BONE_NAME = re.compile(r"((?:cape|skirt)\d*)_\d\d_(\d\d)")

Point = Sequence[float]


def components(members: Collection[int], neighbours: Sequence[Collection[int]]) -> list[set[int]]:
    unseen, found = set(members), []
    while unseen:
        stack = [unseen.pop()]
        group = set(stack)
        while stack:
            joined = [other for other in neighbours[stack.pop()] if other in unseen]
            unseen.difference_update(joined)
            group.update(joined)
            stack.extend(joined)
        found.append(group)
    return found


def chain_row(name: str) -> str | None:
    """What the bones side by side in the chains of a cape or skirt share, for a bone
    made here or in skirt.py."""
    match = _BONE_NAME.fullmatch(name)
    return f"{match[1]}_*_{match[2]}" if match else None


def fragments(sheet: set[int], positions: Sequence[Point],
               neighbours: Sequence[Collection[int]], gap: float) -> set[int]:
    """Vertices of loose pieces of the mesh that lie on the sheet with all they have."""
    def cell(index: int) -> tuple[int, ...]:
        return tuple(math.floor(value / gap) for value in positions[index])

    cells: dict[tuple[int, ...], list[int]] = {}
    for index in sheet:
        cells.setdefault(cell(index), []).append(index)

    def touches(index: int) -> bool:
        x, y, z = cell(index)
        return any(math.dist(positions[index], positions[other]) <= gap
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                   for other in cells.get((x + dx, y + dy, z + dz), ()))

    found: set[int] = set()
    for group in components(set(range(len(positions))) - sheet, neighbours):
        if len(group) < len(sheet) and all(touches(index) for index in group):
            found |= group
    return found


def find_cape(
    positions: Sequence[Point], neighbours: Sequence[Collection[int]],
    distances: Sequence[float], *, size: float, axis_y: float,
    beside_arms: Sequence[float] | None = None,
) -> set[int]:
    """Vertices of the sheet that hangs behind the body, or an empty set.

    `distances` is how far each vertex lies from the nearest line between two
    joints, `size` the skeleton's height and `axis_y` where the hips are. The sides
    of a cape hang close to lowered arms and end too early by that measure;
    `beside_arms` is the distance to use for going on from there, behind the hips
    only: to the lines without the arms, for vertices that do not follow an arm.
    """
    def side(group: Collection[int], axis: int) -> tuple[float, float]:
        values = [positions[index][axis] for index in group]
        return min(values), max(values)

    cores = []
    for group in components([i for i, d in enumerate(distances) if d > _CORE_DISTANCE * size],
                             neighbours):
        (left, right), (front, _), (low, high) = (side(group, axis) for axis in range(3))
        if (right - left >= _MIN_WIDTH * size and high - low >= _MIN_HEIGHT * size
                and front >= axis_y - _FRONT_MARGIN * size):
            cores.append(group)
    if not cores:
        return set()
    core = max(cores, key=len)
    sheet = next(group for group in components(
        [i for i, d in enumerate(distances) if d > _EDGE_DISTANCE * size], neighbours)
        if not core.isdisjoint(group))
    if side(sheet, 1)[0] < axis_y - _FRONT_MARGIN * size:
        sheet = core  # nearer to the body it runs into something in front
    if beside_arms is not None:
        allowed = sheet | {index for index, distance in enumerate(beside_arms)
                           if distance > _EDGE_DISTANCE * size and positions[index][1] > axis_y}
        sheet = next(group for group in components(allowed, neighbours)
                     if not core.isdisjoint(group))
    # Places where the sheet comes close to the body are holes in it: fill them.
    around = {other for index in sheet for other in neighbours[index]} - sheet
    rest = components(set(range(len(positions))) - sheet, neighbours)
    body = max(rest, key=len, default=set())
    for group in rest:
        if group is not body and not group.isdisjoint(around):
            sheet = sheet | group
    return sheet | fragments(sheet, positions, neighbours, _FRAGMENT_GAP * size)


def _depths(sheet: Collection[int], positions: Sequence[Point],
            neighbours: Sequence[Collection[int]], on_limb: Collection[int],
            ) -> tuple[dict[int, float], set[int]]:
    """Distance along the sheet from its upper edge, and that edge.

    Where the sheet is fused to something that follows a limb (`on_limb`), such as
    a sleeve, it is not hung there.
    """
    low = min(positions[index][2] for index in sheet)
    high = max(positions[index][2] for index in sheet)
    anchors = {index for index in sheet if positions[index][2] > (low + high) / 2
               and any(other not in sheet and other not in on_limb for other in neighbours[index])}
    if not anchors:  # a cape that is a mesh of its own hangs by its top
        anchors = {index for index in sheet if positions[index][2] > high - 0.05 * (high - low)}
    depth = dict.fromkeys(anchors, 0.0)
    queue = [(0.0, index) for index in anchors]
    while queue:
        so_far, index = heapq.heappop(queue)
        if so_far > depth[index]:
            continue
        for other in neighbours[index]:
            if other in sheet:
                reached = so_far + math.dist(positions[index], positions[other])
                if reached < depth.get(other, math.inf):
                    depth[other] = reached
                    heapq.heappush(queue, (reached, other))
    return depth, anchors


def free_prefix(prefix: str, taken: Collection[str]) -> str:
    """`prefix`, or with a number when bones of that name exist."""
    found, count = prefix, 1
    while any(name.startswith(found + "_") for name in taken):
        count += 1
        found = f"{prefix}{count}"
    return found


def strongest(weights: Mapping[str, float], total: float, most: int) -> dict[str, float]:
    """The `most` largest weights, scaled to add up to `total`."""
    kept = sorted(((name, value) for name, value in weights.items() if value > 1e-4 * total),
                  key=lambda item: (-item[1], item[0]))[:most]
    scale = total / sum(value for _, value in kept)
    return {name: value * scale for name, value in kept}


def _between(value: float, count: int) -> list[tuple[int, float]]:
    """Shares of the two of `count` evenly spaced places next to a value."""
    value = max(0.0, min(count - 1.0, value))
    first = min(int(value), max(count - 2, 0))
    part = value - first
    return [(index, share) for index, share in ((first, 1.0 - part), (first + 1, part))
            if share > 1e-6]


def build_cape(
    sheet: Collection[int], positions: Sequence[Point], neighbours: Sequence[Collection[int]],
    weights: Sequence[Mapping[str, float]], *, size: float, axis_y: float,
    limb_bones: Collection[str], taken: Collection[str],
) -> dict[str, Any]:
    """Chains for a sheet: bones in creation order, and new weights by vertex."""
    on_limb = {index for index, vertex in enumerate(weights) if index not in sheet
               and 2 * sum(value for name, value in vertex.items() if name in limb_bones)
               > sum(vertex.values())}
    depth, anchors = _depths(sheet, positions, neighbours, on_limb)
    support: dict[str, float] = {}
    for index in anchors:
        for name, value in weights[index].items():
            if name not in limb_bones:
                support[name] = support.get(name, 0.0) + value
    if not support:
        raise ValueError("The cape's upper edge follows no bone of the trunk.")
    parent = min(support, key=lambda name: (-support[name], name))

    # Around the body: 0 straight behind, positive to the character's left.
    angle = {index: math.atan2(positions[index][0], positions[index][1] - axis_y + 0.1 * size)
             for index in sheet}
    ordered = sorted(angle.values())
    first = ordered[int(0.02 * (len(ordered) - 1))]
    step = (ordered[int(0.98 * (len(ordered) - 1))] - first) / (CHAINS - 1)
    columns: list[list[int]] = [[] for _ in range(CHAINS)]
    for index in sorted(sheet):
        columns[max(0, min(CHAINS - 1, round((angle[index] - first) / step)))].append(index)
    if any(len(column) < 2 for column in columns):
        raise ValueError("The cape has too few vertices for its chains.")
    tops = [max(positions[index][2] for index in column) for column in columns]
    bottoms = [min(positions[index][2] for index in column) for column in columns]

    prefix = free_prefix("cape", taken)
    names = [[f"{prefix}_{chain + 1:02d}_{segment + 1:02d}" for segment in range(SEGMENTS)]
             for chain in range(CHAINS)]
    bones = []
    for chain, column in enumerate(columns):
        joints = []
        for row in range(SEGMENTS + 1):
            height = tops[chain] + (bottoms[chain] - tops[chain]) * row / SEGMENTS
            near = sorted(column, key=lambda index, z=height: (abs(positions[index][2] - z), index)
                          )[:max(2, len(column) // (2 * SEGMENTS))]
            joints.append((sum(positions[i][0] for i in near) / len(near),
                           sum(positions[i][1] for i in near) / len(near), height))
        for segment in range(SEGMENTS):
            bones.append({"name": names[chain][segment],
                          "parent": names[chain][segment - 1] if segment else parent,
                          "head": joints[segment], "tail": joints[segment + 1]})

    changed: dict[int, dict[str, float]] = {}
    for index in sheet:
        across = _between((angle[index] - first) / step, CHAINS)
        top = sum(tops[chain] * share for chain, share in across)
        bottom = sum(bottoms[chain] * share for chain, share in across)
        along = _between((top - positions[index][2]) / (top - bottom) * SEGMENTS - 0.5, SEGMENTS)
        ramp = min(1.0, depth.get(index, math.inf) / (_BLEND * size))
        ramp = ramp * ramp * (3.0 - 2.0 * ramp)
        total = sum(weights[index].values())
        mixed = {name: value * (1.0 - ramp) for name, value in weights[index].items()}
        for chain, share in across:
            for segment, part in along:
                mixed[names[chain][segment]] = total * ramp * share * part
        changed[index] = strongest(mixed, total, MAX_INFLUENCES)
    return {"parent": parent, "bones": bones, "weights": changed}
