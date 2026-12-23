"""Carry a change made in a picture of a mesh to the texels of its texture.

NumPy only, so it runs in Blender's Python and in tests. Pictures and textures are
[height, width, channels] with rows from the bottom, as Blender has them; texel and pixel
centres lie at half numbers.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy

DEPTH_SLACK = 0.01        # of the picture's width: how far behind what is shown still counts
FACING = (0.1, 0.3)       # cosine to the camera: no change below, all of it above
TEXEL_MEAN = 0.3          # of a texel's size: how wide a mean it takes of finer pixels
PADDING = 4               # texels a change is carried past the edge of an island
TILE = 16                 # texels: how finely triangles far from any change are set aside


@dataclass(frozen=True)
class Camera:
    """The orthographic view a picture was drawn in."""
    center: numpy.ndarray
    right: numpy.ndarray
    up: numpy.ndarray
    toward: numpy.ndarray
    width: float
    size: int

    def place(self, points: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
        """Pixel column and row, and nearness to the camera, of points in the world."""
        offset = points - self.center
        return ((offset @ self.right / self.width + 0.5) * self.size,
                (offset @ self.up / self.width + 0.5) * self.size, offset @ self.toward)


def sample(values: numpy.ndarray, x: numpy.ndarray, y: numpy.ndarray) -> numpy.ndarray:
    """Bilinear, clamped at the border."""
    height, width = values.shape[:2]
    x, y = numpy.clip(x - 0.5, 0, width - 1), numpy.clip(y - 0.5, 0, height - 1)
    left, low = numpy.floor(x).astype(int), numpy.floor(y).astype(int)
    right, high = numpy.minimum(left + 1, width - 1), numpy.minimum(low + 1, height - 1)
    across, along = (x - left)[:, None], (y - low)[:, None]
    return ((values[low, left] * (1 - across) + values[low, right] * across) * (1 - along)
            + (values[high, left] * (1 - across) + values[high, right] * across) * along)


def cells(triangle: numpy.ndarray, width: int, height: int):
    """Texels whose centre lies in a triangle given in texels: rows, columns and the
    weights of its corners. They may lie past the texture, where it repeats."""
    (ax, ay), (bx, by), (cx, cy) = triangle
    area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if area == 0.0:
        return None
    columns = numpy.arange(int(numpy.ceil(min(ax, bx, cx) - 0.5)),
                           int(numpy.floor(max(ax, bx, cx) - 0.5)) + 1)
    rows = numpy.arange(int(numpy.ceil(min(ay, by, cy) - 0.5)),
                        int(numpy.floor(max(ay, by, cy) - 0.5)) + 1)
    if not len(columns) or not len(rows):
        return None
    x, y = columns + 0.5, (rows + 0.5)[:, None]
    first = ((bx - x) * (cy - y) - (by - y) * (cx - x)) / area
    second = ((cx - x) * (ay - y) - (cy - y) * (ax - x)) / area
    third = 1.0 - first - second
    inside = (first > 0.0) & (second > 0.0) & (third > 0.0)
    if not inside.any():
        return None
    where = numpy.nonzero(inside)
    return (rows[where[0]] % height, columns[where[1]] % width,
            numpy.stack([first[inside], second[inside], third[inside]], axis=1))


def near_change(triangles: numpy.ndarray, marked: numpy.ndarray) -> numpy.ndarray:
    """Which triangles (N x 3 x 2, in texels) have a box touching a marked tile."""
    height, width = marked.shape
    total = numpy.zeros((height + 1, width + 1), dtype=numpy.int64)
    total[1:, 1:] = marked.cumsum(axis=0).cumsum(axis=1)
    low = numpy.floor(triangles.min(axis=1) / TILE).astype(int)
    high = numpy.floor(triangles.max(axis=1) / TILE).astype(int) + 1
    # One that crosses the border repeats on the other side; it is kept, not worked out.
    crosses = ((low < 0) | (high > (width, height))).any(axis=1)
    left, right = (numpy.clip(edge[:, 0], 0, width) for edge in (low, high))
    bottom, top = (numpy.clip(edge[:, 1], 0, height) for edge in (low, high))
    return crosses | ((total[top, right] - total[bottom, right] - total[top, left]
                       + total[bottom, left]) > 0)


def enlarged(values: numpy.ndarray, scale: int) -> numpy.ndarray:
    """A texture at `scale` times its size, bilinear, repeating past its border."""
    for axis in (0, 1):
        size = values.shape[axis]
        place = (numpy.arange(size * scale) + 0.5) / scale - 0.5
        low = numpy.floor(place).astype(int)
        part = (place - low).astype(numpy.float32).reshape(
            [-1 if index == axis else 1 for index in range(3)])
        values = (numpy.take(values, low % size, axis=axis) * (1 - part)
                  + numpy.take(values, (low + 1) % size, axis=axis) * part)
    return values


def grown(mask: numpy.ndarray, steps: int) -> numpy.ndarray:
    for _ in range(steps):
        wide = numpy.pad(mask, 1)
        mask = (wide[1:-1, 1:-1] | wide[:-2, 1:-1] | wide[2:, 1:-1] | wide[1:-1, :-2]
                | wide[1:-1, 2:])
    return mask


def carry(change: numpy.ndarray, depth: numpy.ndarray, camera: Camera, corners: numpy.ndarray,
          uv: numpy.ndarray, everyone: numpy.ndarray, shape: tuple[int, int]) -> dict:
    """What to add to each texel so that the mesh shows `change` in the camera's picture.

    `change` is [size, size, 3], zero where nothing changed; `depth` is the nearness of
    what each pixel shows. `corners` (N x 3 x 3, in the world) and `uv` (N x 3 x 2, in
    texels) are the triangles of the mesh that was painted; `everyone` (M x 3 x 2, in
    texels) all triangles that use the texture, these among them. A texel is reached when
    it is seen: not behind something, not edge on. Returns `add` [height, width, 3],
    `reached`, `shared` (reached texels that more than one triangle uses), `padded`, and
    `pixels_per_texel`.
    """
    height, width = shape
    add = numpy.zeros((height, width, 3), dtype=numpy.float32)
    reached = numpy.zeros(shape, dtype=bool)
    wide = grown((change != 0.0).any(axis=2), 2)
    x, y, _ = camera.place(corners.reshape(-1, 3))
    x, y = x.reshape(-1, 3), y.reshape(-1, 3)
    normal = numpy.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    length = numpy.linalg.norm(normal, axis=1)
    # Meshes are drawn from both sides: a triangle turned away shows its back.
    facing = numpy.abs(normal @ camera.toward) / numpy.maximum(length, 1e-20)
    weight = numpy.clip((facing - FACING[0]) / (FACING[1] - FACING[0]), 0.0, 1.0)
    total = numpy.zeros((camera.size + 1, camera.size + 1), dtype=numpy.int64)
    total[1:, 1:] = wide.cumsum(axis=0).cumsum(axis=1)
    low = [numpy.clip(numpy.floor(where.min(axis=1)).astype(int), 0, camera.size)
           for where in (x, y)]
    high = [numpy.clip(numpy.ceil(where.max(axis=1)).astype(int) + 1, 0, camera.size)
            for where in (x, y)]
    touched = ((total[high[1], high[0]] - total[low[1], high[0]] - total[high[1], low[0]]
                + total[low[1], low[0]]) > 0) & (weight > 0.0)
    in_picture = numpy.abs((x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0])
                           - (y[:, 1] - y[:, 0]) * (x[:, 2] - x[:, 0]))
    first, second = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    in_texture = numpy.abs(first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0])
    of_these = float(in_texture[touched].sum())
    ratio = (float(in_picture[touched].sum()) / of_these) ** 0.5 if of_these > 0.0 else None
    result = {"add": add, "reached": reached, "shared": reached.copy(), "padded": reached.copy(),
              "pixels_per_texel": None if ratio is None else round(ratio, 4)}
    if ratio is None:
        return result
    if ratio > 1.0:   # a texel covers several pixels: it takes their mean, not one of them
        from modularcharacter.adapters.blender.texture_measures import smooth
        blurred = [smooth(change[..., index], TEXEL_MEAN * ratio) for index in range(3)]
        change = numpy.stack(blurred, axis=2)
    for index in numpy.nonzero(touched)[0]:
        found = cells(uv[index], width, height)
        if found is None:
            continue
        rows, columns, share = found
        px, py, near = camera.place(share @ corners[index])
        seen = (px >= 0) & (px < camera.size) & (py >= 0) & (py < camera.size)
        if not seen.any():
            continue
        rows, columns, px, py, near = (values[seen] for values in (rows, columns, px, py, near))
        front = depth[py.astype(int), px.astype(int)]
        seen = near >= front - DEPTH_SLACK * camera.width
        value = sample(change, px, py) * weight[index]
        seen &= (numpy.abs(value) > 0.25 / 255.0).any(axis=1)
        add[rows[seen], columns[seen]] = value[seen]
        reached[rows[seen], columns[seen]] = True
    if not reached.any():
        return result
    # Who else uses these texels, and which beside them nobody does.
    marked = numpy.zeros((-(-height // TILE), -(-width // TILE)), dtype=bool)
    rows, columns = numpy.nonzero(grown(reached, PADDING))
    marked[rows // TILE, columns // TILE] = True
    uses = numpy.zeros(shape, dtype=numpy.int32)
    for triangle in everyone[near_change(everyone, marked)]:
        found = cells(triangle, width, height)
        if found is not None:
            numpy.add.at(uses, found[:2], 1)
    result["shared"] = reached & (uses > 1)
    result["padded"] = pad(add, reached, uses == 0) & ~reached
    return result


def pad(values: numpy.ndarray, reached: numpy.ndarray, free: numpy.ndarray) -> numpy.ndarray:
    """Carry `values`, in place, from the texels reached to those beside them that are
    `free`. Returns which texels have a value now."""
    height, width = reached.shape
    known = reached.copy()
    for _ in range(PADDING):
        # Past an island's edge the texture is filtered from texels no triangle covers.
        edge = grown(known, 1) & ~known & free
        rows, columns = numpy.nonzero(edge)
        amount, count = numpy.zeros((len(rows), values.shape[2])), numpy.zeros(len(rows))
        for up, over in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            near_rows, near_columns = rows + up, columns + over
            there = ((near_rows >= 0) & (near_rows < height) & (near_columns >= 0)
                     & (near_columns < width))
            there[there] = known[near_rows[there], near_columns[there]]
            amount[there] += values[near_rows[there], near_columns[there]]
            count[there] += 1
        values[rows, columns] = amount / numpy.maximum(count, 1)[:, None]
        known |= edge
    return known
