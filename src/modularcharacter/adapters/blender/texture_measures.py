"""Measure how much fine detail a picture of a face's colours holds, region by region.

NumPy only, so it runs in Blender's Python and in tests. The picture shows the base
colour alone (`show_albedo`), with every face the same size, so lengths in pixels mean
the same on every character. What the numbers mean is decided in
core/face_repair/detectors.py.
"""
from __future__ import annotations

import numpy

# Regions measured together: a brow or an eye alone is few pixels.
PARTS = {"skin": ("face_skin",), "brows": ("eyebrow_left", "eyebrow_right"),
         "eyes": ("eye_left", "eye_right", "iris_left", "iris_right"), "lips": ("lips",)}
MIN_PIXELS = 300
SIGMA = 1.0          # detail finer than this, in pixels of a face about 600 high
PERCENTILE = 75      # so that a few hard edges of the mesh (lids, lashes) do not decide
LUMA = (0.299, 0.587, 0.114)


def smooth(values: numpy.ndarray, sigma: float) -> numpy.ndarray:
    radius = max(1, int(3 * sigma + 0.5))
    kernel = numpy.exp(-0.5 * (numpy.arange(-radius, radius + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    for axis in (0, 1):
        padded = numpy.pad(values, [(radius, radius) if index == axis else (0, 0)
                                    for index in (0, 1)], mode="edge")
        size = values.shape[axis]
        total = numpy.zeros(values.shape)
        for shift, weight in enumerate(kernel):
            total += weight * (padded[shift:shift + size] if axis == 0
                               else padded[:, shift:shift + size])
        values = total
    return values


def smooth_within(values: numpy.ndarray, mask: numpy.ndarray, sigma: float) -> numpy.ndarray:
    """Smoothed from the masked pixels alone: hair beside a face does not bleed into it."""
    return smooth(values * mask, sigma) / numpy.maximum(smooth(mask.astype(float), sigma), 1e-6)


def fine_within(picture: numpy.ndarray, mask: numpy.ndarray) -> float | None:
    """The measure of `detail` over a masked area, whatever regions lie in it."""
    luma = picture[..., :3] @ numpy.array(LUMA)
    inside = smooth(mask.astype(float), 3.0) > 0.995
    if inside.sum() < MIN_PIXELS:
        return None
    lost = numpy.abs(luma - smooth_within(luma, mask, SIGMA))
    return round(float(numpy.percentile(lost[inside], PERCENTILE)), 4)


def detail(picture: numpy.ndarray, regions: numpy.ndarray) -> dict:
    """Per part: `pixels`, and `fine`, how much brightness (0 to 255) smoothing one pixel
    wide takes from three quarters of them at most. None when the part is too small.

    `picture` is [height, width, 3] from 0 to 255, `regions` the region's name at each
    pixel, "" elsewhere. Pixels at the edge of the face are left out.
    """
    face = regions != ""
    found = {name: {"pixels": 0, "fine": None} for name in PARTS}
    if not face.any():
        return found
    rows, columns = numpy.nonzero(face)
    window = tuple(slice(max(where.min() - 12, 0), where.max() + 13) for where in (rows, columns))
    luma = picture[window][..., :3] @ numpy.array(LUMA)
    regions, face = regions[window], face[window]
    lost = numpy.abs(luma - smooth_within(luma, face, SIGMA))
    inside = smooth(face.astype(float), 3.0) > 0.995
    for name, members in PARTS.items():
        chosen = numpy.isin(regions, members) & inside
        found[name]["pixels"] = int(chosen.sum())
        if chosen.sum() >= MIN_PIXELS:
            found[name]["fine"] = round(float(numpy.percentile(lost[chosen], PERCENTILE)), 4)
    return found
