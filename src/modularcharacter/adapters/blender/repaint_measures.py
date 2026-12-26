"""What a repaint did to a texture, measured before and after.

A repaint that keeps what the mask does not cover can still ruin what it does:
smear an emblem, draw thin lines that were not there, or paint the two sides of
a UV seam in different colours. These figures point a reviewer at such places.
They accept nothing: a repaint needs review whatever they say, and every limit
here is uncalibrated.

Pictures are arrays [height, width, channels] with values from 0 to 1, rows from
the bottom as Blender holds them; positions are reported from the top-left
corner, as image editors show them. Differences are on a 0-255 scale.
"""
from __future__ import annotations

import numpy

from modularcharacter.adapters.blender.texture_measures import LUMA, smooth

TILE = 32               # texels
FINE_SIGMA = 1.0        # detail finer than this many texels
DETAIL_FLOOR = 2.0      # a tile with less fine detail than this had none to lose
LOSS_RATIO = 0.5        # detail that fell below this share of what it was is a candidate
LINE_LENGTH = 16        # texels a thin line runs at least
LINE_CONTRAST = 8.0     # how far a line stands out from the texels on both sides of it
LINE_WIDTHS = (1, 2)    # texels
SEAM_STEP = 8.0         # a seam whose two sides drifted apart by more is listed
WORST = 5


def luma(picture: numpy.ndarray) -> numpy.ndarray:
    return picture[..., :3].astype(numpy.float64) @ numpy.array(LUMA) * 255.0


def _tiles(values: numpy.ndarray) -> numpy.ndarray:
    """The mean of each whole tile; texels beyond the last whole tile are left out."""
    rows, columns = values.shape[0] // TILE, values.shape[1] // TILE
    return values[:rows * TILE, :columns * TILE].reshape(rows, TILE, columns, TILE).mean((1, 3))


def _place(row: int, column: int, height: int) -> dict:
    return {"x": int(column * TILE), "y": int(height - (row + 1) * TILE)}


def fine(picture: numpy.ndarray) -> numpy.ndarray:
    """Per texel, how far its brightness is from that of its surroundings."""
    values = luma(picture)
    return numpy.abs(values - smooth(values, FINE_SIGMA))


def tile_detail(before: numpy.ndarray, after: numpy.ndarray, mask: numpy.ndarray) -> dict:
    """Fine detail of every tile the mask touches, before and after.

    A tile whose detail fell below `LOSS_RATIO` of what it was, and that had at
    least `DETAIL_FLOOR` to begin with, is a candidate for lost detail. Tiles the
    mask covers only in part are measured as well: an emblem at the edge of a
    mask is ruined as easily as one in its middle.
    """
    height = before.shape[0]
    was, now, cover = _tiles(fine(before)), _tiles(fine(after)), _tiles(mask.astype(float))
    touched = cover > 0
    result = {"tile_size": TILE, "detail_floor": DETAIL_FLOOR, "loss_ratio": LOSS_RATIO,
              "tiles_measured": int(touched.sum()),
              "partly_masked_tiles": int((touched & (cover < 0.5)).sum()),
              "median_ratio": None, "loss_candidates": 0, "worst": []}
    if not touched.any():
        return result
    had = touched & (was >= DETAIL_FLOOR)
    ratio = numpy.where(was > 0, now / numpy.maximum(was, 1e-12), 1.0)
    lost = had & (ratio < LOSS_RATIO)
    if had.any():
        result["median_ratio"] = round(float(numpy.median(ratio[had])), 4)
    result["loss_candidates"] = int(lost.sum())
    order = sorted(zip(*numpy.nonzero(lost), strict=True),
                   key=lambda at: -(was[at] - now[at]) * cover[at])[:WORST]
    result["worst"] = [{**_place(row, column, height), "before": round(float(was[row, column]), 3),
                        "after": round(float(now[row, column]), 3),
                        "ratio": round(float(ratio[row, column]), 4),
                        "mask_coverage": round(float(cover[row, column]), 4)}
                       for row, column in order]
    return result


def detailed_tiles(picture: numpy.ndarray, level: float) -> numpy.ndarray:
    """Texels of the tiles whose fine detail is `level` or more: what a repaint is
    most likely to ruin. Texels beyond the last whole tile are never among them."""
    found = _tiles(fine(picture)) >= level
    texels = numpy.zeros(picture.shape[:2], dtype=bool)
    whole = numpy.repeat(numpy.repeat(found, TILE, axis=0), TILE, axis=1)
    texels[:whole.shape[0], :whole.shape[1]] = whole
    return texels


