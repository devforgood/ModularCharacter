"""Cut the part of a face picture to paint, and put the painted part back.

NumPy only, so it runs in Blender's Python and in tests. Pictures are [height, width, 3]
from 0 to 1; which way the rows run does not matter as long as all agree.
"""
from __future__ import annotations

import numpy

GROW, FEATHER = 14.0, 8.0     # pixels of a 1024 picture: past the outline, and the soft edge
PADDING = 1.5                 # side of the cut-out, in sides of what is painted
MIN_SIDE = 256
MIN_PIXELS = 20
COVERED = 0.2


def outline(points: numpy.ndarray) -> numpy.ndarray:
    """The convex hull of points (x, y), counter-clockwise."""
    ordered = sorted(set(map(tuple, points.tolist())))

    def half(sequence):
        found = []
        for point in sequence:
            while len(found) > 1 and ((found[-1][0] - found[-2][0]) * (point[1] - found[-2][1])
                                      - (found[-1][1] - found[-2][1])
                                      * (point[0] - found[-2][0])) <= 0:
                found.pop()
            found.append(point)
        return found[:-1]
    return numpy.array(half(ordered) + half(ordered[::-1]), dtype=float)


def inside_by(hull: numpy.ndarray, shape: tuple[int, int]) -> numpy.ndarray:
    """How far inside the outline each pixel lies; negative outside."""
    y, x = numpy.mgrid[0:shape[0], 0:shape[1]].astype(float)
    deep = numpy.full(shape, numpy.inf)
    for start, end in zip(hull, numpy.roll(hull, -1, axis=0), strict=True):
        way = end - start
        deep = numpy.minimum(deep, (way[0] * (y - start[1]) - way[1] * (x - start[0]))
                             / max(float(numpy.hypot(*way)), 1e-9))
    return deep


def group_mask(regions: numpy.ndarray, group, grow: float) -> numpy.ndarray:
    """1 within `grow` of the outline around a group of regions, falling to exactly 0 a
    feather further out. The outermost hundredth of the pixels is not trusted."""
    rows, columns = numpy.nonzero(numpy.isin(regions, group))
    if len(rows) < MIN_PIXELS:
        return numpy.zeros(regions.shape)
    points = numpy.stack([columns, rows], axis=1)
    low, high = numpy.percentile(points, [1, 99], axis=0)
    points = points[((points >= low) & (points <= high)).all(axis=1)]
    hull = outline(points)
    if len(hull) < 3:
        return numpy.zeros(regions.shape)
    return numpy.clip((inside_by(hull, regions.shape) + grow + FEATHER) / FEATHER, 0.0, 1.0)


def hue(picture: numpy.ndarray, chosen: numpy.ndarray) -> numpy.ndarray | None:
    """The median colour of some pixels as shares of red, green and blue."""
    if chosen.sum() < MIN_PIXELS:
        return None
    middle = numpy.median(picture[chosen], axis=0)
    return middle / max(float(middle.sum()), 1e-6)


def apart(first: numpy.ndarray | None, second: numpy.ndarray | None) -> float | None:
    """How different two hues are: 0 the same, 2 the most; None when one is unknown."""
    if first is None or second is None:
        return None
    return round(float(numpy.abs(first - second).sum()), 4)


def covered(picture: numpy.ndarray, regions: numpy.ndarray, group) -> bool:
    """Whether an eye lies under something: its outline's hue is nothing like the skin's.
    Eyes, brows and paint of eighteen faces are up to 0.18 apart, an eye patch 0.23."""
    away = apart(hue(picture, group_mask(regions, group, GROW) > 0.5),
                 hue(picture, regions == "face_skin"))
    return away is not None and away > COVERED


