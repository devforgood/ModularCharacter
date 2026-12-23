"""What pictures of the asset say about regions found on its surface.

NumPy only. The pictures are those `blender_segment.py` draws: a face map and a depth for
every pixel, so that each pixel leads back to one place on the mesh and from there to the
patch and region it shows. A region hidden in a view gets nothing from that view, for or
against. What the numbers mean is decided in core/texture_contamination.py.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy

from modularcharacter.adapters.blender.surface_patches import keys, lab

RIM = 6              # pixels around a region that its surroundings are read from
RIM_DEPTH = 4        # cubes: what lies further in front or behind is another part
OUTLINE = (0.0, 1.0, 0.0)     # not magenta: Blender draws a missing texture in that
PANE = 480           # pixels: a crop is enlarged until its side is at least this


def places(depth: numpy.ndarray, right, up, toward, center, scale: float) -> numpy.ndarray:
    """Where in the world the surface each pixel shows lies (size x size x 3)."""
    size = len(depth)
    along = ((numpy.arange(size) + 0.5) / size - 0.5) * scale
    solid = numpy.where(numpy.isfinite(depth), depth, 0.0)
    return (numpy.asarray(center) + along[None, :, None] * numpy.asarray(right)
            + along[:, None, None] * numpy.asarray(up) + solid[..., None] * numpy.asarray(toward))


def patches_shown(ids: numpy.ndarray, points: numpy.ndarray, labels: numpy.ndarray,
                  wanted: numpy.ndarray, low: numpy.ndarray, size: float) -> numpy.ndarray:
    """For each pixel the place in `wanted` (sorted patch keys) of the patch it shows, or -1.
    `labels` holds the label number of every face of the mesh."""
    shown = numpy.full(ids.shape, -1, dtype=numpy.int64)
    seen = ids >= 0
    if seen.any() and len(wanted):
        key = keys(points[seen], labels[ids[seen]], low, size)
        place = numpy.minimum(numpy.searchsorted(wanted, key), len(wanted) - 1)
        shown[seen] = numpy.where(wanted[place] == key, place, -1)
    return shown


def grown(mask: numpy.ndarray, by: int) -> numpy.ndarray:
    """The mask and what lies within `by` pixels of it, along rows and columns."""
    for axis in (0, 1):
        found = mask.copy()
        for step in range(1, by + 1):
            ahead = [slice(None)] * 2
            behind = [slice(None)] * 2
            ahead[axis], behind[axis] = slice(step, None), slice(None, -step)
            found[tuple(ahead)] |= mask[tuple(behind)]
            found[tuple(behind)] |= mask[tuple(ahead)]
        mask = found
    return mask


def _box(mask: numpy.ndarray, margin: int) -> tuple[slice, slice]:
    rows, columns = (numpy.nonzero(mask.any(axis=axis))[0] for axis in (1, 0))
    return tuple(slice(max(int(found[0]) - margin, 0), int(found[-1]) + margin + 1)
                 for found in (rows, columns))


def region_in_view(inside: numpy.ndarray, beside: numpy.ndarray, points: numpy.ndarray,
                   picture: numpy.ndarray, colour: Sequence[float], cube: float) -> dict:
    """`pixels` that show the region, `apart`: how far their colour is from the one measured
    in the texture, and `step`: how far from that of the same label right around it in this
    view, None where nothing of it is seen. `beside` marks pixels that may count as around."""
    box = _box(inside, RIM)
    here = inside[box]
    shown = numpy.median(lab(picture[box][here].astype(float)), axis=0)
    rim = grown(here, RIM) & beside[box]
    held = points[box][here]
    low, high = held.min(axis=0) - RIM_DEPTH * cube, held.max(axis=0) + RIM_DEPTH * cube
    rim &= ((points[box] >= low) & (points[box] <= high)).all(axis=-1)
    step = (float(numpy.linalg.norm(
        numpy.median(lab(picture[box][rim].astype(float)), axis=0) - shown))
        if rim.sum() >= RIM else None)
    return {"pixels": int(here.sum()), "step": step,
            "apart": float(numpy.linalg.norm(shown - numpy.asarray(colour)))}


def crop_with_outline(inside: numpy.ndarray, picture: numpy.ndarray,
                      after: numpy.ndarray | None = None) -> numpy.ndarray:
    """The place a region lies at, twice side by side: as it is, and with a line around the
    region. A line and not a fill, because the colour is what a person has to judge.
    With a picture of it `after` a repair, that one comes third."""
    size = len(inside)
    rows, columns = _box(inside, 0)
    reach = max(rows.stop - rows.start, columns.stop - columns.start)
    side = min(size, max(size // 5, int(1.5 * reach) + 24))
    low, left = (min(max((part.start + part.stop) // 2 - side // 2, 0), size - side)
                 for part in (rows, columns))
    cut = (slice(low, low + side), slice(left, left + side))
    times = max(1, -(-PANE // side))
    plain, here = (numpy.repeat(numpy.repeat(values[cut], times, axis=0), times, axis=1)
                   for values in (picture, inside))
    marked = plain.copy()
    marked[grown(here, 2 + times) & ~grown(here, times)] = OUTLINE
    gap = numpy.ones((len(plain), 8, 3), dtype=plain.dtype)
    row = [plain, gap, marked]
    if after is not None:
        row += [gap, numpy.repeat(numpy.repeat(after[cut], times, axis=0), times, axis=1)]
    return numpy.concatenate(row, axis=1)