def _runs(strong: numpy.ndarray, axis: int) -> numpy.ndarray:
    """The texels of `strong` that lie in a run of at least LINE_LENGTH along `axis`."""
    if strong.shape[axis] < LINE_LENGTH:
        return numpy.zeros(strong.shape, dtype=bool)
    moved = numpy.moveaxis(strong, axis, 1).astype(numpy.int32)
    total = numpy.concatenate([numpy.zeros((moved.shape[0], 1), numpy.int32),
                               numpy.cumsum(moved, axis=1)], axis=1)
    starts = (total[:, LINE_LENGTH:] - total[:, :-LINE_LENGTH]) == LINE_LENGTH
    # A texel is in a run when one of the LINE_LENGTH windows that hold it is full.
    padded = numpy.concatenate([numpy.zeros((moved.shape[0], LINE_LENGTH), numpy.int32),
                                numpy.cumsum(starts.astype(numpy.int32), axis=1),
                                ], axis=1)
    last = padded.shape[1] - 1
    upper = numpy.minimum(numpy.arange(moved.shape[1]) + LINE_LENGTH, last)
    lower = numpy.arange(moved.shape[1])
    inside = (padded[:, upper] - padded[:, lower]) > 0
    return numpy.moveaxis(inside, 1, axis)


def _offset(values: numpy.ndarray, dy: int, dx: int) -> numpy.ndarray:
    """At each output texel, read the input texel at (y + dy, x + dx); outside is false/zero."""
    height, width = values.shape
    shifted = numpy.zeros_like(values)
    y0, y1 = max(0, -dy), min(height, height - dy)
    x0, x1 = max(0, -dx), min(width, width - dx)
    if y1 > y0 and x1 > x0:
        shifted[y0:y1, x0:x1] = values[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
    return shifted


def _diagonal_runs(strong: numpy.ndarray, dy: int, dx: int) -> numpy.ndarray:
    """Texels that belong to a full LINE_LENGTH run along a diagonal."""
    starts = strong.copy()
    for step in range(1, LINE_LENGTH):
        starts &= _offset(strong, step * dy, step * dx)
    found = numpy.zeros(strong.shape, dtype=bool)
    for step in range(LINE_LENGTH):
        found |= _offset(starts, -step * dy, -step * dx)
    return found


def _offset(values: numpy.ndarray, dy: int, dx: int) -> numpy.ndarray:
    """At each output texel, read the input texel at (y + dy, x + dx); outside is false/zero."""
    height, width = values.shape
    shifted = numpy.zeros_like(values)
    y0, y1 = max(0, -dy), min(height, height - dy)
    x0, x1 = max(0, -dx), min(width, width - dx)
    if y1 > y0 and x1 > x0:
        shifted[y0:y1, x0:x1] = values[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
    return shifted


def _diagonal_runs(strong: numpy.ndarray, dy: int, dx: int) -> numpy.ndarray:
    """Texels that belong to a full LINE_LENGTH run along a diagonal."""
    starts = strong.copy()
    for step in range(1, LINE_LENGTH):
        starts &= _offset(strong, step * dy, step * dx)
    found = numpy.zeros(strong.shape, dtype=bool)
    for step in range(LINE_LENGTH):
        found |= _offset(starts, -step * dy, -step * dx)
    return found


def thin_lines(picture: numpy.ndarray) -> numpy.ndarray:
    """Texels on thin, high-contrast lines along rows, columns or either diagonal.

    A line is one or two texels wide, stands out from both sides by LINE_CONTRAST,
    and runs at least LINE_LENGTH texels. The edge of an area is no line: it
    differs from one side only.
    """
    values = luma(picture)
    found = numpy.zeros(values.shape, dtype=bool)
    for across in (0, 1):
        for width in LINE_WIDTHS:
            padded = numpy.pad(values, [(width, width) if axis == across else (0, 0)
                                        for axis in (0, 1)], mode="edge")
            size = values.shape[across]
            one = numpy.take(padded, range(0, size), axis=across)
            other = numpy.take(padded, range(2 * width, 2 * width + size), axis=across)
            for sign in (1.0, -1.0):
                strong = (sign * (values - one) > LINE_CONTRAST) & (
                    sign * (values - other) > LINE_CONTRAST)
                found |= _runs(strong, 1 - across)
    for run_dy, run_dx, normal_dy, normal_dx in ((1, 1, 1, -1), (1, -1, 1, 1)):
        for width in LINE_WIDTHS:
            one = _offset(values, width * normal_dy, width * normal_dx)
            other = _offset(values, -width * normal_dy, -width * normal_dx)
            for sign in (1.0, -1.0):
                strong = (sign * (values - one) > LINE_CONTRAST) & (
                    sign * (values - other) > LINE_CONTRAST)
                found |= _diagonal_runs(strong, run_dy, run_dx)
    return found


def new_lines(before: numpy.ndarray, after: numpy.ndarray, mask: numpy.ndarray) -> dict:
    """Thin straight lines the repaint drew where the texture had none.

    Only lines along rows and columns are found, which is what a model working in
    tiles or strips leaves. Slanted lines and repeated motifs are not looked for.
    """
    height = before.shape[0]
    had = thin_lines(before)
    near = had.copy()
    for axis in (0, 1):                     # a line that moved by a texel or two is not new
        for shift in (-2, -1, 1, 2):
            near |= numpy.roll(had, shift, axis=axis)
    fresh = thin_lines(after) & ~near & (mask > 0)
    masked = int((mask > 0).sum())
    count = _tiles(fresh.astype(float)) * TILE * TILE
    order = sorted(zip(*numpy.nonzero(count > 0), strict=True), key=lambda at: -count[at])[:WORST]
    return {"line_length": LINE_LENGTH, "line_contrast": LINE_CONTRAST,
            "line_texels_before": int((had & (mask > 0)).sum()),
            "new_line_texels": int(fresh.sum()),
            "new_line_share": round(int(fresh.sum()) / masked, 6) if masked else None,
            "worst": [{**_place(row, column, height), "texels": int(round(count[row, column]))}
                      for row, column in order]}



REPEAT_BEFORE_FLOOR = 10.0
REPEAT_AFTER_CEILING = 6.0
REPEAT_IMPROVEMENT = 8.0
REPEAT_MIN_SAMPLES = 64


def repeated_motifs(before: numpy.ndarray, after: numpy.ndarray, mask: numpy.ndarray) -> dict:
    """Tiles where the repaint introduced a repeating texture absent before.

    Compare texels separated by periods 2..16 in horizontal, vertical and
    diagonal directions. A tile is a candidate only when the repaint makes
    separated texels much more alike than they were in the source. This is a
    reviewer hint, not a verdict; thresholds are deliberately uncalibrated.
    """
    was, now = luma(before), luma(after)
    covered = mask > 0
    rows, columns = was.shape[0] // TILE, was.shape[1] // TILE
    candidates = []
    for row in range(rows):
        for column in range(columns):
            y, x = row * TILE, column * TILE
            old = was[y:y + TILE, x:x + TILE]
            new = now[y:y + TILE, x:x + TILE]
            active = covered[y:y + TILE, x:x + TILE]
            if not active.any():
                continue
            best = None
            for period in range(2, 17):
                for dy, dx in ((0, period), (period, 0), (period, period), (period, -period)):
                    ay0, ay1 = max(0, -dy), min(TILE, TILE - dy)
                    ax0, ax1 = max(0, -dx), min(TILE, TILE - dx)
                    a_y, b_y = slice(ay0, ay1), slice(ay0 + dy, ay1 + dy)
                    a_x, b_x = slice(ax0, ax1), slice(ax0 + dx, ax1 + dx)
                    valid = active[a_y, a_x] & active[b_y, b_x]
                    samples = int(valid.sum())
                    if samples < REPEAT_MIN_SAMPLES:
                        continue
                    before_delta = float(numpy.abs(old[a_y, a_x] - old[b_y, b_x])[valid].mean())
                    after_delta = float(numpy.abs(new[a_y, a_x] - new[b_y, b_x])[valid].mean())
                    improvement = before_delta - after_delta
                    if (before_delta < REPEAT_BEFORE_FLOOR
                            or after_delta > REPEAT_AFTER_CEILING
                            or improvement < REPEAT_IMPROVEMENT):
                        continue
                    if best is None or improvement > best["improvement"]:
                        best = {
                            "period": [dy, dx],
                            "before": round(before_delta, 3),
                            "after": round(after_delta, 3),
                            "improvement": round(improvement, 3),
                            "samples": samples,
                        }
            if best is not None:
                candidates.append({
                    "x": int(x), "y": int(was.shape[0] - (row + 1) * TILE),
                    **best,
                })
    candidates.sort(key=lambda item: -item["improvement"])
    measured = sum(1 for row in range(rows) for column in range(columns)
                   if covered[row * TILE:(row + 1) * TILE,
                              column * TILE:(column + 1) * TILE].any())
    return {
        "tile_size": TILE,
        "period_range": [2, 16],
        "before_floor": REPEAT_BEFORE_FLOOR,
        "after_ceiling": REPEAT_AFTER_CEILING,
        "improvement": REPEAT_IMPROVEMENT,
        "tiles_measured": measured,
        "repeated_tiles": len(candidates),
        "worst": candidates[:WORST],
    }


def _sample(picture: numpy.ndarray, points: numpy.ndarray) -> numpy.ndarray:
    """The colour at UV points, from the nearest texel, on a 0-255 scale."""
    height, width = picture.shape[:2]
    columns = numpy.clip((points[:, 0] * width).astype(int), 0, width - 1)
    rows = numpy.clip((points[:, 1] * height).astype(int), 0, height - 1)
    return picture[rows, columns, :3].astype(numpy.float64) * 255.0


def _spread(values: numpy.ndarray) -> dict:
    return {"median": round(float(numpy.median(values)), 3),
            "p95": round(float(numpy.percentile(values, 95)), 3),
            "max": round(float(values.max()), 3)}


def seam_differences(before: numpy.ndarray, after: numpy.ndarray, pairs) -> dict:
    """How unlike the two sides of each UV seam are, before and after.

    `pairs` holds, for every mesh edge that lies in two places of the UV map, a
    point just inside the island on each side: [[u, v], [u, v]]. On the surface
    the two points are neighbours, so their colours should be about the same.
    A seam whose sides the repaint moved apart by more than SEAM_STEP is listed.
    """
    pairs = numpy.asarray(pairs, dtype=numpy.float64).reshape(-1, 2, 2)
    result = {"seam_edges": len(pairs), "seam_step": SEAM_STEP, "before": None, "after": None,
              "edges_grown": 0, "worst": []}
    if not len(pairs):
        return result
    height, width = before.shape[:2]
    was = numpy.abs(_sample(before, pairs[:, 0]) - _sample(before, pairs[:, 1])).mean(axis=1)
    now = numpy.abs(_sample(after, pairs[:, 0]) - _sample(after, pairs[:, 1])).mean(axis=1)
    grown = now - was
    result.update(before=_spread(was), after=_spread(now),
                  edges_grown=int((grown > SEAM_STEP).sum()))
    for index in numpy.argsort(-grown)[:WORST]:
        if grown[index] <= SEAM_STEP:
            break
        result["worst"].append({
            "before": round(float(was[index]), 3), "after": round(float(now[index]), 3),
            "sides": [{"x": int(min(point[0] * width, width - 1)),
                       "y": int(height - 1 - min(point[1] * height, height - 1))}
                      for point in pairs[index]]})
    return result


def uv_overlap(triangles, width: int, height: int) -> dict:
    """How many texels more than one UV triangle of a material lies over.

    Islands laid over each other share their texels: what is painted for one is
    shown on the other as well. A texel counts for a triangle when its centre is
    inside it; a centre on an edge two triangles share counts for one of them. Triangles
    outside the unit square are left out.
    """
    counts = numpy.zeros((height, width), dtype=numpy.int32)
    for corners in triangles:
        (ax, ay), (bx, by), (cx, cy) = corners
        if min(ax, bx, cx) < 0 or max(ax, bx, cx) > 1 or min(ay, by, cy) < 0 or max(
                ay, by, cy) > 1:
            continue
        points = [(ax * width, ay * height), (bx * width, by * height), (cx * width, cy * height)]
        area = ((points[1][0] - points[0][0]) * (points[2][1] - points[0][1])
                - (points[2][0] - points[0][0]) * (points[1][1] - points[0][1]))
        if area == 0:
            continue
        if area < 0:
            points = [points[0], points[2], points[1]]
        left = max(int(min(p[0] for p in points)), 0)
        right = min(int(max(p[0] for p in points)) + 1, width)
        low = max(int(min(p[1] for p in points)), 0)
        high = min(int(max(p[1] for p in points)) + 1, height)
        if right <= left or high <= low:
            continue
        xs = numpy.arange(left, right) + 0.5
        ys = (numpy.arange(low, high) + 0.5)[:, None]
        inside = numpy.ones((high - low, right - left), dtype=bool)
        for (px, py), (qx, qy) in zip(points, points[1:] + points[:1], strict=True):
            side = (qx - px) * (ys - py) - (qy - py) * (xs - px)
            # A centre exactly on an edge belongs to one of the two triangles that
            # share the edge: the one for which the edge runs up, or level to the left.
            owns = (qy - py) > 0 or ((qy - py) == 0 and (qx - px) < 0)
            inside &= (side >= 0) if owns else (side > 0)
        counts[low:high, left:right] += inside
    covered = int((counts > 0).sum())
    twice = int((counts > 1).sum())
    return {"covered_texels": covered, "texels_used_twice": twice,
            "overlap_ratio": round(twice / covered, 6) if covered else None}


def sideways_normals(picture: numpy.ndarray) -> dict:
    """Texels of a tangent-space normal map whose normal points more sideways than
    outwards: more than 45 degrees off the surface's own normal. A few belong to
    steep detail; streaks of them along island borders are a bake gone wrong."""
    normal = picture[..., :3].astype(numpy.float64) * 2.0 - 1.0
    sideways = normal[..., 2] < numpy.hypot(normal[..., 0], normal[..., 1])
    texels = int(sideways.size)
    return {"texels": texels, "sideways_texels": int(sideways.sum()),
            "sideways_ratio": round(int(sideways.sum()) / texels, 6) if texels else None}