def like_skin(picture: numpy.ndarray, regions: numpy.ndarray) -> numpy.ndarray:
    """The pixels whose hue is near the skin's: not a patch, a mask or a strap over it."""
    skin = hue(picture, regions == "face_skin")
    if skin is None:
        return numpy.ones(regions.shape, dtype=bool)
    shares = picture / numpy.maximum(picture.sum(axis=2, keepdims=True), 1e-6)
    return numpy.abs(shares - skin).sum(axis=2) <= COVERED


def paint_mask(regions: numpy.ndarray, shown: numpy.ndarray, groups, keep=()) -> numpy.ndarray:
    """Where a job may paint: around its groups, never on another object (`shown` is where
    the picture shows the face's own mesh) nor on what is to be kept."""
    mask = numpy.zeros(regions.shape)
    for group in groups:
        mask = numpy.maximum(mask, group_mask(regions, group, GROW if not keep else 0.0))
    for group in keep:
        mask = numpy.minimum(mask, 1.0 - group_mask(regions, group, GROW))
    return numpy.where(shown, mask, 0.0)


def window(mask: numpy.ndarray) -> tuple[int, int, int]:
    """A square around the mask: left, first row, side."""
    rows, columns = numpy.nonzero(mask)
    height, width = mask.shape
    side = int(max(numpy.ptp(rows), numpy.ptp(columns)) * PADDING)
    side = min(max(side, MIN_SIDE), height, width)
    place = [int(numpy.clip((where.min() + where.max()) // 2 - side // 2, 0, limit - side))
             for where, limit in ((columns, width), (rows, height))]
    return place[0], place[1], side


def resized(values: numpy.ndarray, size: int) -> numpy.ndarray:
    """A square array scaled: averaged over the pixels it covers when smaller, bilinear
    when larger."""
    for axis in (0, 1):
        old = values.shape[axis]
        place = (numpy.arange(size) + 0.5) * old / size - 0.5
        if size < old:
            edges = numpy.linspace(0, old, size + 1)
            total = numpy.concatenate([numpy.zeros_like(numpy.take(values, [0], axis=axis)),
                                       numpy.cumsum(values, axis=axis, dtype=float)], axis=axis)
            low = numpy.floor(edges).astype(int)
            part = edges - low
            shape = [-1 if index == axis else 1 for index in range(values.ndim)]
            at = (numpy.take(total, low, axis=axis) * (1.0 - part.reshape(shape))
                  + numpy.take(total, numpy.minimum(low + 1, old), axis=axis)
                  * part.reshape(shape))
            values = numpy.diff(at, axis=axis) * size / old
            continue
        low = numpy.clip(numpy.floor(place).astype(int), 0, old - 1)
        high = numpy.minimum(low + 1, old - 1)
        part = numpy.clip(place - low, 0.0, 1.0).reshape(
            [-1 if index == axis else 1 for index in range(values.ndim)])
        values = (numpy.take(values, low, axis=axis) * (1.0 - part)
                  + numpy.take(values, high, axis=axis) * part)
    return values


def grained(picture: numpy.ndarray, mask: numpy.ndarray, amount: float) -> numpy.ndarray:
    """The picture with fine grey noise where it will be painted. Over a blurred picture an
    image model paints a blurred one; over grain it finds detail to draw. Always the same
    noise, so a run can be repeated."""
    noise = numpy.random.default_rng(0).normal(0.0, amount, picture.shape[:2])
    return numpy.clip(picture + (noise * mask)[..., None], 0.0, 1.0)


def put_back(picture: numpy.ndarray, painted: numpy.ndarray, mask: numpy.ndarray,
             place: tuple[int, int, int]) -> numpy.ndarray:
    """The picture with the painted square laid over it through the mask. What the mask
    leaves out is copied, not computed, so it stays as it was to the bit."""
    left, first, side = place
    square = (slice(first, first + side), slice(left, left + side))
    weight = mask[square][..., None]
    result = picture.copy()
    mixed = picture[square] * (1.0 - weight) + resized(painted, side) * weight
    result[square] = numpy.where(weight > 0.0, mixed, picture[square])
    return result
