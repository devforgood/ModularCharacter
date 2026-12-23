"""Gather the colours of a texture into small patches of the surface they lie on, and
find patches that look like the other material of the character and not like their own.

NumPy only, so it runs in Blender's Python and in tests. A patch is what lies in one cube
of a grid in the world and has one label. Neighbours are found in the world and not in the
texture: generated meshes have their UVs in thousands of pieces, where the next texel is
often another part of the body. What the findings mean is decided in
core/texture_contamination.py.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy

GRID = 300                  # cubes along the longest side of the object
SIDE = GRID + 4             # with room around it, so that a neighbour never wraps
DENSITY = 12                # points in the area of one side of a cube
BIN = (8.0, 4.0, 4.0)       # L*, a*, b*: how far apart colours count as two
BINS = (16, 64, 64)
_WHITE = numpy.array([0.95047, 1.0, 1.08883])
_TO_XYZ = numpy.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750],
                       [0.0193339, 0.1191920, 0.9503041]])


@dataclass(frozen=True)
class SearchParameters:
    """Set on four real characters without contamination and with patches planted in them
    (docs/TEXTURE_CONTAMINATION.md)."""
    typical: float = 0.002      # of the other label's patches: a colour it is known by
    rare: float = 0.25          # of the blocks around: a colour at home here is in more
    share: float = 0.03         # of a block's patches: a colour that is found in it
    block: int = 14             # cubes along a block
    reach: int = 3              # blocks to each side that are looked at
    min_blocks: int = 6         # fewer around it say nothing of what is common there
    min_patches: int = 12


def lab(srgb: numpy.ndarray) -> numpy.ndarray:
    """CIE L*a*b* (D65) of sRGB values from 0 to 1."""
    value = numpy.clip(srgb, 0.0, 1.0)
    linear = numpy.where(value <= 0.04045, value / 12.92, ((value + 0.055) / 1.055) ** 2.4)
    ratio = linear @ _TO_XYZ.T / _WHITE
    root = numpy.where(ratio > 0.008856, numpy.cbrt(ratio), 7.787 * ratio + 16 / 116)
    return numpy.stack([116 * root[..., 1] - 16, 500 * (root[..., 0] - root[..., 1]),
                        200 * (root[..., 1] - root[..., 2])], axis=-1)


def scatter(areas: numpy.ndarray, size: float) -> tuple[numpy.ndarray, numpy.ndarray]:
    """Points spread over triangles by their area, `DENSITY` for each square of `size`
    and at least one each: the triangle of every point and the weights of its corners.
    The same every time. By area and not by texel, because hair shows one texel in
    hundreds of places."""
    wanted = numpy.maximum(numpy.ceil(areas / size ** 2 * DENSITY).astype(numpy.int64), 1)
    triangle = numpy.repeat(numpy.arange(len(areas)), wanted)
    step = numpy.arange(len(triangle)) - numpy.repeat(numpy.cumsum(wanted) - wanted, wanted)
    # The R2 sequence; one point alone lies in the middle.
    first = (1 / 3 + step * 0.7548776662466927) % 1.0
    second = (1 / 3 + step * 0.5698402909980532) % 1.0
    turned = first + second > 1.0
    first[turned], second[turned] = 1.0 - first[turned], 1.0 - second[turned]
    return triangle, numpy.stack([1.0 - first - second, first, second], axis=1)


def look_up(pixels: numpy.ndarray, uv: numpy.ndarray) -> numpy.ndarray:
    """The texel each UV position lies in; the texture repeats."""
    height, width = pixels.shape[:2]
    return pixels[numpy.floor(uv[:, 1] * height).astype(int) % height,
                  numpy.floor(uv[:, 0] * width).astype(int) % width]


def keys(points: numpy.ndarray, labels: numpy.ndarray, low: numpy.ndarray,
         size: float) -> numpy.ndarray:
    """A number for the cube and label of each point: that of its patch."""
    cube = numpy.clip(numpy.floor((points - low) / size).astype(numpy.int64), 0, GRID) + 1
    return ((cube[:, 0] * SIDE + cube[:, 1]) * SIDE + cube[:, 2]) * 16 + labels


def gather(key: numpy.ndarray, colours: numpy.ndarray, areas: numpy.ndarray,
           pieces: numpy.ndarray) -> dict:
    """The patches: `key`, `cube` (P x 3), `label`, `area`, mean `colour` (L*a*b*),
    `fine` (the mean distance of its points' lightness from its own) and `piece`, one of
    the pieces of the mesh it lies on. `number` is the patch of each point."""
    known, number = numpy.unique(key, return_inverse=True)
    number = number.reshape(-1)
    count, place = len(known), known // 16
    held = numpy.bincount(number, minlength=count)
    mean = numpy.stack([numpy.bincount(number, colours[:, axis], count) / held
                        for axis in range(3)], axis=1)
    away = numpy.abs(colours[:, 0] - mean[number, 0])
    piece = numpy.zeros(count, dtype=numpy.int64)
    piece[number] = pieces
    return {"key": known, "number": number, "label": known % 16, "colour": mean, "piece": piece,
            "cube": numpy.stack([place // SIDE // SIDE, place // SIDE % SIDE, place % SIDE],
                                axis=1),
            "area": numpy.bincount(number, areas, count),
            "fine": numpy.bincount(number, away, count) / held}


def neighbours(cubes: numpy.ndarray) -> numpy.ndarray:
    """Pairs of patches (E x 2, first < second) in the same cube or in touching ones."""
    key = (cubes[:, 0] * SIDE + cubes[:, 1]) * SIDE + cubes[:, 2]
    order = numpy.argsort(key, kind="stable")
    placed = key[order]
    pairs = [numpy.zeros((0, 2), dtype=numpy.int64)]
    for shift in numpy.ndindex(3, 3, 3):
        x, y, z = (value - 1 for value in shift)
        wanted = key + (x * SIDE + y) * SIDE + z
        start = numpy.searchsorted(placed, wanted, "left")
        held = numpy.searchsorted(placed, wanted, "right") - start
        first = numpy.repeat(numpy.arange(len(key)), held)
        step = numpy.arange(len(first)) - numpy.repeat(numpy.cumsum(held) - held, held)
        second = order[numpy.repeat(start, held) + step]
        kept = first < second
        pairs.append(numpy.stack([first[kept], second[kept]], axis=1))
    return numpy.concatenate(pairs)


def connected(count: int, pairs: numpy.ndarray) -> numpy.ndarray:
    """For each of `count` things the lowest number of those it is joined to."""
    lowest = numpy.arange(count)
    while len(pairs):
        both = numpy.minimum(lowest[pairs[:, 0]], lowest[pairs[:, 1]])
        new = lowest.copy()
        numpy.minimum.at(new, pairs[:, 0], both)
        numpy.minimum.at(new, pairs[:, 1], both)
        new = new[new]
        if (new == lowest).all():
            break
        lowest = new
    return lowest


def _bins(colours: numpy.ndarray) -> numpy.ndarray:
    return numpy.clip((colours / BIN + (1, 32, 32)).astype(int), 1, numpy.array(BINS) - 2)


def palette(colours: numpy.ndarray) -> numpy.ndarray:
    """How common each colour is: a histogram that sums to 1, spread to the next bins."""
    counts = numpy.zeros(BINS)
    numpy.add.at(counts, tuple(_bins(colours).T), 1.0)
    for axis in range(3):
        counts = (numpy.roll(counts, 1, axis) + 2 * counts + numpy.roll(counts, -1, axis)) / 4
    return counts / max(counts.sum(), 1.0)


def at_home(cubes: numpy.ndarray, colours: numpy.ndarray,
            parameters: SearchParameters) -> tuple[numpy.ndarray, numpy.ndarray]:
    """For patches of one label: the share of the blocks around each in which its colour
    is found, and how many blocks those are. Counted by block and not by area, so that a
    large stain does not pass for the garment's own colour, and only nearby, because the
    black of a coat is at home on a head with black hair and not on an arm."""
    blocks, block = numpy.unique(cubes // parameters.block, axis=0, return_inverse=True)
    block = block.reshape(-1)
    bins = _bins(colours)
    known, colour = numpy.unique((bins[:, 0] * BINS[1] + bins[:, 1]) * BINS[2] + bins[:, 2],
                                 return_inverse=True)
    colour = colour.reshape(-1)
    counts = numpy.zeros((len(blocks), len(known)), dtype=numpy.float32)
    numpy.add.at(counts, (block, colour), 1.0)
    held = counts.sum(axis=1)
    alike = numpy.zeros_like(counts)
    for shift in numpy.ndindex(3, 3, 3):
        x, y, z = (value - 1 for value in shift)
        wanted = known + (x * BINS[1] + y) * BINS[2] + z
        place = numpy.minimum(numpy.searchsorted(known, wanted), len(known) - 1)
        there = known[place] == wanted
        alike[:, there] += counts[:, place[there]]
    found = alike >= numpy.maximum(parameters.share * held, 2.0)[:, None]
    apart = numpy.abs(blocks[:, None] - blocks[None]).max(axis=2)
    near = (apart <= parameters.reach) & (held >= 8)[None]
    around = near.sum(axis=1)
    share = (near.astype(numpy.float32) @ found.astype(numpy.float32)
             / numpy.maximum(around, 1)[:, None])
    return share[block, colour], around[block]


def search(patches: dict, pairs: numpy.ndarray, own: int, other: int,
           parameters: SearchParameters) -> tuple[list[dict], float]:
    """Regions of label `own` whose colour is one `other` is known by and is not at home
    where they lie, the largest first; and how much of `other` has colours that are typical
    of `own` as well, where nothing could be told apart.

    A region: `patches` (their numbers), `area`, `colour`, `step` (how far its colour is
    from that of its own label around it), `at_home`, `touching` (the share of the patches
    around it that are of the other label), `fills` (its share of the pieces of mesh it
    lies on), `fine` and `other_fine`.
    """
    label, colours = patches["label"], patches["colour"]
    mine, theirs = numpy.nonzero(label == own)[0], numpy.nonzero(label == other)[0]
    if not len(mine) or not len(theirs):
        return [], 0.0
    alike = float((palette(colours[mine])[tuple(_bins(colours[theirs]).T)]
                   > parameters.typical).mean())
    share, around = at_home(patches["cube"][mine], colours[mine], parameters)
    known = palette(colours[theirs])[tuple(_bins(colours[mine]).T)] > parameters.typical
    suspect = numpy.zeros(len(label), dtype=bool)
    suspect[mine] = known & (share < parameters.rare) & (around >= parameters.min_blocks)
    home = numpy.zeros(len(label))
    home[mine] = share
    joined = connected(len(label), pairs[suspect[pairs].all(axis=1)])
    names, counts = numpy.unique(joined[suspect], return_counts=True)
    whole = numpy.bincount(patches["piece"][mine], patches["area"][mine],
                           minlength=int(patches["piece"].max()) + 1)
    found = []
    for name in names[counts >= parameters.min_patches]:
        inside = suspect & (joined == name)
        first, second = inside[pairs[:, 0]], inside[pairs[:, 1]]
        rim = numpy.unique(numpy.concatenate([pairs[first & ~second, 1],
                                              pairs[second & ~first, 0]]))
        beside = rim[label[rim] == own]
        colour, area = colours[inside].mean(axis=0), float(patches["area"][inside].sum())
        found.append({
            "patches": numpy.nonzero(inside)[0], "area": area, "colour": colour,
            "step": float(numpy.linalg.norm(numpy.median(colours[beside], axis=0) - colour))
            if len(beside) else 0.0,
            "at_home": float(home[inside].mean()),
            "touching": float((label[rim] == other).mean()) if len(rim) else 0.0,
            "fills": area / max(float(whole[numpy.unique(patches["piece"][inside])].sum()), 1e-30),
            "fine": float(numpy.median(patches["fine"][inside])),
            "other_fine": float(numpy.median(patches["fine"][theirs]))})
    return sorted(found, key=lambda region: -region["area"]), alike
